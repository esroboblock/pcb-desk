import runpy
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


def test_deletion():
    with tempfile.TemporaryDirectory() as folder:
        script = shutil.copy(Path(__file__).with_name("app.py"), folder)
        api = runpy.run_path(script)
        path = Path(folder) / "quotes.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA foreign_keys=ON")

            def remove(kind, rid, count=0, expected=200):
                with db:
                    status, info = api["delete_record"](db, kind, rid, count)
                    assert status == expected, (kind, rid, info)
                    return info.get("links", [])

            qid, mid = db.execute("SELECT id,mid FROM quote").fetchone()
            assert remove("mail", mid, expected=409) == [{"kind": "quotes", "id": qid}]
            assert remove("customers", 1, expected=409)
            with db:
                eid = api["create_estimate"](db, {"quote": qid})
                db.execute("UPDATE estimate_item SET price=15")
                lines = db.execute("SELECT id,quantity,kit_id FROM estimate_item").fetchall()
                kid = lines[0][2]
                oid = api["register_order"](db, {
                    "estimate": eid, "due_date": "2027-04-01",
                    "prices": {str(i): 15 for i, _, _ in lines},
                    "quantities": {str(i): n for i, n, _ in lines}
                })
            assert remove("quotes", qid, 2, 409) == [{"kind": "estimates", "id": eid}]
            assert remove("estimates", eid, 2, 409) == [{"kind": "orders", "id": oid}]
            assert len(remove("kits", kid, 1, 409)) == 2
            assert remove("products", 1, expected=409)
            remove("orders", oid, 1, 409)
            remove("orders", oid, 2)
            remove("orders", oid, expected=404)
            remove("estimates", eid, 2)
            remove("quotes", qid, 2)
            for table in ("quote_item", "estimate_item", "sales_order_item"):
                assert not db.execute(f"SELECT * FROM {table}").fetchall()
            with db:
                new_id = db.execute("INSERT INTO quote(mid,customer_id) VALUES(?,1)", (mid,)).lastrowid
                assert new_id > qid
            remove("quotes", new_id)
            for kind, table in (("kits", "kit"), ("products", "product"), ("mail", "mail"), ("customers", "customer")):
                for rid, in db.execute(f"SELECT id FROM {table}").fetchall():
                    remove(kind, rid, int(kind == "kits"))
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
        runpy.run_path(script)
        with closing(sqlite3.connect(path)) as db:
            for table in ("mail", "customer", "product", "kit", "kit_product", "quote", "estimate", "sales_order"):
                assert not db.execute(f"SELECT * FROM {table}").fetchall()


if __name__ == "__main__":
    test_deletion()
    print("PASS")
