import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psycopg
import pytest

import app
from conftest import seen
from test_transactions import post, simultaneous


pytestmark = pytest.mark.module


def test_products(db, quote):
    data = {
        "name": "시험 제품",
        "material": " FR-4 ",
        "layers": 4,
        "thickness": 1.6,
        "width": 80,
        "height": 100,
    }
    with db.transaction():
        pid = app.create_product(db, data, 1, "TEST-01")
        app.create_product(db, data, 2, "TEST-01")
    with pytest.raises(psycopg.errors.UniqueViolation), db.transaction():
        app.create_product(db, data, 1, "test-01")

    assert db.execute(
        "SELECT material,layers,thickness,width,height FROM product WHERE id=%s", (pid,)
    ).fetchone() == ("FR-4", 4, 1.6, 80, 100)
    for invalid in ({"layers": 0}, {"layers": 1.5}, {"thickness": -1}, {"height": None}):
        with pytest.raises(ValueError):
            app.update_specs(db, dict(data, product=pid, seen=seen(db, product=pid), **invalid))
    with db.transaction():
        app.update_specs(db, {"product": pid, "layers": 2, "thickness": 0.8, "seen": seen(db, product=pid)})
        app.create_product(db, dict(data, cols=3, rows=2), 1, "TEST-02")
        app.create_product(db, dict(data, width=32.5, height=28, cols=3, rows=4), 1, "ROT")
        app.create_product(db, {"name": "미정", "cols": 3, "rows": 2}, 1, "EMPTY")

    grid = """SELECT k.customer_id,k.cols,k.rows,i.quantity,k.width,k.height
              FROM kit k JOIN kit_product i ON k.id=i.kit_id
              JOIN product p ON p.id=i.product_id WHERE p.code=%s ORDER BY k.customer_id"""
    assert db.execute(grid, ("TEST-01",)).fetchall() == [(1, 1, 1, 1, 80, 100), (2, 1, 1, 1, 80, 100)]
    assert db.execute(grid, ("TEST-02",)).fetchall() == [(1, 3, 2, 6, 240, 200)]
    assert db.execute(grid, ("ROT",)).fetchall() == [(1, 3, 4, 12, 97.5, 112)]
    assert db.execute(grid, ("EMPTY",)).fetchall() == [(1, 3, 2, 6, None, None)]
    for cols, rows in [(0, 2), (1.5, 1), (2, -1), (True, 2), (2**52, 2)]:
        with pytest.raises(ValueError), db.transaction():
            app.create_product(db, dict(data, cols=cols, rows=rows), 1, "INVALID")
    assert not db.execute("SELECT id FROM product WHERE code='INVALID'").fetchone()
    assert db.execute("SELECT layers,thickness FROM product WHERE id=%s", (pid,)).fetchone() == (2, 0.8)


def test_mixed_kit_rejects_other_customer(db, quote):
    with pytest.raises(psycopg.errors.ForeignKeyViolation), db.transaction():
        app.save_kit(
            db,
            {
                "cols": 2,
                "rows": 1,
                "width": 50,
                "height": 20,
                "items": [{"product": 1, "quantity": 1}, {"product": 2, "quantity": 1}],
            },
        )
    assert db.execute("SELECT count(*) FROM kit WHERE customer_id=1").fetchone() == (0,)


SPECS = {
    "material": "FR-4",
    "layers": 4,
    "thickness": 1.6,
    "cu_inner": "1 oz",
    "cu_outer": "H",
    "psr_top": "파랑",
    "psr_bottom": "파랑",
    "silk_top": "흰색",
    "silk_bottom": "x",
    "finish": "HASL+단자금",
    "width": 100,
    "height": 80,
    "drill_holes": 8000,
    "min_drill": 0.3,
    "min_line": "100 ↑",
    "min_gap": "100 ↑",
    "vcut": "1",
    "via": "",
}


def test_request_product(db, quote):
    def row(pid):
        code, spec, *array = db.execute(
            """SELECT code,spec,array_none,array_cols,array_rows FROM product
               JOIN quote_item ON product_id=product.id WHERE product.id=%s AND quote_id=%s""",
            (pid, quote),
        ).fetchone()
        return (code, spec["name"], *(spec[key] for key in app.PRODUCT_SPECS), *array)

    saved = tuple(dict(SPECS, cu_inner="1", via=None).values())
    data = dict(SPECS, quote=quote, name=" 제어 보드 ", array_cols=2, array_rows=3)
    data |= {"kit_width": 170, "kit_height": 210.5}

    def kit(item):
        return db.execute("SELECT kit_width,kit_height FROM quote_item WHERE id=%s", (item,)).fetchone()

    kits = db.execute("SELECT count(*) FROM kit").fetchone()
    # 자동으로 만들 코드를 이미 쓰고 있어도 등록할 수 있다.
    db.execute("INSERT INTO product(customer_id,code,name) VALUES (1,'p-0005','예전 제품')")
    app.update_item(db, dict(data, action="create", code="무시"))
    assert row(5) == ("P-0005-2", "제어 보드", *saved, False, 2, 3)
    app.update_item(db, dict(data, action="create", width=120, array_none=True))
    assert row(6)[0] == "P-0006"
    assert row(6)[-3:] == (True, None, None)
    assert db.execute("SELECT count(*) FROM kit").fetchone() == kits

    item = db.execute("SELECT id FROM quote_item WHERE product_id=5").fetchone()[0]
    assert kit(item) == (170, 210.5)
    change = dict(data, action="update", item=item, name="제어 보드 B", layers=2, thickness=2, seen=seen(db, item=item))
    app.update_item(db, dict(change, array_cols=None, array_rows=None, kit_width=None, kit_height=None))
    assert kit(item) == (None, None)
    # 2층 이하는 내층 동박을 비운다. 다른 제품은 바뀌지 않는다.
    assert row(5) == (
        "P-0005-2",
        "제어 보드 B",
        *dict(SPECS, layers=2, thickness=2, cu_inner=None, via=None).values(),
        False,
        None,
        None,
    )
    assert row(6)[1:5] == ("제어 보드", "FR-4", 4, 1.6)

    before = row(5)
    for wrong in (
        {"array_rows": None},
        {"array_cols": 0},
        {"array_cols": 1.5},
        {"name": " "},
        {"drill_holes": -1},
        {"min_drill": 0},
        {"min_drill": 0.1234},
        {"finish": 3},
        {"height": None},
        {"kit_height": None},
        {"kit_width": 0},
    ):
        with pytest.raises(app.Invalid), db.transaction():
            app.update_item(db, dict(change, **wrong))
    # 제품 저장이 실패하면 함께 바꾼 요청 품목도 되돌린다.
    assert row(5) == before
    app.update_item(db, {"quote": quote, "action": "remove", "item": item})
    with pytest.raises(app.Conflict), db.transaction():
        app.update_item(db, change)
    # 등록된 제품을 골라 추가할 때 ARRAY를 보내지 않으면 1×1로 시작한다.
    app.update_item(db, {"quote": quote, "action": "add", "product": 5})
    assert row(5)[-3:] == (False, 1, 1)


@pytest.mark.parametrize("action", ["create", "update", "add"])
def test_quote_single_kit_requires_pcs(db, quote, action):
    data = {"quote": quote, "action": action, "name": "단품", "array_none": True, "kit_width": 60, "kit_height": 45}
    if action == "update":
        db.execute("UPDATE product SET width=50,height=40 WHERE id=1")
        data.update(item=1, width=None, height=None, seen=seen(db, item=1))
    elif action == "add":
        db.execute("DELETE FROM quote_item WHERE product_id=1")
        data.update(product=1)

    def saved():
        return [db.execute(f"SELECT * FROM {table} ORDER BY id").fetchall() for table in ("product", "quote_item")]

    before = saved()
    with pytest.raises(app.Invalid, match="PCS 크기"):
        app.update_item(db, data)
    assert saved() == before
    if action == "add":
        db.execute("UPDATE product SET width=50,height=40 WHERE id=1")
    else:
        data.update(width=50, height=40)
    app.update_item(db, data)
    assert db.execute("""SELECT spec->'width',spec->'height',kit_width,kit_height FROM quote_item i
                         WHERE i.array_none""").fetchall() == [(50, 40, 60, 45)]


def test_quote_single_uses_retained_kit_unless_cleared(db, quote):
    db.execute("UPDATE quote_item SET kit_width=60,kit_height=45 WHERE id=1")
    change = {"quote": quote, "action": "update", "item": 1, "name": "제어", "array_none": True, "seen": seen(db, item=1)}
    with pytest.raises(app.Invalid, match="PCS 크기"):
        app.update_item(db, change)
    app.update_item(db, {**change, "kit_width": None, "kit_height": None})
    assert db.execute("SELECT array_none,kit_width,kit_height FROM quote_item WHERE id=1").fetchone() == (True, None, None)


def test_add_with_the_last_values(db, quote):
    """화면이 보여 준 지난 요청의 ARRAY와 KIT 크기를 그대로 저장하고, 새로 적은 값과 똑같이 검사한다."""
    def add(**data):
        db.execute("DELETE FROM quote_item WHERE product_id=1")
        app.update_item(db, {"quote": quote, "action": "add", "product": 1, "array_none": False, **data})
        return db.execute("""SELECT array_none,array_cols,array_rows,kit_width,kit_height,type
                             FROM quote_item WHERE product_id=1""").fetchone()

    assert add(array_cols=3, array_rows=2, kit_width=310, kit_height=170.5) == (False, 3, 2, 310, 170.5, "반복")
    assert add(array_none=True, array_cols=None, array_rows=None) == (True, None, None, None, None, "반복")
    assert add(array_cols=None, array_rows=None) == (False, None, None, None, None, "반복")
    for wrong in ({"array_cols": 3}, {"array_cols": 0, "array_rows": 1}, {"kit_width": 310}, {"kit_width": -1, "kit_height": 1}):
        with pytest.raises(app.Invalid), db.transaction():
            add(**wrong)
    for wrong in ({"product": 2}, {"product": None}, {"array_none": None}):
        with pytest.raises(ValueError), db.transaction():
            add(**wrong)


def test_sizes_keep_the_entered_order(db, quote):
    data = dict(SPECS, quote=quote, name="세로가 긴 보드", width=80, height=100.5)
    app.update_item(db, dict(data, action="create", array_cols=2, array_rows=3, kit_width=170, kit_height=320))
    kid = app.save_kit(db, {"cols": 2, "rows": 1, "width": 20, "height": 30, "items": [{"product": 1, "quantity": 2}]})
    assert db.execute("SELECT cols,rows,width,height FROM kit WHERE id=%s", (kid,)).fetchone() == (2, 1, 20, 30)
    eid = app.estimates.draft_from_items(db, quote, record=app.record)
    cells = db.execute("SELECT sheet->'rows'->-1->'cells' FROM estimate WHERE id=%s", (eid,)).fetchone()[0]
    assert (cells["pcs_size"], cells["kit_size"], cells["array"]) == ("80*100.5", "170*320", "2*3")


def test_product_note(db, quote):
    note = "첫 줄\r\n둘째 줄 <b>\n"
    data = dict(SPECS, quote=quote, name="보드")
    app.update_item(db, dict(data, action="create", note=note))
    pid, item = db.execute("SELECT product_id,id FROM quote_item ORDER BY id DESC LIMIT 1").fetchone()

    def saved():
        return db.execute("SELECT note FROM product WHERE id=%s", (pid,)).fetchone()[0]

    assert saved() == "첫 줄\n둘째 줄 <b>"
    eid = app.estimates.draft_from_items(db, quote, record=app.record)
    rows = "SELECT sheet->'rows'->-1->'cells'->>'note' FROM estimate WHERE id=%s"
    assert db.execute(rows, (eid,)).fetchone() == ("첫 줄\n둘째 줄 <b>",)
    # 제품을 고쳐도 이미 만든 견적서는 바뀌지 않는다.
    app.update_specs(db, dict(SPECS, product=pid, note="가" * 300, seen=seen(db, product=pid)))
    assert saved() == "가" * 300
    assert db.execute(rows, (eid,)).fetchone() == ("첫 줄\n둘째 줄 <b>",)
    quote = app.create_quote(db, db.execute("INSERT INTO mail(title) VALUES ('추가') RETURNING id").fetchone()[0], 1)
    data["quote"] = quote
    app.update_item(db, dict(quote=quote, action="add", product=pid))
    item, = db.execute("SELECT id FROM quote_item WHERE quote_id=%s", (quote,)).fetchone()
    for wrong in ("가" * 301, 3):
        with pytest.raises(app.Invalid), db.transaction():
            app.update_item(db, dict(data, action="update", item=item, note=wrong, seen=seen(db, item=item)))
    app.update_item(db, dict(data, action="update", item=item, note=" ", seen=seen(db, item=item)))
    assert saved() == "가" * 300
    assert seen(db, item=item)["note"] is None
    other = app.create_product(db, {"name": "제품 메뉴에서 등록", "note": "주의"}, 1)
    assert db.execute("SELECT note FROM product WHERE id=%s", (other,)).fetchone() == ("주의",)


def test_item_types(db, quote):
    def kind(pid):
        return db.execute("SELECT type FROM quote_item WHERE product_id=%s AND quote_id=%s", (pid, quote)).fetchone()[0]

    def readd(pid, **data):
        db.execute("DELETE FROM quote_item WHERE product_id=%s AND quote_id=%s", (pid, quote))
        app.update_item(db, {"quote": quote, "action": "add", "product": pid, **data})
        return kind(pid)

    # 찾아 넣은 제품은 이미 있던 모델이므로 반복이고, 새로 등록한 제품은 신규다.
    assert (readd(1), readd(3)) == ("반복", "반복")
    app.update_item(db, {"quote": quote, "action": "create", "name": "처음 제품"})
    assert kind(db.execute("SELECT max(id) FROM product").fetchone()[0]) == "신규"

    # 값을 고쳤는지는 제품 창이 판단한다. 서버는 창이 보여 준 구분을 저장하고, 받지 않았으면 그대로 둔다.
    item = db.execute("SELECT id FROM quote_item WHERE product_id=3").fetchone()[0]
    same = {"quote": quote, "action": "update", "item": item, "name": "전원"}
    for value in ("수정", "신규", "반복"):
        app.update_item(db, dict(same, thickness=1.6, type=value, seen=seen(db, item=item)))
        assert kind(3) == value
    app.update_item(db, dict(same, thickness=2, seen=seen(db, item=item)))
    assert kind(3) == "반복"
    with pytest.raises(ValueError):
        app.update_item(db, dict(same, type="기타", seen=seen(db, item=item)))

    # 메일에 적힌 구분은 쓰지 않는다. 제품 창에서 고른 값은 그대로 저장한다.
    db.execute("UPDATE mail SET type='수정'")
    assert (readd(1), readd(3), readd(3, type="신규")) == ("반복", "반복", "신규")
    app.update_item(db, {"quote": quote, "action": "create", "name": "새 제품"})
    pid = db.execute("SELECT max(id) FROM product").fetchone()[0]
    assert kind(pid) == "신규"
    eid = app.estimates.draft_from_items(db, quote, record=app.record)
    rows = db.execute("SELECT sheet->'rows' FROM estimate WHERE id=%s", (eid,)).fetchone()[0]
    assert [row["cells"]["type"] for row in rows] == ["신규", "반복", "신규", "신규"]


def test_existing_items_get_types(empty_database, migrate):
    migrate("0007")
    with psycopg.connect(empty_database, autocommit=True) as db:
        db.execute("INSERT INTO customer(name) VALUES ('기존 고객')")
        db.execute("INSERT INTO mail(sender) VALUES ('가'), ('나'), ('다')")
        db.execute("""INSERT INTO quote(mid,customer_id,number,created) VALUES
                      (1,1,'Q1','2026-12-01'), (2,1,'Q2','2026-12-10'), (3,1,'Q3','2026-12-10')""")
        db.execute("""INSERT INTO product(customer_id,code,name,width,height) VALUES
                      (1,'A','가',100,80), (1,'B','나',NULL,NULL), (1,'C','다',5,5)""")
        db.execute("INSERT INTO quote_item(quote_id,product_id,quantity) VALUES (1,1,1), (2,1,1), (2,2,1), (3,3,1)")
        db.execute("INSERT INTO kit(customer_id,name,cols,rows,width,height) VALUES (1,'키트',1,1,5,5)")
        db.execute("INSERT INTO kit_product(customer_id,kit_id,product_id,quantity) VALUES (1,1,3,1)")
        sheet = """'{"head": {}, "rows": [{"cells": {}, "product": 1}]}'"""
        db.execute(f"INSERT INTO estimate(quote_id,number,sheet) VALUES (1,'E1',{sheet}), (1,'E2',NULL)")
        db.execute(f"INSERT INTO estimate_revision(estimate_id,revision,sheet,completed) VALUES (1,1,{sheet},now())")
        db.execute(f"""INSERT INTO sales_order(estimate_id,due_date,created,sheet,revision) VALUES
                       (1,'2027-01-01','2026-12-05',{sheet},1), (2,'2027-01-01','2026-12-05',NULL,NULL)""")
        db.execute("""INSERT INTO sales_order_item(order_id,kit_id,code,name,composition,quantity,price)
                      VALUES (2,1,'K','키트','1×1',1,0)""")
        migrate()
        # 그 요청에서 이어진 수주 때문에 처음 요청이 반복이 되지는 않는다.
        assert db.execute("SELECT quote_id,product_id,type FROM quote_item ORDER BY id").fetchall() == [
            (1, 1, "신규"), (2, 1, "반복"), (2, 2, "신규"), (3, 3, "반복")]
        assert db.execute("SELECT width,height FROM product ORDER BY id").fetchall() == [(100, 80), (None, None), (5, 5)]
        for wrong in ("width=NULL", "width=0", "height=-1"):
            with pytest.raises(psycopg.errors.CheckViolation):
                db.execute(f"UPDATE product SET {wrong} WHERE id=1")


def refused(url, data):
    """저장하지 않은 까닭."""
    with pytest.raises(HTTPError) as error:
        urlopen(Request(url, json.dumps(data).encode(), method="POST"), timeout=5)
    assert error.value.code == 409
    return json.load(error.value)["message"]


def later(what, *changes):
    return f"다른 화면에서 이 {what} 먼저 바꿨습니다. {', '.join(changes)}. 적은 값을 따로 복사해 두고 새로고침해 확인해 주세요."


@pytest.fixture
def screens(db, quote):
    """같은 것을 연 두 화면이 보내는 저장. 화면은 저장할 때 보이는 값을 모두 보낸다."""
    db.execute("UPDATE product SET thickness=1.6,layers=4,material='FR-4' WHERE id=1")
    kit = {"id": 1, "name": "", "cols": 2, "rows": 1, "width": 100, "height": 30, "items": [{"product": 1, "quantity": 2}]}
    app.save_kit(db, {**kit, "id": None})
    kit["id"], = db.execute("SELECT max(id) FROM kit").fetchone()
    specs = {"thickness": 1.6, "material": "FR-4", "layers": 4, "note": ""}
    item = {"quote": quote, "action": "update", "item": 1, "name": "제어", "type": "반복", "array_none": False, "array_cols": 1, "array_rows": 1,
            "kit_width": None, "kit_height": None}
    app.update_item(db, {**item, **specs, "seen": seen(db, item=1)})
    db.execute("DELETE FROM business_history")
    return {"product-specs": {"product": 1, **specs, "seen": seen(db, product=1)}, "quote-items": {**item, **specs, "seen": seen(db, item=1)},
            "kits": {**kit, "seen": seen(db, kit=kit["id"])}}


@pytest.mark.parametrize("url,first,second,why", [
    ("product-specs", {"thickness": 2}, {"note": "무전해"}, later("제품을", "두께: 2")),
    ("quote-items", {"thickness": 2.5, "material": "High-TG", "type": "수정"}, {"note": "무전해"}, later("품목을", "재질: High-TG", "두께: 2.5", "구분: 수정")),
    ("quote-items", {"name": "바꿈", "layers": 2, "array_none": True, "array_cols": None, "array_rows": None, "width": 9, "height": 8, "kit_width": 20, "kit_height": 10.5},
     {"thickness": 3}, later("품목을", "제품명: 바꿈", "층수: 2", "가로: 9 외 3개")),
    # 둘째 화면이 보낸 값의 일부가 이미 들어 있어도 다시 보낸 저장으로 보지 않는다.
    ("quote-items", {"type": "수정"}, {"thickness": 2, "type": "수정"}, later("품목을", "구분: 수정")),
    ("quote-items", {"thickness": 2}, {"thickness": 2, "type": "수정"}, later("품목을", "두께: 2")),
    ("quote-items", {"array_cols": 2, "array_rows": 3, "kit_width": 20, "kit_height": 10.5}, {"type": "수정"}, later("품목을", "ARRAY: 2×3", "KIT 크기: 20×10.5")),
    ("kits", {"width": 120, "name": "둘째", "items": [{"product": 3, "quantity": 1}, {"product": 1, "quantity": 1}]}, {"rows": 2, "items": [{"product": 1, "quantity": 4}]},
     later("키트를", "키트명: 둘째", "크기: 120×30", "구성: PWR × 1, CTRL × 1")),
], ids=["specs", "item-and-product", "many", "same-type", "same-thickness", "item", "kit"])
def test_first_save_stays(db, web, screens, url, first, second, why):
    """같은 것을 열어 둔 둘째 화면은 다른 칸을 고쳤어도 저장하지 못하고, 먼저 바뀐 칸과 지금 값을 안다. 같은 저장을 다시 보내면 성공이다."""
    def stored():
        return [db.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall() for table in ("product", "quote_item", "kit", "kit_product", "business_history")]

    sent, address = screens[url], f"{web}/{url}"
    before = stored()
    assert post(address, {**sent, **first}) in (201, 204)
    saved = stored()
    assert saved != before and saved[-1]
    assert refused(address, {**sent, **second}) == why
    assert post(address, {**sent, **first}) in (201, 204)
    assert stored() == saved


@pytest.mark.parametrize("url,changes", [("product-specs", ({"thickness": 2}, {"note": "무전해"})), ("quote-items", ({"thickness": 2}, {"array_cols": 3})),
                                         ("kits", ({"width": 50}, {"height": 50}))], ids=["specs", "item", "kit"])
def test_simultaneous_saves(db, web, screens, url, changes):
    """동시에 와도 하나만 저장되고 이력도 하나다."""
    done, late = simultaneous(f"{web}/{url}", *({**screens[url], **change} for change in changes))
    assert done in (201, 204) and late == 409
    assert db.execute("SELECT count(*) FROM business_history").fetchone() == (1,)


def test_own_saves_continue(db, web, screens):
    """화면을 다시 그리지 못한 채 이어서 저장해도 제 저장과 부딪히지 않는다. 보낸 값은 서버가 정리해 저장하므로 모양이 달라도 같은 값으로 본다."""
    for url, foreign, changes in (("quote-items", "UPDATE quote_item SET spec=spec||jsonb_build_object('material','CEM-3') WHERE id=1", ({"cu_outer": " 1 oz ", "note": " 줄\r\n둘 "}, {"cu_inner": "H", "layers": 2}, {"array_none": True}, {"name": " 제어 B "}, {"thickness": 2})),
                                  ("kits", "UPDATE kit SET height=77 WHERE width=90", ({"name": " 이름 "}, {"width": 90}, {"cols": 1, "rows": 2}))):
        sent = screens[url]
        for change in changes:
            sent = {**sent, **change}
            assert post(f"{web}/{url}", sent) in (201, 204)
            sent["seen"] = {**sent["seen"], **{key: value for key, value in sent.items() if key != "seen"}}
        # 그사이 남이 바꾼 것은 그래도 안다.
        db.execute(foreign)
        assert ("재질: CEM-3" if url == "quote-items" else "크기: 90×77") in refused(f"{web}/{url}", {**sent, "note": "늦음", "name": "늦음"})
    assert db.execute("SELECT spec->>'name',spec->'layers',spec->>'cu_inner',spec->>'cu_outer',spec->>'note' FROM quote_item WHERE id=1").fetchone() == ("제어 B", 2, None, "1", "줄\n둘")


def test_what_is_compared(db, web, screens):
    """품목만 고치면 남이 바꾼 제품은 보지 않는다. 조합한 품목은 KIT 크기를 보내지 않는다. 지운 것과 예전 화면은 까닭을 알린다."""
    item = {key: screens["quote-items"][key] for key in ("quote", "action", "item", "type", "array_none", "array_cols", "array_rows", "seen")}
    db.execute("UPDATE product SET thickness=2 WHERE id=1")
    assert post(web + "/quote-items", {**item, "type": "수정"}) == 204
    app.save_combo(db, {"quote": item["quote"], "action": "create", "items": [1, 2]})
    db.execute("UPDATE quote_item SET kit_width=10,kit_height=10 WHERE id=1")
    assert post(web + "/quote-items", {**item, "type": "신규", "seen": {**item["seen"], "type": "수정"}}) == 204
    assert db.execute("SELECT type,kit_width,thickness FROM quote_item i JOIN product p ON p.id=product_id WHERE i.id=1").fetchone() == ("신규", 10, 2)
    # 연 뒤에 조합했으면 새로 적은 KIT 크기는 저장할 곳이 없으므로 알린다. 크기를 고치지 않았거나 조합인 것을 보고 연 화면은 그대로 저장한다.
    opened = {**screens["quote-items"], "thickness": 1.6, "type": "신규", "seen": seen(db, item=1)}
    combined, unseen = {**opened, "kit_width": 777, "kit_height": 666}, {**opened, "seen": {**opened["seen"], "combo_id": None, "kit_width": None, "kit_height": None}}
    before = db.execute("SELECT * FROM quote_item ORDER BY id").fetchall(), db.execute("SELECT count(*) FROM business_history").fetchone()
    assert refused(web + "/quote-items", {**combined, "seen": unseen["seen"]}) == later("품목을", "조합: 다른 제품과 묶음")
    assert (db.execute("SELECT * FROM quote_item ORDER BY id").fetchall(), db.execute("SELECT count(*) FROM business_history").fetchone()) == before
    for note, sent in enumerate((unseen, {**unseen, "kit_width": 10, "kit_height": 10}, combined)):
        assert post(web + "/quote-items", {**sent, "note": str(note), "seen": {**sent["seen"], "note": str(note - 1) if note else sent["seen"]["note"]}}) == 204
        assert db.execute("SELECT kit_width,kit_height,spec->>'note' FROM quote_item WHERE id=1").fetchone() == (10, 10, str(note))
    for url, sent in screens.items():
        assert post(f"{web}/{url}", {**sent, "seen": []}) == 400
        for given in (None, {}, {"id": 1, "name": "제어"}):
            assert "예전에 열어 둔 화면" in refused(f"{web}/{url}", {**sent, "width": 70, "height": 70, "seen": given})
    kit = screens["kits"]
    db.execute("DELETE FROM kit_product WHERE kit_id=%s", (kit["id"],))
    db.execute("DELETE FROM kit WHERE id=%s", (kit["id"],))
    db.execute("DELETE FROM quote_item")
    db.execute("DELETE FROM kit_product")
    db.execute("DELETE FROM product WHERE id=1")
    assert [refused(f"{web}/{url}", {**sent, "width": 70, "height": 70}).split(".")[0] for url, sent in screens.items()] == [
        "다른 화면에서 삭제한 제품입니다", "다른 화면에서 삭제한 제품입니다", "다른 화면에서 삭제한 키트입니다"]
