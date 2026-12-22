import runpy
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


def test_products():
    with tempfile.TemporaryDirectory() as folder:
        script = shutil.copy(Path(__file__).with_name("app.py"), folder)
        api = runpy.run_path(script)
        runpy.run_path(script)
        with closing(sqlite3.connect(Path(folder) / "quotes.db")) as db:
            db.execute("PRAGMA foreign_keys=ON")
            data = dict(code="TEST-01", name="시험 제품", material=" FR-4 ", layers=4,
                        thickness=1.6, width=80, height=100)
            with db:
                pid = api["create_product"](db, data, 1)
                api["create_product"](db, data, 2)
            assert db.execute("SELECT material,layers,thickness,width,height FROM product WHERE id=?",
                              (pid,)).fetchone() == ("FR-4", 4, 1.6, 100, 80)
            for invalid in (dict(layers=0), dict(layers=1.5), dict(thickness=-1), dict(height=None)):
                try:
                    api["update_specs"](db, dict(data, product=pid, **invalid))
                except ValueError:
                    continue
                raise AssertionError(invalid)
            with db:
                api["update_specs"](db, dict(product=pid, layers=2, thickness=0.8))
                qid = db.execute("SELECT id FROM quote WHERE customer_id=1").fetchone()[0]
                api["update_item"](db, dict(data, code="TEST-02", action="create", quote=qid, quantity=7, cols=3, rows=2))
            grid = """SELECT k.customer_id,k.cols,k.rows,i.quantity,k.width,k.height
                      FROM kit k JOIN kit_product i ON k.id=i.kit_id
                      JOIN product p ON p.id=i.product_id WHERE p.code=? ORDER BY k.customer_id"""
            assert db.execute(grid, ("TEST-01",)).fetchall() == [
                (1,1,1,1,100,80), (2,1,1,1,100,80)]
            assert db.execute(grid, ("TEST-02",)).fetchall() == [(1,3,2,6,300,160)]
            with db:
                api["create_product"](db, dict(data, code="ROT", width=32.5, height=28, cols=3, rows=4), 1)
                api["create_product"](db, dict(code="EMPTY", name="미정", cols=3, rows=2), 1)
            assert db.execute(grid, ("ROT",)).fetchall() == [(1,4,3,12,112,97.5)]
            assert db.execute(grid, ("EMPTY",)).fetchall() == [(1,3,2,6,None,None)]
            assert db.execute("SELECT count(*) FROM mail WHERE body LIKE '%제품 크기%배열%요청 수량%'").fetchone() == (6,)
            mixed = db.execute("SELECT body FROM mail WHERE title LIKE '[혼합 키트]%'").fetchall()
            assert len(mixed) == 1 and "MR-CTRL01" in mixed[0][0] and "MR-COM01" in mixed[0][0]
            for cols, rows in [(0,2), (1.5,1), (2,-1), (True,2), (2**52,2)]:
                try:
                    with db:
                        api["create_product"](db, dict(data, code="INVALID", cols=cols, rows=rows), 1)
                except ValueError:
                    continue
                raise AssertionError((cols,rows))
            assert not db.execute("SELECT id FROM product WHERE code='INVALID'").fetchone()
            assert db.execute("SELECT layers,thickness FROM product WHERE id=?", (pid,)).fetchone() == (2, 0.8)
            assert db.execute("""SELECT customer_id,material,layers,thickness,quantity FROM product
                               JOIN quote_item ON product_id=product.id WHERE code='TEST-02'""").fetchone() == (1,"FR-4",4,1.6,7)


if __name__ == "__main__":
    test_products()
    print("PASS")
