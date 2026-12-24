import psycopg
import pytest

import app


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
            app.update_specs(db, dict(data, product=pid, **invalid))
    with db.transaction():
        app.update_specs(db, {"product": pid, "layers": 2, "thickness": 0.8})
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
    "silk_method": "잉크젯",
}


def test_request_product(db, quote):
    def row(pid):
        columns = ",".join(app.PRODUCT_SPECS)
        return db.execute(
            f"""SELECT code,name,{columns},array_none,array_cols,array_rows FROM product
                JOIN quote_item ON product_id=product.id WHERE product.id=%s AND quote_id=%s""",
            (pid, quote),
        ).fetchone()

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
    change = dict(data, action="update", item=item, name="제어 보드 B", layers=2, thickness=2)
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
        data["item"] = 1
        db.execute("UPDATE product SET width=50,height=40 WHERE id=1")
        data.update(width=None, height=None)
    elif action == "add":
        db.execute("DELETE FROM quote_item WHERE product_id=1")
        # 제품 찾기는 요청에 딸려 온 PCS가 아니라 저장된 제품 크기를 확인한다.
        data.update(product=1, width=50, height=40)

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
    assert db.execute("""SELECT width,height,kit_width,kit_height FROM quote_item i JOIN product p ON p.id=i.product_id
                         WHERE i.array_none""").fetchall() == [(50, 40, 60, 45)]


def test_quote_single_uses_retained_kit_unless_cleared(db, quote):
    db.execute("UPDATE quote_item SET kit_width=60,kit_height=45 WHERE id=1")
    change = {"quote": quote, "action": "update", "item": 1, "name": "제어", "array_none": True}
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
    eid = app.create_estimate(db, {"quote": quote})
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
    eid = app.create_estimate(db, {"quote": quote})
    rows = "SELECT sheet->'rows'->-1->'cells'->>'note' FROM estimate WHERE id=%s"
    assert db.execute(rows, (eid,)).fetchone() == ("첫 줄\n둘째 줄 <b>",)
    # 제품을 고쳐도 이미 만든 견적서는 바뀌지 않는다.
    app.update_specs(db, dict(SPECS, product=pid, note="가" * 300))
    assert saved() == "가" * 300
    assert db.execute(rows, (eid,)).fetchone() == ("첫 줄\n둘째 줄 <b>",)
    for wrong in ("가" * 301, 3):
        with pytest.raises(app.Invalid), db.transaction():
            app.update_item(db, dict(data, action="update", item=item, note=wrong))
    app.update_item(db, dict(data, action="update", item=item, note=" "))
    assert saved() is None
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
        app.update_item(db, dict(same, thickness=1.6, type=value))
        assert kind(3) == value
    app.update_item(db, dict(same, thickness=2))
    assert kind(3) == "반복"
    with pytest.raises(ValueError):
        app.update_item(db, dict(same, type="기타"))

    # 메일에 적힌 구분은 쓰지 않는다. 제품 창에서 고른 값은 그대로 저장한다.
    db.execute("UPDATE mail SET type='수정'")
    assert (readd(1), readd(3), readd(3, type="신규")) == ("반복", "반복", "신규")
    app.update_item(db, {"quote": quote, "action": "create", "name": "새 제품"})
    pid = db.execute("SELECT max(id) FROM product").fetchone()[0]
    assert kind(pid) == "신규"
    eid = app.create_estimate(db, {"quote": quote})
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
