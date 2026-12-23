import json
from urllib.request import urlopen

import psycopg
import pytest

import app
import sheet
from test_transactions import post, simultaneous


@pytest.fixture
def request_items(db, quote):
    """요청 1에 ARRAY 없음, 2×3, 미입력 제품을 한 줄씩 둔다."""
    db.execute("DELETE FROM quote_item")
    base = {
        "quote": quote,
        "action": "create",
        "material": "FR-4",
        "layers": 4,
        "thickness": 2,
        "cu_inner": "1",
        "silk_top": "흰색",
        "silk_bottom": "x",
        "finish": "HASL",
        "width": 100,
        "height": 80,
        "drill_holes": 98765,
    }
    app.update_item(db, dict(base, name="단품", quantity=200, array_none=True))
    app.update_item(db, dict(base, name="배열", quantity=201, array_cols=2, array_rows=3, kit_width=170, kit_height=210))
    app.update_item(db, dict(base, name="미정", quantity=5))
    return quote


def sheet_of(db, eid=1, table="estimate"):
    return db.execute(f"SELECT sheet FROM {table} WHERE id=%s", (eid,)).fetchone()[0]


def save(db, rows, eid=1, **head):
    version, document = db.execute("SELECT version,sheet FROM estimate WHERE id=%s", (eid,)).fetchone()
    data = {"estimate": eid, "version": version, "head": {**document["head"], **head}, "rows": rows}
    app.save_sheet(db, data)
    return sheet_of(db, eid)["rows"]


def row(merged=(), manual=(), **cells):
    extra = {key: cells.pop(key) for key in ("combo", "own", "product", "fee", "memo", "format") if key in cells}
    return {"cells": {key: str(value) for key, value in cells.items()}, "merged": [*merged], "manual": [*manual], **extra}


def values(rows, *keys):
    return [tuple(line["cells"].get(key, "") for key in keys) for line in rows]


def order_of(db, eid=1, **changes):
    version = db.execute("SELECT version FROM estimate WHERE id=%s", (eid,)).fetchone()[0]
    return {"estimate": eid, "due_date": "2027-05-20", "version": version, "shortages": app.shortages(db, eid), **changes}


def test_estimate_copies_products(db, request_items):
    kits = db.execute("SELECT count(*) FROM kit").fetchone()
    eid = app.create_estimate(db, {"quote": request_items})
    document = sheet_of(db, eid)
    today = db.execute("SELECT to_char(now() AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD')").fetchone()[0]
    assert document["head"] == {
        "date": today,
        "company": "테스트 전자",
        "person": "담당자",
        "contact": "",
        "valid_days": "3",
        "valid_off": False,
        "notice": "",
    }
    rows = document["rows"]
    assert values(rows, "model", "array", "pcs_size", "kit_size", "pcs", "kit", "price", "amount") == [
        ("단품", "무", "", "100*80", "", "200", "", ""),
        ("배열", "2*3", "100*80", "170*210", "201", "34", "", ""),
        ("미정", "", "100*80", "", "5", "", "", ""),
    ]
    assert values(rows, "material", "layers", "thickness", "cu_inner", "cu_outer", "silk", "finish") == [
        ("FR-4", "4", "2.0", "1oz", "", "흰색/x", "HASL")
    ] * 3
    assert "98765" not in json.dumps(document)
    # 만든 뒤 제품과 요청을 고쳐도 그대로다.
    db.execute("UPDATE product SET thickness=1, name='바뀜'")
    db.execute("UPDATE quote_item SET array_none=false, array_cols=9, array_rows=9, quantity=1")
    assert sheet_of(db, eid) == document
    assert app.create_estimate(db, {"quote": request_items}) != eid
    assert db.execute("SELECT count(*) FROM kit").fetchone() == kits
    db.execute("DELETE FROM quote_item")
    with pytest.raises(app.Invalid), db.transaction():
        app.create_estimate(db, {"quote": request_items})
    assert db.execute("SELECT count(*) FROM estimate").fetchone() == (2,)


@pytest.mark.parametrize(
    "rows, kits, amounts",
    [
        # PCS가 있으면 PCS로, 없으면 KIT로 계산한다.
        ([row(array="2*3", pcs=201, price=1000)], ["34"], ["201000"]),
        ([row(array="무", kit=200, price="1,000", manual=["kit"])], ["200"], ["200000"]),
        ([row(array="2 × 3", pcs=12, kit=9, price=0, manual=["kit"])], ["9"], ["0"]),
        # 숫자가 아니거나 빈 값은 미입력이다.
        ([row(array="2*3", pcs=12)], ["2"], [""]),
        ([row(pcs=12, price=5)], [""], ["60"]),
        ([row(array="0*3", pcs="약 10", price=5)], [""], [""]),
        ([row(array="무", pcs=3, price="별도 협의")], ["3"], [""]),
        # 자동인 칸에 보낸 값은 쓰지 않고 직접 적은 공급가액은 지킨다.
        ([row(array="무", pcs=3, kit=99, price=5, amount=1)], ["3"], ["15"]),
        ([row(pcs=201, price=1000, amount=190000, manual=["amount"])], [""], ["190000"]),
        # 별도 비용 행
        ([row(model="운송비", amount=50000, manual=["amount"], fee=True)], [""], ["50000"]),
        # 단가만 병합하면 KIT 수가 같을 때만 한 번 계산한다.
        (
            [row(array="무", pcs=10, price=7), row(["price", "amount"], array="2*1", pcs=20)],
            ["10", "10"],
            ["70", ""],
        ),
        ([row(array="무", pcs=10, price=7), row(["price", "amount"], array="무", pcs=20)], ["10", "20"], ["", ""]),
        # 공급가액만 병합하면 줄마다 계산한 값을 더한다.
        ([row(pcs=10, price=7), row(["amount"], pcs=20, price=1)], ["", ""], ["90", ""]),
        # KIT만 병합하면 필요한 수 가운데 큰 값을 쓴다.
        ([row(array="무", pcs=10), row(["kit"], array="2*1", pcs=50)], ["25", ""], ["", ""]),
    ],
)
def test_amounts(rows, kits, amounts):
    saved = sheet.read_rows(rows)
    assert values(saved, "kit", "amount") == list(zip(kits, amounts))


def combo_rows(**top):
    manual = top.pop("manual", ())
    shared = ["array", "kit_size", "kit"]
    return [
        row(model="제어", pcs=200, combo=1, own="2*1", manual=manual, **top),
        row(shared, model="통신", pcs=100, combo=1, own="1*1"),
    ]


def test_combo_shares_kit(db, request_items):
    app.create_estimate(db, {"quote": request_items})
    keys = ("array", "kit_size", "kit")
    assert values(save(db, combo_rows()), *keys) == [("2종조합", "", "100"), ("", "", "")]
    # KIT를 직접 적으면 그 값을, 지우면 계산한 값을 쓴다.
    saved = save(db, combo_rows(kit=120, kit_size="180*40", manual=["kit"]))
    assert values(saved, *keys)[0] == ("2종조합", "180*40", "120")
    assert values(save(db, combo_rows()), "kit")[0] == ("100",)
    # 단가를 병합하면 KIT 수에 한 번만 곱한다.
    rows = combo_rows(price=5000)
    rows[1]["merged"] += ["price", "amount"]
    assert values(save(db, rows), "price", "amount") == [("5000", "500000"), ("", "")]
    rows.append(row(model="센서", pcs=1, combo=1))
    with pytest.raises(ValueError):
        save(db, rows)
    rows[2]["merged"] = ["array", "kit_size", "kit"]
    assert values(save(db, rows), "array", "kit")[0] == ("3종조합", "")


@pytest.mark.parametrize(
    "rows",
    [
        [row(["note"], model="첫 줄")],
        [row(model="가"), row(["model"])],
        [row(model="가", note="위"), row(["note"], note="덮인 칸의 값")],
        [row(price=1), row(["price"])],
        [row(model="가", combo=1)],
        [row(model="가", combo=1), row(model="나", combo=1)],
        combo_rows() + [row(["kit"], model="다")],
        [row(model="가")] + combo_rows() + [row(model="나")] + combo_rows(),
        [row(model="운송비", fee=True), row(["note"], model="가")],
        [row(model="운송비", pcs=1, fee=True)],
        [row(model="가", kit="", manual=["kit"])],
        [row(model="가", manual=["pcs"])],
        [row(model="가", product=2)],
        [row(model="가", product=99)],
        [row(model="가", format={"model": {"color": "#fff"}})],
        [row(model="가", format={"model": {"background": "red"}})],
        [row(unknown="가")],
        [{"cells": {"model": 1}}],
        [{"merged": []}],
        ["가"],
        "가",
    ],
)
def test_rejected_rows(db, request_items, rows):
    app.create_estimate(db, {"quote": request_items})
    before = db.execute("SELECT version,sheet FROM estimate").fetchall()
    with pytest.raises((ValueError, KeyError)):
        save(db, rows)
    assert db.execute("SELECT version,sheet FROM estimate").fetchall() == before


def test_sheet_limits(db, request_items):
    app.create_estimate(db, {"quote": request_items})
    line = row(model="가")
    assert len(save(db, [line] * 300)) == 300
    with pytest.raises(app.Invalid, match="300줄"):
        save(db, [line] * 301)
    assert values(save(db, [row(model="가" * 300)], notice="나" * 200), "model") == [("가" * 300,)]
    with pytest.raises(app.Invalid, match="300자"):
        save(db, [row(model="가" * 301)])
    for head in ({"notice": "나" * 201}, {"valid_days": "사흘"}, {"date": "2027-02-30"}, {"valid_off": 1}, {"person": None}):
        with pytest.raises((ValueError, TypeError)):
            save(db, [line], **head)
    # 빈 줄은 저장하지 않고 병합과 메모가 있는 줄은 남긴다.
    blank = row()
    kept = save(db, [blank, line, blank, blank, row(["note"]), row(memo="확인"), blank], date="", valid_off=True)
    assert len(kept) == 4
    assert kept[3]["memo"] == "확인"
    assert sheet_of(db)["head"]["valid_off"] is True


def test_concurrent_saves(db, request_items, web):
    app.create_estimate(db, {"quote": request_items})
    head = sheet_of(db)["head"]
    changes = [{"estimate": 1, "version": 1, "head": head, "rows": [row(model=name)]} for name in ("먼저", "나중")]
    assert simultaneous(web + "/estimate-sheet", *changes) == [204, 409]
    assert db.execute("SELECT version FROM estimate").fetchone() == (2,)
    assert post(web + "/estimate-sheet", dict(changes[0], version=2)) == 204
    assert post(web + "/estimate-sheet", dict(changes[0], version=3, rows=[row(["note"])])) == 400
    # 키트 견적서용 저장으로는 바꿀 수 없다.
    assert post(web + "/prices", {"estimate": 1, "version": 3, "lines": [{}]}) == 409


def test_order_copies_sheet(db, request_items, web):
    app.create_estimate(db, {"quote": request_items})
    pid = db.execute("SELECT id FROM product WHERE name='단품'").fetchone()[0]
    for data, message in ((order_of(db), "1번 줄 단가, 2번 줄 단가, 3번 줄 단가"),):
        with pytest.raises(app.Invalid, match=message):
            app.register_order(db, data)
    rows = [
        row(model="단품", product=pid, array="무", kit=150, price=1000, manual=["kit"]),
        row(model="배열", pcs=201, price=1000, amount=190000, manual=["amount"], memo="내부 메모"),
        row(model="빈 수량", price=5),
        row(model="운송비", amount=50000, manual=["amount"], fee=True),
    ]
    save(db, rows)
    with pytest.raises(app.Invalid, match="3번 줄 수량"):
        app.register_order(db, order_of(db))
    rows[2]["cells"]["pcs"] = "0"
    save(db, rows)
    with pytest.raises(app.Invalid, match="3번 줄 수량"):
        app.register_order(db, order_of(db))
    rows[2] = row(model="빈 단가", pcs=3, amount=7, manual=["amount"])
    save(db, rows)
    with pytest.raises(app.Invalid, match="3번 줄 단가"):
        app.register_order(db, order_of(db))
    del rows[2]
    save(db, rows)
    # 요청 제품 줄을 지우거나 줄이면 부족으로 센다. 제품에서 오지 않은 줄은 세지 않는다.
    ids = dict(db.execute("SELECT name,id FROM product"))
    assert app.shortages(db, 1) == {str(pid): 50, str(ids["배열"]): 201, str(ids["미정"]): 5}
    with pytest.raises(ValueError):
        app.register_order(db, order_of(db, shortages={}))
    with pytest.raises(app.Conflict):
        app.register_order(db, order_of(db, version=1))
    assert simultaneous(web + "/orders", order_of(db), order_of(db)) == [201, 409]
    copied = sheet_of(db)
    save(db, [row(model="바뀐 견적")])
    (oid,) = db.execute("SELECT id FROM sales_order").fetchone()
    assert sheet_of(db, oid, "sales_order") == copied
    assert values(copied["rows"], "amount") == [("150000",), ("190000",), ("50000",)]
    with urlopen(web + "/products", timeout=5) as response:
        assert json.load(response)["orders"][0]["sheet"] == copied


def test_products_in_sheets_are_kept(db, request_items):
    eid = app.create_estimate(db, {"quote": request_items})
    pid = db.execute("SELECT id FROM product WHERE name='단품'").fetchone()[0]
    db.execute("DELETE FROM quote_item")
    assert app.delete_record(db, "products", pid, 0)[1]["links"] == [{"kind": "estimates", "id": eid}]
    assert app.delete_record(db, "estimates", eid, 2)[0] == 409
    assert app.delete_record(db, "estimates", eid, 3)[0] == 200
    assert app.delete_record(db, "products", pid, 0)[0] == 200


OLD_SPECS = {
    "material": "FR-4", "layers": 4, "thickness": 2, "cu_inner": "1", "cu_outer": "H", "psr_top": "파랑",
    "psr_bottom": "파랑", "silk_top": "흰색", "silk_bottom": "x", "finish": "HASL", "width": 100.0, "height": 80.5,
    "array_none": False, "array_cols": None, "array_rows": None,
}


def test_existing_estimates_become_sheets(empty_database, migrate):
    migrate("0004")
    with psycopg.connect(empty_database, autocommit=True) as db:
        db.execute("INSERT INTO customer(name) VALUES ('기존 고객')")
        db.execute("INSERT INTO mail(sender, sender_company_id) VALUES ('보낸 사람', 1)")
        db.execute("INSERT INTO quote(mid, customer_id, number) VALUES (1, 1, 'Q2612220001')")
        db.execute("INSERT INTO kit(customer_id, name, cols, rows) VALUES (1, '기존 키트', 1, 1)")
        for n in (1, 2):
            db.execute("""INSERT INTO estimate(quote_id, number, created, version)
                          VALUES (1, %s, '2026-12-22 15:00+00', 4)""", (f"E-261223000{n}",))
        kit_line = "(1, 10, 3, 'K-0001', '기존 키트', '1×1', '[{\"product\": 1, \"quantity\": 1}]')"
        db.execute(f"INSERT INTO estimate_item(estimate_id, kit_id, quantity, price, code, name, composition, parts) VALUES (2, {kit_line[1:]}")
        lines = (
            ("단품", 200, 1000, {"array_none": True, "kit_width": None, "kit_height": None}),
            ("배열", 201, 0, {"array_cols": 2, "array_rows": 3, "kit_width": 170, "kit_height": 210}),
            ("예전 형식", 5, None, {"thickness": 0.25, "psr_bottom": None, "cu_inner": None}),
            ("조합 가", 200, 5, {"array_cols": 2, "array_rows": 1, "combo": 7, "kit_width": 180, "kit_height": 40}),
            ("조합 나", 100, 6, {"array_none": True, "combo": 7, "kit_width": 180, "kit_height": 40}),
        )
        for pid, (name, quantity, price, specs) in enumerate(lines, 11):
            db.execute("""INSERT INTO estimate_item(estimate_id, quantity, price, code, name, parts, specs)
                          VALUES (1, %s, %s, 'P', %s, %s, %s)""",
                       (quantity, price, name, json.dumps([{"product": pid, "quantity": 1}]),
                        json.dumps({**OLD_SPECS, **specs})))
        db.execute("INSERT INTO sales_order(estimate_id, due_date) VALUES (1, '2027-01-20')")
        db.execute("""INSERT INTO sales_order_item(order_id, quantity, price, code, name, specs)
                      SELECT 1, quantity, coalesce(price, 9), code, name, specs FROM estimate_item WHERE estimate_id=1
                      ORDER BY id""")
        migrate()
        document = sheet_of(db)
        assert document["head"] == {
            "date": "2026-12-23", "company": "기존 고객", "person": "보낸 사람", "contact": "",
            "valid_days": "3", "valid_off": False, "notice": "",
        }
        rows = document["rows"]
        assert values(rows, "model", "array", "pcs_size", "kit_size", "pcs", "kit", "price", "amount") == [
            ("단품", "무", "", "100*80.5", "", "200", "1000", "200000"),
            ("배열", "2*3", "100*80.5", "170*210", "201", "34", "0", "0"),
            ("예전 형식", "", "100*80.5", "", "5", "", "", ""),
            ("조합 가", "2종조합", "100*80.5", "180*40", "200", "100", "5", "1000"),
            ("조합 나", "", "100*80.5", "", "100", "", "6", "600"),
        ]
        assert values(rows, "thickness", "cu_inner", "cu_outer", "psr", "silk")[1:3] == [
            ("2.0", "1oz", "Hoz", "파랑", "흰색/x"),
            ("0.25", "", "Hoz", "파랑", "흰색/x"),
        ]
        assert [line["product"] for line in rows] == [11, 12, 13, 14, 15]
        # 옮긴 표는 지금 규칙으로 다시 계산해도 그대로다.
        assert sheet.read_rows(rows) == rows
        ordered = sheet_of(db, 1, "sales_order")["rows"]
        assert values(ordered, "amount") == [("200000",), ("0",), ("45",), ("1000",), ("600",)]
        assert sheet.read_rows(ordered) == ordered
        # 키트 견적서는 품목 그대로 남는다.
        assert sheet_of(db, 2) is None
        assert db.execute("SELECT estimate_id, kit_id, quantity, price FROM estimate_item").fetchall() == [(2, 1, 10, 3)]
        assert db.execute("SELECT count(*) FROM sales_order_item").fetchone() == (0,)
        assert db.execute("SELECT version FROM estimate ORDER BY id").fetchall() == [(4,), (4,)]
