import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest


pytestmark = pytest.mark.common


def test_import_without_database(tmp_path):
    # DB가 없어도 import할 수 있고 DB 파일이나 서버를 만들지 않는다.
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).parent))
    env.pop("DATABASE_URL", None)
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            """
import sys
def check(event, args):
    if event in ("sqlite3.connect", "socket.bind", "socket.connect"):
        raise AssertionError(event)
sys.addaudithook(check)
import app
""",
        ],
        check=False,
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert not list(tmp_path.iterdir())


def test_unprepared_database(empty_database):
    import app

    with pytest.raises(SystemExit, match="alembic upgrade head"):
        app.main(["--port", "0"])
    with pytest.raises(app.StartupError, match="alembic upgrade head"):
        app.create_app()


def test_empty_migrations_and_restarts(db, migrate):
    import app

    migrate()
    for table in (
        "business_history",
        "customer",
        "mail",
        "quote",
        "quote_counter",
        "quote_combo",
        "product",
        "kit",
        "kit_product",
        "quote_item",
        "estimate_counter",
        "legacy_estimate_map",
        "quote_revision",
        "quote_send",
        "quote_unsend",
        "quote_mail",
        "estimate",
        "estimate_item",
        "order_counter",
        "sales_order",
        "sales_order_item",
        "order_model",
        "order_mail",
    ):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
    db.execute("INSERT INTO customer(name) VALUES ('보존')")
    for _ in range(2):
        app.create_app()
    assert db.execute("SELECT id,name FROM customer").fetchall() == [(1, "보존")]
    assert db.execute("SELECT * FROM mail").fetchall() == []


def test_existing_quotes_get_numbers(empty_database, migrate):
    migrate("0001")
    with psycopg.connect(empty_database, autocommit=True) as db:
        db.execute("INSERT INTO customer(name) VALUES ('기존 고객')")
        # 한국 시간으로 12월 22일 한 건, 23일 두 건이다. 등록 순서는 id 순서와 다르다.
        for created in ("2026-12-23 09:00+09", "2026-12-22 15:00+00", "2026-12-22 14:59+00"):
            db.execute("""WITH m AS (INSERT INTO mail(sender_company_id) VALUES (1) RETURNING id)
                          INSERT INTO quote(mid, customer_id, created) SELECT id, 1, %s FROM m""", (created,))
        db.execute("INSERT INTO product(customer_id, code, name, layers) VALUES (1, 'OLD-1', '기존 제품', 4)")
        db.execute("INSERT INTO quote_item(quote_id, product_id, quantity) VALUES (1, 1, 10)")
        db.execute("INSERT INTO kit(customer_id, name, cols, rows) VALUES (1, '기존 키트', 1, 1)")
        db.execute("INSERT INTO estimate(quote_id) VALUES (1)")
        db.execute("""INSERT INTO estimate_item(estimate_id, kit_id, quantity, code, name, composition, parts)
                      VALUES (1, 1, 10, 'K-0001', '기존 키트', '1×1', '[{"product": 1, "quantity": 1}]')""")
        migrate()
        assert db.execute("SELECT legacy_number, canceled FROM quote ORDER BY id").fetchall() == [
            ("Q2612230002", False),
            ("Q2612230001", False),
            ("Q2612220001", False),
        ]
        assert db.execute("SELECT day::text, last FROM quote_counter ORDER BY day").fetchall() == [
            ("2026-12-22", 1),
            ("2026-12-23", 2),
        ]
        assert db.execute("SELECT code, layers, finish, drill_holes FROM product").fetchall() == [
            ("OLD-1", 4, None, None)
        ]
        assert db.execute("SELECT array_none, array_cols FROM quote_item").fetchall() == [(False, None)]
        assert db.execute("SELECT kit_id, quantity FROM estimate_item").fetchall() == [(1, 10)]
        assert db.execute("SELECT sheet FROM estimate").fetchall() == [(None,)]


def test_existing_estimates_get_numbers(empty_database, migrate):
    migrate("0003")
    with psycopg.connect(empty_database, autocommit=True) as db:
        db.execute("INSERT INTO customer(name) VALUES ('기존 고객')")
        db.execute("INSERT INTO mail(sender_company_id) VALUES (1)")
        db.execute("INSERT INTO quote(mid, customer_id, number) VALUES (1, 1, 'Q2612220001')")
        for created in ("2026-12-23 09:00+09", "2026-12-22 15:00+00", "2026-12-22 14:59+00"):
            db.execute("INSERT INTO estimate(quote_id, created) VALUES (1, %s)", (created,))
        migrate()
        assert db.execute("SELECT q.number FROM legacy_estimate_map m JOIN quote q ON m.quote_id=q.id ORDER BY m.estimate_id").fetchall() == [
            ("E-2612230002",),
            ("E-2612230001",),
            ("E-2612220001",),
        ]
        assert db.execute("SELECT day::text, last FROM estimate_counter ORDER BY day").fetchall() == [
            ("2026-12-22", 1),
            ("2026-12-23", 2),
        ]


@pytest.mark.parametrize("table", ["sales_order_item", "business_history"])
def test_incomplete_schema(db, table):
    import app

    db.execute(f"DROP TABLE {table}")
    with pytest.raises(SystemExit, match=table):
        app.main(["--port", "0"])
    with pytest.raises(app.StartupError, match=table):
        app.create_app()


def test_missing_connection(monkeypatch):
    import app

    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(SystemExit, match="DATABASE_URL"):
        app.main(["--port", "0"])
    with pytest.raises(app.StartupError, match="DATABASE_URL"):
        app.create_app()
