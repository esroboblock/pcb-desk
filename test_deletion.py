import app


def test_deletion(db, quote, kit_estimate):
    def remove(kind, rid, count=0, expected=200):
        status, info = app.delete_record(db, kind, rid, count)
        assert status == expected, (kind, rid, info)
        return info.get("links", [])

    eid = kit_estimate
    assert remove("mail", 1, expected=409) == [{"kind": "quotes", "id": quote}, {"kind": "estimates", "id": eid}]
    assert remove("customers", 1, expected=409)
    with db.transaction():
        db.execute("UPDATE estimate_item SET price=15")
        lines = db.execute("SELECT id,quantity,kit_id FROM estimate_item").fetchall()
        kid = lines[0][2]
        oid = app.register_order(
            db,
            {
                "estimate": eid,
                "due_date": "2027-04-01",
                "prices": {str(i): 15 for i, _, _ in lines},
                "quantities": {str(i): n for i, n, _ in lines},
            },
        )
    assert remove("quotes", quote, 2, 409) == [{"kind": "estimates", "id": eid}]
    assert remove("estimates", eid, 2, 409) == [{"kind": "orders", "id": oid}]
    assert len(remove("kits", kid, 1, 409)) == 2
    assert {"kind": "estimates", "id": eid} in remove("products", 1, expected=409)
    # 등록한 수주는 취소한 뒤에만 지운다.
    remove("orders", oid, 2, 409)
    app.change_order(db, {"order": oid, "action": "cancel", "version": 1, "reason": "고객 요청"})
    remove("orders", oid, 1, 409)
    remove("orders", oid, 2)
    remove("orders", oid, expected=404)
    remove("estimates", eid, 2)
    remove("quotes", quote, 2)
    for table in ("quote_item", "estimate_item", "sales_order_item"):
        assert not db.execute(f"SELECT * FROM {table}").fetchall()
    new_id = app.create_quote(db, 1, 1)
    assert new_id > quote
    remove("quotes", new_id)
    for kind, table in (("kits", "kit"), ("products", "product"), ("mail", "mail"), ("customers", "customer")):
        for (rid,) in db.execute(f"SELECT id FROM {table}").fetchall():
            remove(kind, rid, int(kind == "kits"))
        assert not db.execute(f"SELECT * FROM {table}").fetchall()
    assert not db.execute("SELECT * FROM kit_product").fetchall()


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
            },
        )
        app.update_item(db, {"quote": quote, "item": 1, "action": "remove"})
    status, info = app.delete_record(db, "products", 1, 0)
    assert status == 409
    assert info["links"] == [{"kind": "estimates", "id": eid}]
    assert app.delete_record(db, "estimates", eid, 2)[0] == 200
    assert app.delete_record(db, "products", 1, 0)[0] == 200
