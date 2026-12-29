import os
from pathlib import Path
from threading import Thread
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg.conninfo import make_conninfo
from werkzeug.serving import make_server


@pytest.fixture
def empty_database(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.fail("별도 PostgreSQL 18 테스트 DB의 TEST_DATABASE_URL을 설정하세요.")
    schema = "test_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(f"CREATE SCHEMA {schema}")
        try:
            dsn = make_conninfo(url, options=f"-csearch_path={schema}")
            monkeypatch.setenv("DATABASE_URL", dsn)
            yield dsn
        finally:
            admin.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
def migrate():
    config = Config(str(Path(__file__).with_name("alembic.ini")))
    return lambda revision="head": command.upgrade(config, revision)


@pytest.fixture
def db(empty_database, migrate):
    migrate()
    with psycopg.connect(empty_database, autocommit=True) as connection:
        yield connection


@pytest.fixture
def registered_products(db):
    """거래처·메일·제품만 등록하고 견적번호는 발급하지 않는다."""

    with db.transaction():
        db.execute("INSERT INTO customer(name) VALUES ('테스트 전자'), ('다른 고객')")
        db.execute("""INSERT INTO mail(sender, sender_company_id, title, body, time)
                      VALUES ('담당자', 1, '견적 요청', '제어 120개, 전원 30개', '10:30')""")
        db.execute("""INSERT INTO product(customer_id, code, name) VALUES
                      (1, 'CTRL', '제어'), (2, 'OTHER', '타사 제품'), (1, 'PWR', '전원')""")
        db.execute("INSERT INTO kit(customer_id, name, cols, rows) VALUES (2, '타사 키트', 1, 1)")
        db.execute("INSERT INTO kit_product(customer_id, kit_id, product_id, quantity) VALUES (2, 1, 2, 1)")


@pytest.fixture
def quote(db, registered_products):
    import app
    with db.transaction():
        qid = app.create_quote(db, 1, 1)
        db.execute("INSERT INTO quote_item(quote_id, product_id) VALUES (1, 1), (1, 3)")
    return qid


@pytest.fixture
def kit_estimate(db, quote):
    """0002 이전에 만든 키트 견적서. 지금은 새로 만들 수 없지만 계속 저장하고 수주할 수 있다."""
    import app

    with db.transaction():
        eid = app.insert_estimate(db, quote, None)
        for pid, qty in ((1, 120), (3, 30)):
            kid = db.execute(
                """INSERT INTO kit(customer_id, name, cols, rows)
                   SELECT customer_id, name, 1, 1 FROM product WHERE id=%s RETURNING id""",
                (pid,),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO kit_product(customer_id, kit_id, product_id, quantity) VALUES (1, %s, %s, 1)", (kid, pid)
            )
            app.insert_line(db, eid, kid, qty)
    return eid


@pytest.fixture
def web(db, request):
    import app

    path = getattr(request, "param", "/")
    with make_server("127.0.0.1", 0, app.create_app(base_path=path), threaded=True) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}{path.rstrip('/')}"
        finally:
            server.shutdown()
            thread.join()


SCREEN = "import(new URL('./frontend/app.js',document.baseURI))"


def finish_analysis(db, *models):
    """발주에 올린 신규 모델의 제품 분석을 적힌 사양 그대로 마친다. 고르지 않으면 분석 중인 모델 모두다."""
    import app

    for mid, spec, kind in db.execute("SELECT id,spec,type FROM order_model WHERE status='대기' AND analysis='분석' ORDER BY id").fetchall():
        if not models or mid in models:
            app.analyze_model(db, {"model": mid, "seen": {"spec": spec, "type": kind}, "spec": spec, "type": kind, "done": True})


def seen(db, *, product=None, item=None, kit=None):
    """제품, 견적요청의 품목, 키트를 고치는 화면이 읽은 값. 저장할 때 함께 보낸다."""
    from backend.kits.service import list_kits
    from backend.products.service import list_products
    from backend.quote_requests.service import list_items

    if kit:
        return next(row for row in list_kits(db) if row["id"] == kit)
    line = next(row for row in list_items(db) if row["id"] == item) if item else {"product_id": product}
    return {**next(row for row in list_products(db) if row["id"] == line["product_id"]), **line}


def has_malgun(page):
    """맑은 고딕이 있는지. 종이의 칸 너비는 이 글꼴로 정했으므로 없으면 한 줄에 들어가는지 확인하지 못한다."""
    return page.evaluate("""() => new FontFace('probe','local("Malgun Gothic")').load().then(() => true, () => false)""")


def desk_value(page, code):
    """열린 화면이 쓰는 자료와 상태를 읽는다. code는 frontend/app.js가 내보낸 것(desk)을 받는 함수다."""
    return page.evaluate(code, page.evaluate_handle(SCREEN))


def desk_wait(page, code):
    """desk_value와 같은 함수가 참이 될 때까지 기다린다. async 함수는 늘 참으로 읽히므로 넘기지 않는다."""
    page.wait_for_function(code, arg=page.evaluate_handle(SCREEN))


def handoff_data(db, quote):
    """의뢰 직전 모든 품목의 분석을 마치고 최신 버전을 읽는다."""
    from backend.quote_requests.service import review_item

    def payload():
        version, = db.execute("SELECT review_version FROM quote WHERE id=%s", (quote,)).fetchone()
        return dict(quote=quote, version=version)

    for item, in db.execute("SELECT id FROM quote_item WHERE quote_id=%s ORDER BY id", (quote,)):
        review_item(db, dict(payload(), item=item, decision="완료"))
    return payload()
