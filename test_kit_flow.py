import runpy
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


def test_kit_flow():
    with tempfile.TemporaryDirectory() as folder:
        script = shutil.copy(Path(__file__).with_name('app.py'), folder)
        api = runpy.run_path(script)
        runpy.run_path(script)
        with closing(sqlite3.connect(Path(folder)/'quotes.db')) as db:
            db.execute("PRAGMA foreign_keys=ON")
            qid = db.execute("SELECT id FROM quote WHERE customer_id=1").fetchone()[0]
            needs = dict(db.execute("SELECT product_id,quantity FROM quote_item WHERE quote_id=?", (qid,)))
            assert needs == {1:120, 3:30}
            with db:
                eid = api['create_estimate'](db, dict(quote=qid))
                mixed = api['save_kit'](db, dict(cols=3,rows=1,width=320,height=100,
                    items=[dict(product=1,quantity=2),dict(product=3,quantity=1)]))
            assert not api['shortages'](db,eid)
            single = db.execute("SELECT kit_id FROM estimate_item WHERE estimate_id=? AND quantity=120",(eid,)).fetchone()[0]

            def line(kid, qty):
                return dict(kit_id=kid,quantity=qty,price=500,parts=api['parts'](db,kid))

            def save(*lines):
                with db:
                    api['save_prices'](db,dict(estimate=eid,lines=list(lines)))
                return api['shortages'](db,eid)

            # 제품 하나가 초과해도 다른 제품의 부족량은 상쇄되지 않는다.
            assert save(line(single,100),line(mixed,29)) == {'3':1}
            assert save(line(single,59),line(mixed,30)) == {'1':1}
            assert save(line(mixed,30)) == {'1':60}
            assert not save(line(single,60),line(mixed,30))
            assert not save(line(single,60),line(mixed,31))
            other = db.execute("SELECT id FROM kit WHERE customer_id=2").fetchone()[0]
            try:
                save(line(other,1))
            except ValueError:
                pass
            else:
                raise AssertionError('다른 고객사의 키트 등록 허용')
            with db:
                api['save_kit'](db,dict(id=mixed,cols=1,rows=1,width=100,height=80,
                                        items=[dict(product=1,quantity=1)]))
                assert not api['shortages'](db,eid)
                prices, quantities = {}, {}
                for iid,price,qty in db.execute("SELECT id,price,quantity FROM estimate_item WHERE estimate_id=?",(eid,)):
                    prices[str(iid)],quantities[str(iid)] = price,qty
                oid = api['register_order'](db,dict(estimate=eid,prices=prices,quantities=quantities,due_date='2027-05-20'))
                assert db.execute("SELECT SUM(price*quantity) FROM sales_order_item WHERE order_id=?", (oid,)).fetchone()[0] == 45500
            assert not db.execute('PRAGMA foreign_key_check').fetchall()


if __name__ == '__main__':
    test_kit_flow()
    print('PASS')
