import psycopg
import pytest

import app


def test_products(db, quote):
    data = {
        "code": "TEST-01",
        "name": "시험 제품",
        "material": " FR-4 ",
        "layers": 4,
        "thickness": 1.6,
        "width": 80,
        "height": 100,
    }
    with db.transaction():
        pid = app.create_product(db, data, 1)
        app.create_product(db, data, 2)
    with pytest.raises(psycopg.errors.UniqueViolation), db.transaction():
        app.create_product(db, dict(data, code=" test-01 "), 1)

    assert db.execute(
        "SELECT material,layers,thickness,width,height FROM product WHERE id=%s", (pid,)
    ).fetchone() == ("FR-4", 4, 1.6, 100, 80)
    for invalid in ({"layers": 0}, {"layers": 1.5}, {"thickness": -1}, {"height": None}):
        with pytest.raises(ValueError):
            app.update_specs(db, dict(data, product=pid, **invalid))
    with db.transaction():
        app.update_specs(db, {"product": pid, "layers": 2, "thickness": 0.8})
        app.update_item(db, dict(data, code="TEST-02", action="create", quote=quote, quantity=7, cols=3, rows=2))
        app.create_product(db, dict(data, code="ROT", width=32.5, height=28, cols=3, rows=4), 1)
        app.create_product(db, {"code": "EMPTY", "name": "미정", "cols": 3, "rows": 2}, 1)

    grid = """SELECT k.customer_id,k.cols,k.rows,i.quantity,k.width,k.height
              FROM kit k JOIN kit_product i ON k.id=i.kit_id
              JOIN product p ON p.id=i.product_id WHERE p.code=%s ORDER BY k.customer_id"""
    assert db.execute(grid, ("TEST-01",)).fetchall() == [(1, 1, 1, 1, 100, 80), (2, 1, 1, 1, 100, 80)]
    assert db.execute(grid, ("TEST-02",)).fetchall() == [(1, 3, 2, 6, 300, 160)]
    assert db.execute(grid, ("ROT",)).fetchall() == [(1, 4, 3, 12, 112, 97.5)]
    assert db.execute(grid, ("EMPTY",)).fetchall() == [(1, 3, 2, 6, None, None)]
    for cols, rows in [(0, 2), (1.5, 1), (2, -1), (True, 2), (2**52, 2)]:
        with pytest.raises(ValueError), db.transaction():
            app.create_product(db, dict(data, code="INVALID", cols=cols, rows=rows), 1)
    assert not db.execute("SELECT id FROM product WHERE code='INVALID'").fetchone()
    assert db.execute("SELECT layers,thickness FROM product WHERE id=%s", (pid,)).fetchone() == (2, 0.8)
    assert db.execute("""SELECT customer_id,material,layers,thickness,quantity FROM product
                       JOIN quote_item ON product_id=product.id WHERE code='TEST-02'""").fetchone() == (
        1,
        "FR-4",
        4,
        1.6,
        7,
    )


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
