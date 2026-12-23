import os
import subprocess
import sys
from pathlib import Path

import pytest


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
        app.create_server(port=0)


def test_empty_migrations_and_restarts(db, migrate):
    import app

    migrate()
    for table in (
        "customer",
        "mail",
        "quote",
        "product",
        "kit",
        "kit_product",
        "quote_item",
        "estimate",
        "estimate_item",
        "sales_order",
        "sales_order_item",
    ):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
    db.execute("INSERT INTO customer(name) VALUES ('보존')")
    for _ in range(2):
        with app.create_server(port=0):
            pass
    assert db.execute("SELECT * FROM customer").fetchall() == [(1, "보존")]
    assert db.execute("SELECT * FROM mail").fetchall() == []


def test_incomplete_schema(db):
    import app

    db.execute("DROP TABLE sales_order_item")
    with pytest.raises(SystemExit, match="sales_order_item"):
        app.create_server(port=0)


def test_missing_connection(monkeypatch):
    import app

    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(SystemExit, match="DATABASE_URL"):
        app.create_server(port=0)
