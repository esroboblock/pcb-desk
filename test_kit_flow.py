import pytest

import app
from conftest import seen


pytestmark = pytest.mark.integration


def test_kit_flow(db, kit_estimate):
    eid = kit_estimate
    with db.transaction():
        items = [{"product": 3, "quantity": 1}, {"product": 1, "quantity": 2}]
        mixed = app.save_kit(db, {"cols": 3, "rows": 1, "width": 320, "height": 100, "items": items})
    assert app.parts(db, mixed) == items
    single = db.execute(
        "SELECT kit_id FROM estimate_item WHERE estimate_id=%s AND quantity=120", (eid,)
    ).fetchone()[0]

    def line(kid, qty):
        return {"kit_id": kid, "quantity": qty, "price": 500, "parts": app.parts(db, kid)}

    def save(*lines):
        version = db.execute("SELECT version FROM estimate WHERE id=%s", (eid,)).fetchone()[0]
        app.save_prices(db, {"estimate": eid, "lines": list(lines), "version": version})

    save(line(mixed, 30))
    save(line(single, 60), line(mixed, 31))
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
                "seen": seen(db, kit=mixed),
            },
        )
    assert db.execute(
        "SELECT name,composition,parts FROM estimate_item WHERE kit_id=%s", (mixed,)
    ).fetchone() == ("전원 외 1종", "3×1 · PWR × 1, CTRL × 2", items)
    save(dict(line(single, 1), price=0))
    assert db.execute("SELECT quantity,price FROM estimate_item").fetchall() == [(1, 0)]
