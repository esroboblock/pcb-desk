import tempfile,sqlite3,shutil,runpy
from pathlib import Path
def test_kit_flow():
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/'quotes.db'
        script=shutil.copy(Path(__file__).with_name('app.py'),d)
        api=runpy.run_path(script)
        runpy.run_path(script)
        db=sqlite3.connect(path)
        db.execute('pragma foreign_keys=on')
        assert not db.execute('pragma foreign_key_check').fetchall()
        qid=db.execute('select id from quote where customer_id=1').fetchone()[0]
        with db:
            for cols in (1,3):
                kid=api['save_kit'](db,dict(cols=cols,rows=1,width=120,height=80,items=[dict(product=1,quantity=cols)]))
                api['update_item'](db,dict(action='add',kit=kid,quantity=10,quote=qid))
            api['update_item'](db,dict(action='create',name='demo',code='TEST',quantity=1,quote=qid))
            eid=api['create_estimate'](db,dict(quote=qid))
            prices={str(i):500 for i, in db.execute('select id from estimate_item where estimate_id=?',(eid,))}
            data=dict(estimate=eid,prices=prices,due_date='2027-05-20')
            api['save_prices'](db,data)
            oid=api['register_order'](db,data)
            api['save_kit'](db,dict(id=kid,cols=2,rows=1,width=120,height=80,items=[dict(product=1,quantity=2)]))
            assert db.execute('select composition from sales_order_item where order_id=? and kit_id=?',(oid,kid)).fetchone()[0].startswith('3×1')
            assert db.execute('select price*quantity from sales_order_item where order_id=? and kit_id=?',(oid,kid)).fetchone()[0]==5000
            other=db.execute('select id from kit where customer_id=2').fetchone()[0]
            try: api['update_item'](db,dict(action='add',kit=other,quantity=1,quote=qid))
            except ValueError: pass
            else: raise AssertionError
        assert not db.execute('pragma foreign_key_check').fetchall()
        db.close()
        print("키트 견적요청·견적서·수주 검사 통과")


if __name__ == "__main__":
    test_kit_flow()
