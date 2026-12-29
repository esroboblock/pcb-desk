"""0035 요청과 견적서를 한 건으로 합치는 전환 대조."""
import pytest
from alembic import command

from test_migrations import CONFIG, read

pytestmark = pytest.mark.common


def test_split_and_merge(db, migrate):
    command.downgrade(CONFIG, "0035")
    db.execute("INSERT INTO customer(name) VALUES ('기존 고객')")
    db.execute("INSERT INTO mail(title) SELECT '메일'||n FROM generate_series(1,4) n")
    db.execute("""INSERT INTO quote(mid,customer_id,number,created)
                  SELECT n,1,'Q'||n,'2026-05-01 02:00+09' FROM generate_series(1,4) n""")
    db.execute("INSERT INTO product(customer_id,code,name) VALUES (1,'P1','제어')")
    db.execute("INSERT INTO quote_item(quote_id,product_id) VALUES (1,1),(4,1)")
    db.execute("""INSERT INTO estimate(quote_id,customer_id,number,canceled,sheet)
                  VALUES (1,NULL,'E-2605010001',true,'{}'),(1,NULL,'E-2605010002',false,'{}'),
                         (2,NULL,'E-2605010003',true,'{}'),(2,NULL,'E-2605010004',true,'{}'),
                         (NULL,1,'E-2605010005',false,'{}')""")
    db.execute("""INSERT INTO estimate_revision(estimate_id,revision,sheet,sent)
                  VALUES (2,1,'{}',now()),(2,2,'{}',NULL),(3,1,'{}',now())""")
    db.execute("""INSERT INTO estimate_unsend(estimate_id,revision,sent,reason)
                  VALUES (2,1,now()-interval '1 day','정정')""")
    db.execute("INSERT INTO estimate_mail(estimate_id,mid,note) VALUES (1,3,'추가')")
    db.execute("INSERT INTO estimate_counter(day,last) VALUES ('2026-05-01',8)")
    db.execute("""INSERT INTO business_history(area,target_kind,target_id,action,related_id,actor_kind,actor_id,display_name)
                  VALUES ('estimates','estimate','2','unsend',1,'user','rep','담당자'),
                         ('quotes','quote','1','handoff',2,'user','lead','팀장'),
                         ('estimates','estimate','88','delete',NULL,'user','rep','담당자')""")
    db.execute("""INSERT INTO sales_order(customer_id,number,estimate_id,revision)
                  VALUES (1,'SO-1',2,1)""")
    db.execute("""INSERT INTO order_model(order_id,type,spec,quantity,estimate_id,revision)
                  VALUES (1,'반복','{"name":"제어"}',2,2,1)""")
    db.execute("""INSERT INTO mail_dispatch(request_id,source,account,payload,estimate_id)
                  VALUES (gen_random_uuid(),'sample','sales','{}',2)""")
    db.execute("""UPDATE quote_item SET analysis_source='{"kind":"estimate","id":2}',analysis_result='기존',
                  confirmed_at=now() WHERE id=1""")
    old = read(db, ["quote_item", "quote", "estimate", "estimate_mail", "estimate_revision", "estimate_unsend",
                    "sales_order", "order_model", "mail_dispatch", "business_history"])
    migrate("0036")
    assert db.execute("SELECT estimate_id,quote_id FROM legacy_estimate_map ORDER BY 1").fetchall() == [
        (1, 5), (2, 1), (3, 2), (4, 6), (5, 7)]
    assert db.execute("SELECT id,stage,canceled FROM quote ORDER BY id").fetchall() == [
        (1, "작성 중", False), (2, "발송 완료", True), (3, "접수", False), (4, "분석 중", False),
        (5, "작성 중", True), (6, "작성 중", True), (7, "작성 중", False)]
    assert db.execute("SELECT number FROM quote WHERE id IN (3,4) ORDER BY id").fetchall() == [
        ("E-2605010009",), ("E-2605010010",)]
    assert db.execute("SELECT mid FROM quote_mail WHERE quote_id=5 ORDER BY mid").fetchall() == [(1,), (3,)]
    assert db.execute("SELECT count(*) FROM quote_send").fetchone() == (3,)
    assert db.execute("SELECT quote_id,reason FROM quote_unsend").fetchall() == [(1, "정정")]
    assert db.execute("SELECT analysis_source FROM quote_item WHERE id=1").fetchone() == ({"kind": "quote", "id": 1},)
    assert db.execute("SELECT actor FROM quote_unsend").fetchall() == [("rep",)]
    for table in ("sales_order", "order_model", "mail_dispatch"):
        assert db.execute(f"SELECT estimate_id FROM {table}").fetchall() == [(1,)]
    assert db.execute("SELECT target_kind,target_id,related_id FROM business_history ORDER BY id").fetchall() == [
        ("quote", "1", 1), ("quote", "1", 1), ("estimate", "88", None)]
    migrate()
    assert db.execute("SELECT to_regclass('legacy_estimate')").fetchone() == (None,)
    command.downgrade(CONFIG, "0035")
    assert read(db, old) == old


def test_kit_and_revision_audit(db, migrate):
    """가격 양식 전 KIT도 수주 근거를 유지하고, 대조 실패 시 원본은 남는다."""
    command.downgrade(CONFIG, "0035")
    db.execute("INSERT INTO customer(name) VALUES ('조립')")
    db.execute("INSERT INTO mail(title) VALUES ('접수')")
    db.execute("INSERT INTO quote(mid,customer_id,number) VALUES (1,1,'Q1')")
    db.execute("""INSERT INTO estimate(customer_id,number,sheet,drafting)
                  VALUES (1,'E-1',NULL,true),(1,'E-2','{}',false)""")
    db.execute("INSERT INTO kit(customer_id,name,cols,rows) VALUES (1,'시험 키트',1,1)")
    db.execute("""INSERT INTO estimate_item(estimate_id,kit_id,quantity,code,name,composition,parts)
                  VALUES (1,1,5,'K1','시험 키트','1×1','[{"product":1,"quantity":1}]')""")
    db.execute("INSERT INTO sales_order(customer_id,number,estimate_id) VALUES (1,'S-1',1)")
    db.execute("INSERT INTO estimate_revision(estimate_id,revision,sheet) VALUES (2,1,'{}')")
    migrate("0036")
    assert db.execute("SELECT id,stage FROM quote ORDER BY id").fetchall() == [
        (1, "접수"), (2, "발행 완료"), (3, "발행 완료")]
    assert db.execute("SELECT estimate_id,parts FROM estimate_item").fetchall() == [(2, [{"product": 1, "quantity": 1}])]
    db.execute("""UPDATE quote_revision SET sheet='{"rows":[]}'""")
    with pytest.raises(RuntimeError, match="발행본"):
        migrate()
    assert db.execute("SELECT sheet FROM legacy_estimate_revision").fetchone() == ({},)
    db.execute("UPDATE quote_revision SET sheet='{}'")
    db.execute("INSERT INTO quote_revision(quote_id,revision,sheet) VALUES (3,2,'{}')")
    with pytest.raises(RuntimeError, match="추가 발행본"):
        migrate()
    db.execute("DELETE FROM quote_revision WHERE revision=2")
    migrate()
    assert db.execute("SELECT estimate_id FROM sales_order").fetchone() == (2,)


def test_legacy_canceled_revision_and_new_cancellation(db, migrate):
    from backend.common.documents import Conflict
    from backend.estimates.service import change_status

    command.downgrade(CONFIG, "0035")
    db.execute("INSERT INTO customer(name) VALUES ('제어')")
    db.execute("""INSERT INTO estimate(customer_id,number,canceled,sheet)
                  VALUES (1,'E-1',true,'{"draft":1}'),(1,'E-2',true,'{}'),(1,'E-3',false,'{}')""")
    db.execute("""INSERT INTO estimate_revision(estimate_id,revision,sheet)
                  VALUES (1,1,'{"issued":1}')""")
    migrate()

    def change(eid, action):
        version, = db.execute("SELECT version FROM quote WHERE id=%s", (eid,)).fetchone()
        change_status(db, dict(estimate=eid, action=action, version=version, reason="보류"))

    change(1, "resume")
    assert db.execute("SELECT stage,drafting,sheet FROM quote WHERE id=1").fetchone() == ("발행 완료", False, {"issued": 1})
    with pytest.raises(Conflict):
        change(1, "cancel")
    change(2, "resume")
    assert db.execute("SELECT stage,canceled FROM quote WHERE id=2").fetchone() == ("작성 중", False)
    change(3, "cancel")
    assert db.execute("SELECT stage,canceled FROM quote WHERE id=3").fetchone() == ("작성 중", True)
    change(3, "resume")
    assert db.execute("SELECT stage,canceled FROM quote WHERE id=3").fetchone() == ("작성 중", False)


def test_swap_estimates_with_same_kit(db, migrate):
    """통합 전후에 두 견적서의 번호가 맞바뀌어도 KIT 수량과 단가는 해당 문서에 남는다."""
    command.downgrade(CONFIG, "0035")
    db.execute("INSERT INTO customer(name) VALUES ('조립')")
    db.execute("INSERT INTO mail(title) VALUES ('첫 요청'),('둘째 요청')")
    db.execute("INSERT INTO quote(mid,customer_id,number) VALUES (1,1,'Q1'),(2,1,'Q2')")
    db.execute("INSERT INTO estimate(quote_id,number) VALUES (2,'E-2'),(1,'E-1')")
    db.execute("INSERT INTO kit(customer_id,name,cols,rows) VALUES (1,'제어 KIT',1,1)")
    db.execute("""INSERT INTO estimate_item(estimate_id,kit_id,quantity,price,code,name,composition,parts)
                  SELECT id,1,id*10,id*500,'K1','제어 KIT','1×1','[{"product":1,"quantity":1}]' FROM estimate""")
    original = read(db, ["estimate_item", "estimate"])
    migrate()
    assert db.execute("""SELECT q.id,q.number,i.kit_id,i.quantity,i.price FROM estimate_item i
                         JOIN quote q ON q.id=i.estimate_id ORDER BY q.id""").fetchall() == [
        (1, "E-1", 1, 20, 1000), (2, "E-2", 1, 10, 500)]
    command.downgrade(CONFIG, "0035")
    assert read(db, original) == original


@pytest.mark.parametrize("number", ["E-direct", "E-split"])
def test_customer_mismatch_keeps_original_estimate(db, migrate, number):
    command.downgrade(CONFIG, "0035")
    db.execute("INSERT INTO customer(name) VALUES ('제어'),('다른 고객')")
    db.execute("INSERT INTO mail(title) VALUES ('접수')")
    db.execute("INSERT INTO quote(mid,customer_id,number) VALUES (1,1,'Q1')")
    db.execute("""INSERT INTO estimate(quote_id,customer_id,number)
                  VALUES (1,NULL,'E-first'),(1,NULL,'E-split'),(NULL,1,'E-direct')""")
    original = read(db, ["estimate"])["estimate"]
    migrate("0036")
    db.execute("UPDATE quote SET customer_id=2 WHERE number=%s", (number,))
    with pytest.raises(RuntimeError, match="고객사"):
        migrate()
    assert read(db, ["legacy_estimate"])["legacy_estimate"] == original
    db.execute("UPDATE quote SET customer_id=1 WHERE number=%s", (number,))
    migrate()
    assert db.execute("SELECT to_regclass('legacy_estimate')").fetchone() == (None,)
