import psycopg
import pytest


pytestmark = pytest.mark.integration


@pytest.fixture
def demo_db(db):
    db.execute(
        "CREATE TABLE demo_state (singleton boolean PRIMARY KEY CHECK(singleton), seeded boolean NOT NULL)"
    )
    db.execute("INSERT INTO demo_state VALUES (true, false)")
    return db


def test_seed_once_and_reset(demo_db):
    import app
    import demo

    db = demo_db
    demo.populate(db)
    count = db.execute("SELECT count(*) FROM mail").fetchone()[0]
    assert db.execute("SELECT count(*) FROM mail WHERE body LIKE '%제품 크기%배열%요청 수량%'").fetchone() == (6,)
    assert db.execute("SELECT count(*) FROM mail WHERE title LIKE '[혼합 키트]%'").fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM quote").fetchone() == (3,)
    assert db.execute("SELECT sum(quantity) FROM kit_product GROUP BY kit_id HAVING count(*)=2").fetchall() == [
        (3,)
    ]
    # 공정에 든 사양서가 세 장 있고, 화면에서 저장한 것처럼 수주의 값과 같다.
    assert db.execute("""SELECT number LIKE 'W-%',p.process,(SELECT count(*) FROM process_scan WHERE sheet_id=s.id),jsonb_array_length(rows)
                         FROM spec_sheet s JOIN process_place p ON p.sheet_id=s.id ORDER BY id""").fetchall() == [
        (True, "P3", 3, 2), (True, "P2", 2, 1), (True, "P1", 1, 1)]
    assert db.execute("""SELECT bool_and(m.sheet_id=s.id AND m.status='투입' AND r->'cells'->>'name'=m.spec->>'name' AND r->'cells'->>'quantity'=m.quantity::text)
                         FROM spec_sheet s, jsonb_array_elements(rows) r JOIN order_model m ON m.id=(r->>'model')::int""").fetchone() == (True,)
    # 태그 넷이 메일에 붙어 있고, 여러 개가 붙은 메일도 있다. 태그마다 적은 제목의 메일이 모두 있다.
    assert db.execute("SELECT name,(SELECT count(*) FROM mail_tag WHERE tag_id=tag.id) FROM tag ORDER BY id").fetchall() == [
        ("견적요청", 4), ("발주요청", 2), ("납기문의", 3), ("긴급", 1)]
    assert db.execute("SELECT max(n) FROM (SELECT count(*) n FROM mail_tag GROUP BY mail_id) t").fetchone() == (3,)
    board = db.execute("SELECT version FROM process_board").fetchone()[0]
    assert not db.execute("SELECT 1 FROM business_history").fetchall()
    assert app.create_app().test_client().post("/product-size", json=dict(product=1, width=1, height=2)).status_code == 204
    db.execute("DELETE FROM mail WHERE id=1")
    db.execute("UPDATE product SET layers=8")
    demo.populate(db)
    assert db.execute("SELECT count(*) FROM mail").fetchone() == (count - 1,)
    assert db.execute("SELECT DISTINCT layers FROM product").fetchall() == [(8,)]
    assert db.execute("SELECT action FROM business_history").fetchall() == [("resize",)]
    # 초기화하면 수집한 메일과 발송 요청, 대조 키, 태그, 저장 필터도 비운다.
    db.execute("INSERT INTO external_mail(source,account,folder,uid,mid,collected,sent) VALUES ('sample','sales','Sent','1',2,true,true)")
    db.execute("""WITH request AS (INSERT INTO mail_dispatch(request_id,source,account,payload,order_id) VALUES (gen_random_uuid(),'sample','sales','{}',1) RETURNING request_id)
                  INSERT INTO dispatch_key SELECT request_id,1,'<key>' FROM request""")
    db.execute("INSERT INTO tag(name) VALUES ('직접 추가')")
    db.execute("INSERT INTO mail_tag SELECT 2,max(id) FROM tag")
    db.execute("""INSERT INTO saved_filter(owner_id,target_kind,name,conditions) VALUES ('standalone','mail','직접 저장','{"direction":"sent","words":"가"}')""")
    demo.populate(db, reset=True)
    assert not db.execute("SELECT 1 FROM tag WHERE name='직접 추가' UNION ALL SELECT 1 FROM saved_filter").fetchall()
    assert not db.execute("SELECT 1 FROM business_history").fetchall()
    assert db.execute("SELECT (SELECT count(*) FROM external_mail),(SELECT count(*) FROM mail_dispatch),(SELECT count(*) FROM dispatch_key)").fetchone() == (0, 0, 0)
    assert db.execute("SELECT count(*) FROM process_place").fetchone() == (3,)
    assert db.execute("SELECT version FROM process_board").fetchone()[0] > board
    assert db.execute("SELECT count(*) FROM mail").fetchone() == (count,)
    assert db.execute("SELECT min(id) FROM mail").fetchone() == (1,)


def test_order_examples_added_once(db):
    import samples

    def state():
        return [db.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall()
                for table in ("customer", "product", "mail", "quote", "estimate", "sales_order", "order_model", "order_mail")]

    db.execute("INSERT INTO customer(name) VALUES ('다온시스템')")
    db.execute("INSERT INTO product(customer_id,code,name) VALUES (1,'DS-CM03','직접 등록한 제품')")
    assert samples.insert_orders(db)
    rows = db.execute("""
        SELECT c.name,m.spec->>'name',m.type,m.quantity,m.status,m.estimate_id IS NOT NULL,
               m.analysis,(SELECT count(*) FROM order_mail WHERE order_id=o.id),
               (SELECT count(*) FROM estimate e, jsonb_array_elements(e.sheet->'rows') r WHERE (r->>'order_model')::int=m.id)
        FROM order_model m JOIN sales_order o ON o.id=m.order_id JOIN customer c ON c.id=o.customer_id ORDER BY m.id""").fetchall()
    assert rows == [
        ("한빛전자", "HB-PD05 전원 분배 보드", "신규", 200, "대기", True, "", 1, 0), ("한빛전자", "HB-DP01 표시 보드", "반복", 500, "대기", True, "", 1, 0),
        ("다온시스템", "DS-CM03 통신 모듈 보드", "반복", 1000, "대기", False, "", 1, 0), ("다온시스템", "DS-IO08 입출력 보드", "신규", 60, "대기", False, "분석", 1, 0),
        ("세림테크", "SR-HM01 습도 센서 보드", "반복", 900, "대기", False, "", 1, 1), ("세림테크", "SR-HM02 습도 센서 연결 보드", "신규", 300, "대기", False, "완료", 1, 1),
        ("모아로보틱스", "MR-DV06 구동 보드", "반복", 240, "대기", False, "", 2, 0), ("모아로보틱스", "MR-SW02 스위치 보드", "신규", 480, "대기", False, "완료", 2, 0)]
    # 견적서는 단가가 있고, 발주로 늘린 수량은 견적서에 적은 수량과 다르다.
    assert db.execute("""SELECT drafting,(SELECT count(sent) FROM estimate_revision WHERE estimate_id=e.id),
                                jsonb_path_query_array(sheet,'$.rows[*].cells.pcs'),jsonb_path_query_array(sheet,'$.rows[*].cells.amount')
                         FROM estimate e ORDER BY id""").fetchall() == [
        (False, 1, ["200", "300"], ["840000", "285000"]), (True, 0, ["900", "300"], ["387000", "234000"])]
    # 메일에 적은 값과 화면의 값이 같다.
    for name, quantity, due, body in db.execute("""
            SELECT m.spec->>'name',m.quantity,m.due_date::text,(SELECT string_agg(body,' ') FROM order_mail l JOIN mail ON id=l.mid WHERE order_id=m.order_id)
            FROM order_model m""").fetchall():
        assert name in body and f"수량 {quantity:,}개 · 납기 {due}" in body
    # 이미 있던 고객사와 제품은 그대로고 두 번째에는 아무것도 바뀌지 않는다.
    assert db.execute("SELECT code,name FROM product WHERE id=1").fetchone() == ("DS-CM03", "직접 등록한 제품")
    before = state()
    assert not samples.insert_orders(db)
    assert state() == before


def test_seed_retry(demo_db):
    import demo

    db = demo_db
    db.execute("ALTER TABLE quote_item ADD CONSTRAINT fail_seed CHECK (array_none)")
    with pytest.raises(psycopg.errors.CheckViolation):
        demo.populate(db)
    assert db.execute("SELECT count(*) FROM customer").fetchone() == (0,)
    assert db.execute("SELECT seeded FROM demo_state").fetchone() == (False,)
    db.execute("ALTER TABLE quote_item DROP CONSTRAINT fail_seed")
    demo.populate(db)
    assert db.execute("SELECT seeded FROM demo_state").fetchone() == (True,)


def test_normal_database_refused(db, quote):
    import demo

    with pytest.raises(SystemExit):
        demo.run(reset=True)
    with pytest.raises(SystemExit):
        demo.populate(db, reset=True)
    assert db.execute("SELECT count(*) FROM quote_item").fetchone() == (2,)


def test_empty_demo_stays_empty(demo_db):
    import demo

    db = demo_db
    demo.populate(db)
    db.execute("TRUNCATE customer CASCADE")
    demo.populate(db)
    assert db.execute("SELECT count(*) FROM customer").fetchone() == (0,)


def test_failed_reset_keeps_user_changes(demo_db):
    import demo

    db = demo_db
    demo.populate(db)
    db.execute("UPDATE product SET layers=8")
    db.execute("ALTER TABLE quote_item ADD CONSTRAINT fail_reset CHECK (array_none) NOT VALID")
    with pytest.raises(psycopg.errors.CheckViolation):
        demo.populate(db, reset=True)
    assert db.execute("SELECT DISTINCT layers FROM product").fetchall() == [(8,)]
    assert db.execute("SELECT seeded FROM demo_state").fetchone() == (True,)
