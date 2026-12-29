import app
from conftest import seen
from test_order import model, order_from

import pytest


pytestmark = pytest.mark.integration


def test_deletion(db, quote, kit_estimate):
    def remove(kind, rid, count=0, expected=200):
        status, info = app.delete_record(db, kind, rid, count)
        assert status == expected, (kind, rid, info)
        return info.get("links", [])

    eid = kit_estimate
    assert remove("mail", 1, expected=409) == [{"kind": "quotes", "id": quote}]
    assert remove("customers", 1, expected=409)
    kid = db.execute("SELECT kit_id FROM estimate_item").fetchone()[0]
    oid = order_from(db, eid, model("제어", product=1), model("전원", product=3))
    db.execute("""INSERT INTO sales_order_item(order_id,kit_id,code,name,composition,quantity,price)
                  VALUES (%s,%s,'K','키트','1×1',1,0)""", (oid, kid))
    assert remove("quotes", quote, 2, 409) == [{"kind": "orders", "id": oid}]
    assert remove("estimates", eid, 2, 409) == [{"kind": "orders", "id": oid}]
    assert len(remove("kits", kid, 1, 409)) == 2
    assert {"kind": "estimates", "id": eid} in remove("products", 1, expected=409)
    assert {"kind": "orders", "id": oid} in remove("products", 3, expected=409)
    # 투입한 모델이 있으면 대기로 되돌린 뒤에만 지운다.
    db.execute("UPDATE order_model SET status='투입' WHERE product_id=1")
    remove("orders", oid, 2, 409)
    db.execute("UPDATE order_model SET status='대기'")
    remove("orders", oid, 1, 409)
    remove("orders", oid, 2)
    remove("orders", oid, expected=404)
    remove("estimates", eid, 2, 409)
    remove("quotes", quote, 2, 409)
    for table in ("sales_order_item", "order_model"):
        assert not db.execute(f"SELECT * FROM {table}").fetchall()
    assert app.create_quote(db, 1, 1) == quote
    for table in ("quote_item", "estimate_item"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (2,)


def test_snapshot_alone_blocks_deletion(db, quote, kit_estimate):
    eid = kit_estimate
    with db.transaction():
        kid = db.execute("SELECT kit_id FROM estimate_item WHERE quantity=120").fetchone()[0]
        app.save_kit(
            db,
            {
                "id": kid,
                "cols": 1,
                "rows": 1,
                "width": 40,
                "height": 20,
                "items": [{"product": 3, "quantity": 1}],
                "seen": seen(db, kit=kid),
            },
        )
        db.execute("DELETE FROM quote_item WHERE id=1")  # 요청 품목이 남지 않은 구형 KIT
    status, info = app.delete_record(db, "products", 1, 0)
    assert status == 409
    assert info["links"] == [{"kind": "estimates", "id": eid}]
    assert app.delete_record(db, "estimates", eid, 2)[0] == 409
    assert app.delete_record(db, "products", 1, 0)[0] == 409
