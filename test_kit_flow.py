import pytest

import app


def test_kit_flow(db, quote):
    with db.transaction():
        eid = app.create_estimate(db, {"quote": quote})
        items = [{"product": 3, "quantity": 1}, {"product": 1, "quantity": 2}]
        mixed = app.save_kit(db, {"cols": 3, "rows": 1, "width": 320, "height": 100, "items": items})
    assert app.parts(db, mixed) == items
    assert not app.shortages(db, eid)
    single = db.execute(
        "SELECT kit_id FROM estimate_item WHERE estimate_id=%s AND quantity=120", (eid,)
    ).fetchone()[0]

    def line(kid, qty):
        return {"kit_id": kid, "quantity": qty, "price": 500, "parts": app.parts(db, kid)}

    def save(*lines):
        version = db.execute("SELECT version FROM estimate WHERE id=%s", (eid,)).fetchone()[0]
        app.save_prices(db, {"estimate": eid, "lines": list(lines), "version": version})
        return app.shortages(db, eid)

    # 한 제품의 초과분은 다른 제품의 부족량을 상쇄하지 않는다.
    assert save(line(single, 100), line(mixed, 29)) == {"3": 1}
    assert save(line(single, 59), line(mixed, 30)) == {"1": 1}
    assert save(line(mixed, 30)) == {"1": 60}
    assert not save(line(single, 60), line(mixed, 30))
    assert not save(line(single, 60), line(mixed, 31))
    with pytest.raises(ValueError):
        save(line(1, 1))  # 다른 고객사 키트
    with db.transaction():
        app.save_kit(
            db,
            {
                "id": mixed,
                "cols": 1,
                "rows": 1,
                "width": 100,
                "height": 80,
                "items": [{"product": 1, "quantity": 1}],
            },
        )
    assert not app.shortages(db, eid)
    assert db.execute(
        "SELECT name,composition,parts FROM estimate_item WHERE kit_id=%s", (mixed,)
    ).fetchone() == ("전원 외 1종", "3×1 · PWR × 1, CTRL × 2", items)
    lines = db.execute("SELECT id,quantity FROM estimate_item ORDER BY id").fetchall()
    oid = app.register_order(
        db,
        {
            "estimate": eid,
            "prices": {str(i): 500 for i, _ in lines},
            "quantities": {str(i): q for i, q in lines},
            "due_date": "2027-05-20",
        },
    )
    save(dict(line(single, 1), price=0))
    assert db.execute(
        "SELECT SUM(price*quantity) FROM sales_order_item WHERE order_id=%s", (oid,)
    ).fetchone() == (45500,)
    assert db.execute(
        "SELECT quantity,price,composition FROM sales_order_item WHERE kit_id=%s", (mixed,)
    ).fetchone() == (31, 500, "3×1 · PWR × 1, CTRL × 2")
