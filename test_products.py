import psycopg
import pytest

import app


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
    ).fetchone() == ("FR-4", 4, 1.6, 100, 80)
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
    assert db.execute(grid, ("TEST-01",)).fetchall() == [(1, 1, 1, 1, 100, 80), (2, 1, 1, 1, 100, 80)]
    assert db.execute(grid, ("TEST-02",)).fetchall() == [(1, 3, 2, 6, 300, 160)]
    assert db.execute(grid, ("ROT",)).fetchall() == [(1, 4, 3, 12, 112, 97.5)]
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
            f"""SELECT code,name,{columns},quantity,array_none,array_cols,array_rows FROM product
                JOIN quote_item ON product_id=product.id WHERE product.id=%s AND quote_id=%s""",
            (pid, quote),
        ).fetchone()

    saved = tuple(dict(SPECS, cu_inner="1", via=None).values())
    data = dict(SPECS, quote=quote, name=" 제어 보드 ", quantity=201, array_cols=2, array_rows=3)
    data |= {"kit_width": 170, "kit_height": 210.5}

    def kit(item):
        return db.execute("SELECT kit_width,kit_height FROM quote_item WHERE id=%s", (item,)).fetchone()

    kits = db.execute("SELECT count(*) FROM kit").fetchone()
    # 자동으로 만들 코드를 이미 쓰고 있어도 등록할 수 있다.
    db.execute("INSERT INTO product(customer_id,code,name) VALUES (1,'p-0005','예전 제품')")
    app.update_item(db, dict(data, action="create", code="무시"))
    assert row(5) == ("P-0005-2", "제어 보드", *saved, 201, False, 2, 3)
    app.update_item(db, dict(data, action="create", width=120, array_none=True))
    assert row(6)[0] == "P-0006"
    assert row(6)[-4:] == (201, True, None, None)
    assert db.execute("SELECT count(*) FROM kit").fetchone() == kits

    item = db.execute("SELECT id FROM quote_item WHERE product_id=5").fetchone()[0]
    assert kit(item) == (170, 210.5)
    change = dict(data, action="update", item=item, name="제어 보드 B", layers=2, thickness=2, quantity=10)
    app.update_item(db, dict(change, array_cols=None, array_rows=None, kit_width=None, kit_height=None))
    assert kit(item) == (None, None)
    # 2층 이하는 내층 동박을 비운다. 다른 제품은 바뀌지 않는다.
    assert row(5) == (
        "P-0005-2",
        "제어 보드 B",
        *dict(SPECS, layers=2, thickness=2, cu_inner=None, via=None).values(),
        10,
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
        {"quantity": 0},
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
    # 등록된 제품을 골라 추가하면 1×1로 시작한다.
    app.update_item(db, {"quote": quote, "action": "add", "product": 5, "quantity": 3})
    assert row(5)[-4:] == (3, False, 1, 1)
