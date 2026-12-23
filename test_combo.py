import psycopg
import pytest

import app


@pytest.fixture
def items(db, quote):
    """요청 1에 제품 네 개를 품목 1~4로 둔다. 앞의 두 개는 제어 보드와 통신 보드다."""
    db.execute("DELETE FROM quote_item")
    db.execute("ALTER TABLE quote_item ALTER COLUMN id RESTART")
    size = {"width": 60, "height": 40}
    for name, quantity, fields in (
        ("제어 보드", 200, {"array_cols": 2, "array_rows": 1, "kit_width": 130, "kit_height": 50}),
        ("전원 보드", 10, {"array_none": True, "kit_width": 90, "kit_height": 70}),
        ("통신 보드", 100, {"array_cols": 1, "array_rows": 1}),
        ("센서 보드", 5, {}),
    ):
        app.update_item(db, {"quote": quote, "action": "create", "name": name, "quantity": quantity, **size, **fields})
    return quote


def combine(db, quote, *ids):
    app.save_combo(db, {"quote": quote, "action": "create", "items": list(ids)})
    return db.execute("SELECT max(id) FROM quote_combo").fetchone()[0]


def combos(db):
    return db.execute("SELECT id,combo_id FROM quote_item ORDER BY id").fetchall()


def test_combine_and_release(db, items):
    kits = db.execute("SELECT count(*) FROM kit").fetchone()
    cid = combine(db, items, 3, 1)
    assert combos(db) == [(1, cid), (2, None), (3, cid), (4, None)]
    size = "SELECT kit_width,kit_height FROM quote_combo WHERE id=%s"
    # 원래 크기가 서로 다르므로 빈칸으로 시작한다.
    assert db.execute(size, (cid,)).fetchone() == (None, None)
    app.save_combo(db, {"quote": items, "action": "size", "combo": cid, "kit_width": 40, "kit_height": 180})
    assert db.execute(size, (cid,)).fetchone() == (40, 180)

    # 조합한 제품을 창에서 고쳐도 원래 적은 KIT 크기는 남는다.
    change = {"quote": items, "action": "update", "item": 1, "name": "제어 보드", "quantity": 200}
    app.update_item(db, dict(change, kit_width=1, kit_height=1))
    app.update_item(db, change)
    app.save_combo(db, {"quote": items, "action": "release", "combo": cid})
    assert combos(db) == [(1, None), (2, None), (3, None), (4, None)]
    own = "SELECT kit_width,kit_height FROM quote_item WHERE id=1"
    assert db.execute(own).fetchone() == (130, 50)
    # 조합이 먼저 풀렸다면 KIT 크기를 보내지 않은 저장이 원래 크기를 지우지 않는다.
    app.update_item(db, change)
    assert db.execute(own).fetchone() == (130, 50)

    # 크기가 모두 같으면 그 값으로 시작한다.
    db.execute("UPDATE quote_item SET kit_width=130, kit_height=50 WHERE id=4")
    assert db.execute(size, (combine(db, items, 1, 4),)).fetchone() == (130, 50)
    assert db.execute("SELECT count(*) FROM kit").fetchone() == kits


def test_rejected_combos(db, items):
    first = combine(db, items, 1, 2)
    for ids, error in (
        ([3], app.Invalid),
        ([3, 3], ValueError),
        ([3, True], ValueError),
        ("34", ValueError),
        ([2, 3], app.Conflict),
        ([3, 99], app.Conflict),
    ):
        with pytest.raises(error), db.transaction():
            app.save_combo(db, {"quote": items, "action": "create", "items": ids})
    for size in ({"kit_width": 10}, {"kit_width": 0, "kit_height": 1}, {"kit_width": "1", "kit_height": 1}):
        with pytest.raises(app.Invalid), db.transaction():
            app.save_combo(db, {"quote": items, "action": "size", "combo": first, **size})

    # 다른 견적요청의 품목이나 조합은 쓸 수 없다.
    db.execute("INSERT INTO mail(sender_company_id) VALUES (1)")
    other = app.create_quote(db, 2, 1)
    app.update_item(db, {"quote": other, "action": "add", "product": 1, "quantity": 1})
    with pytest.raises(app.Conflict), db.transaction():
        app.save_combo(db, {"quote": items, "action": "create", "items": [3, 5]})
    for action in ("size", "release"):
        with pytest.raises(app.Conflict), db.transaction():
            app.save_combo(db, {"quote": other, "action": action, "combo": first})
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute("UPDATE quote_item SET combo_id=%s WHERE quote_id=%s", (first, other))

    app.set_canceled(db, {"quote": items, "canceled": True})
    for data in (
        {"action": "create", "items": [3, 4]},
        {"action": "size", "combo": first, "kit_width": 1, "kit_height": 1},
        {"action": "release", "combo": first},
    ):
        with pytest.raises(app.Conflict), db.transaction():
            app.save_combo(db, dict(data, quote=items))
    assert combos(db)[:4] == [(1, first), (2, first), (3, None), (4, None)]


def test_combo_after_removing_items(db, items):
    first = combine(db, items, 1, 2, 3)
    remove = {"quote": items, "action": "remove"}
    app.update_item(db, dict(remove, item=1))
    assert combos(db) == [(2, first), (3, first), (4, None)]
    app.update_item(db, dict(remove, item=2))
    assert combos(db) == [(3, None), (4, None)]
    assert db.execute("SELECT count(*) FROM quote_combo").fetchone() == (0,)
    combine(db, items, 3, 4)
    assert app.delete_record(db, "quotes", items, 2)[0] == 200
    assert db.execute("SELECT count(*) FROM quote_combo").fetchone() == (0,)


def test_combo_estimate(db, items):
    cid = combine(db, items, 1, 3)
    app.save_combo(db, {"quote": items, "action": "size", "combo": cid, "kit_width": 180, "kit_height": 40})
    eid = app.create_estimate(db, {"quote": items})
    copied = "SELECT name,quantity,specs FROM estimate_item ORDER BY id"
    lines = db.execute(copied).fetchall()
    # 조합한 줄은 붙어 있고 조합의 KIT 크기를 쓴다.
    assert [(name, qty, s["combo"], s["kit_width"], s["kit_height"]) for name, qty, s in lines] == [
        ("제어 보드", 200, cid, 180, 40),
        ("통신 보드", 100, cid, 180, 40),
        ("전원 보드", 10, None, 90, 70),
        ("센서 보드", 5, None, None, None),
    ]
    app.save_combo(db, {"quote": items, "action": "release", "combo": cid})
    assert db.execute(copied).fetchall() == lines
    db.execute("UPDATE estimate_item SET price=100")
    rows = db.execute("SELECT id,quantity FROM estimate_item").fetchall()
    app.register_order(
        db,
        {
            "estimate": eid,
            "due_date": "2027-05-20",
            "prices": {str(i): 100 for i, _ in rows},
            "quantities": {str(i): qty for i, qty in rows},
        },
    )
    assert db.execute(copied.replace("estimate_item", "sales_order_item")).fetchall() == lines
