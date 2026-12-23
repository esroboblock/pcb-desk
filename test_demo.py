import psycopg
import pytest


@pytest.fixture
def demo_db(db):
    db.execute(
        "CREATE TABLE demo_state (singleton boolean PRIMARY KEY CHECK(singleton), seeded boolean NOT NULL)"
    )
    db.execute("INSERT INTO demo_state VALUES (true, false)")
    return db


def test_seed_once_and_reset(demo_db):
    import demo

    db = demo_db
    demo.populate(db)
    count = db.execute("SELECT count(*) FROM mail").fetchone()
    assert db.execute("SELECT count(*) FROM mail WHERE body LIKE '%제품 크기%배열%요청 수량%'").fetchone() == (6,)
    assert db.execute("SELECT count(*) FROM mail WHERE title LIKE '[혼합 키트]%'").fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM quote").fetchone() == (1,)
    assert db.execute("SELECT sum(quantity) FROM kit_product GROUP BY kit_id HAVING count(*)=2").fetchall() == [
        (3,)
    ]
    db.execute("DELETE FROM mail WHERE id NOT IN (SELECT mid FROM quote)")
    db.execute("UPDATE product SET layers=8")
    demo.populate(db)
    assert db.execute("SELECT count(*) FROM mail").fetchone() == (1,)
    assert db.execute("SELECT DISTINCT layers FROM product").fetchall() == [(8,)]
    demo.populate(db, reset=True)
    assert db.execute("SELECT count(*) FROM mail").fetchone() == count
    assert db.execute("SELECT min(id) FROM mail").fetchone() == (1,)


def test_seed_retry(demo_db):
    import demo

    db = demo_db
    db.execute("ALTER TABLE quote_item ADD CONSTRAINT fail_seed CHECK (quantity < 10)")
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
    db.execute("ALTER TABLE quote_item ADD CONSTRAINT fail_reset CHECK (quantity < 10) NOT VALID")
    with pytest.raises(psycopg.errors.CheckViolation):
        demo.populate(db, reset=True)
    assert db.execute("SELECT DISTINCT layers FROM product").fetchall() == [(8,)]
    assert db.execute("SELECT seeded FROM demo_state").fetchone() == (True,)
