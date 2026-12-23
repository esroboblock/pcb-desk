import json
from urllib.request import urlopen

import pytest

import app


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
        "drill_holes": 8000,
    }
    app.update_item(db, dict(base, name="단품", quantity=200, array_none=True))
    app.update_item(db, dict(base, name="배열", quantity=201, array_cols=2, array_rows=3, kit_width=170, kit_height=210))
    app.update_item(db, dict(base, name="미정", quantity=5))
    return quote


def save(db, eid, *lines):
    version = db.execute("SELECT version FROM estimate WHERE id=%s", (eid,)).fetchone()[0]
    data = [{"id": i, "quantity": qty, "price": price} for i, qty, price in lines]
    app.save_prices(db, {"estimate": eid, "version": version, "lines": data})


def test_estimate_copies_products(db, request_items):
    kits = db.execute("SELECT count(*) FROM kit").fetchone()
    eid = app.create_estimate(db, {"quote": request_items})
    lines = db.execute("SELECT kit_id,name,quantity,price,specs FROM estimate_item ORDER BY id").fetchall()
    assert [line[:4] for line in lines] == [
        (None, "단품", 200, None),
        (None, "배열", 201, None),
        (None, "미정", 5, None),
    ]
    arrays = [[line[4][key] for key in ("array_none", "array_cols", "array_rows")] for line in lines]
    assert arrays == [[True, None, None], [False, 2, 3], [False, None, None]]
    specs = lines[0][4]
    assert (specs["thickness"], specs["cu_inner"], specs["silk_bottom"], specs["width"]) == (2, "1", "x", 100)
    assert not specs.keys() & set(app.DETAIL_SPECS)
    assert [(line[4]["kit_width"], line[4]["kit_height"]) for line in lines] == [(None, None), (170, 210), (None, None)]
    # 만든 뒤 제품과 요청을 고쳐도 그대로다.
    db.execute("UPDATE product SET thickness=1, name='바뀜'")
    db.execute("UPDATE quote_item SET array_none=false, array_cols=9, array_rows=9, quantity=1, kit_width=1, kit_height=1")
    assert db.execute("SELECT kit_id,name,quantity,price,specs FROM estimate_item ORDER BY id").fetchall() == lines
    assert app.create_estimate(db, {"quote": request_items}) != eid
    assert db.execute("SELECT count(*) FROM kit").fetchone() == kits
    db.execute("DELETE FROM quote_item")
    with pytest.raises(app.Invalid), db.transaction():
        app.create_estimate(db, {"quote": request_items})
    assert db.execute("SELECT count(*) FROM estimate").fetchone() == (2,)


def test_estimate_prices_and_order(db, request_items, web):
    with db.transaction():
        eid = app.create_estimate(db, {"quote": request_items})
    ids = [i for (i,) in db.execute("SELECT id FROM estimate_item ORDER BY id")]
    save(db, eid, (ids[0], 200, 1000), (ids[1], 201, 0), (ids[2], 5, None))
    assert db.execute("SELECT price FROM estimate_item ORDER BY id").fetchall() == [(1000,), (0,), (None,)]
    for wrong in (
        [(ids[0], 1, 1)],
        [(ids[0], 1, 1), (ids[1], 1, 1), (ids[1], 1, 1)],
        [(ids[0], 1, 1), (ids[1], 1, 1), (ids[2], 0, 1)],
        [(ids[0], 1, 1), (ids[1], 1, 1), (ids[2], 1, -1)],
        [(ids[0], 1, 1), (ids[1], 1, 1), (ids[2], 1, 1), (ids[2] + 1, 1, 1)],
    ):
        with pytest.raises(ValueError):
            save(db, eid, *wrong)
    save(db, eid, (ids[0], 150, 1000), (ids[1], 210, 0), (ids[2], 5, 7))
    pid = db.execute("SELECT id FROM product WHERE name='단품'").fetchone()[0]
    # 한 제품의 초과분은 다른 제품의 부족분을 채우지 않는다.
    assert app.shortages(db, eid) == {str(pid): 50}
    order = {
        "estimate": eid,
        "due_date": "2027-05-20",
        "prices": {str(i): price for i, price in zip(ids, (1000, 0, 7))},
        "quantities": {str(i): qty for i, qty in zip(ids, (150, 210, 5))},
    }
    with pytest.raises(ValueError):
        app.register_order(db, order)
    oid = app.register_order(db, dict(order, shortages={str(pid): 50}))
    copied = "SELECT kit_id,code,name,composition,specs,quantity,price FROM {} ORDER BY id"
    assert (
        db.execute(copied.format("sales_order_item")).fetchall()
        == db.execute(copied.format("estimate_item")).fetchall()
    )
    assert db.execute("SELECT sum(quantity*price) FROM sales_order_item").fetchone() == (150035,)
    with urlopen(web + "/products", timeout=5) as response:
        catalog = json.load(response)
    assert catalog["order_items"][1]["specs"]["array_cols"] == 2
    # 견적서에 남은 제품은 요청에서 빼도 삭제할 수 없다.
    db.execute("DELETE FROM quote_item")
    assert app.delete_record(db, "products", pid, 0)[1]["links"] == [{"kind": "estimates", "id": eid}]
    assert app.delete_record(db, "orders", oid, 3)[0] == 200
    assert app.delete_record(db, "estimates", eid, 3)[0] == 200
    assert app.delete_record(db, "products", pid, 0)[0] == 200
