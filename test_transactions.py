import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psycopg
import pytest

import app


def post(url, data):
    try:
        with urlopen(Request(url, data=json.dumps(data).encode()), timeout=5) as response:
            return response.status
    except HTTPError as error:
        return error.code


def simultaneous(url, *payloads):
    ready = Barrier(len(payloads))

    def request(data):
        ready.wait(timeout=5)
        return post(url, data)

    with ThreadPoolExecutor(len(payloads)) as pool:
        return sorted(pool.map(request, payloads))


@pytest.fixture
def estimate(db, quote):
    with db.transaction():
        return app.create_estimate(db, {"quote": quote})


@pytest.fixture
def order(db, estimate):
    db.execute("UPDATE estimate_item SET price=0")
    return {
        "estimate": estimate,
        "due_date": "2027-05-20",
        "prices": {"1": 0, "2": 0},
        "quantities": {"1": 120, "2": 30},
    }


def test_concurrent_orders(db, order, web):
    assert simultaneous(web + "/orders", order, order) == [201, 409]
    assert db.execute("SELECT count(*) FROM sales_order").fetchone() == (1,)
    assert db.execute("SELECT quantity, price FROM sales_order_item ORDER BY id").fetchall() == [
        (120, 0),
        (30, 0),
    ]
    with urlopen(web + "/products", timeout=5) as response:
        catalog = json.load(response)
    assert catalog["orders"][0]["due_date"] == "2027-05-20"
    assert catalog["lines"][0]["parts"] == [{"product": 1, "quantity": 1}]
    with urlopen(web + "/data", timeout=5) as response:
        (mail,) = json.load(response)
    assert mail["time"] == "10:30"
    assert len(mail["created"]) == 19


def test_concurrent_prices(db, estimate, web):
    def change(price):
        return {
            "estimate": estimate,
            "version": 1,
            "lines": [
                {"kit_id": 2, "quantity": 120, "price": price},
                {"kit_id": 3, "quantity": 30, "price": price},
            ],
        }

    assert simultaneous(web + "/prices", change(0), change(100)) == [204, 409]
    assert db.execute("SELECT price FROM estimate_item ORDER BY id").fetchall() in (
        [(0,), (0,)],
        [(100,), (100,)],
    )


def test_stale_or_missing_order_values(db, order):
    for field, stale in [("prices", {"1": 1, "2": 0}), ("quantities", {"1": 119, "2": 30})]:
        with pytest.raises(ValueError):
            app.register_order(db, dict(order, **{field: stale}))
    db.execute("UPDATE estimate_item SET price=NULL WHERE id=1")
    with pytest.raises(ValueError):
        app.register_order(db, dict(order, prices={"1": None, "2": 0}))
    db.execute("UPDATE estimate_item SET price=0")
    db.execute("UPDATE quote_item SET quantity=121 WHERE product_id=1")
    with pytest.raises(ValueError):
        app.register_order(db, order)
    assert db.execute("SELECT * FROM sales_order").fetchall() == []
    app.register_order(db, dict(order, shortages={"1": 1}))


def test_failed_writes_roll_back(db, order):
    with pytest.raises(ValueError):
        app.save_prices(
            db,
            {
                "estimate": order["estimate"],
                "version": 1,
                "lines": [{"kit_id": 2, "quantity": 10, "price": 100}, {"kit_id": 3, "quantity": 0, "price": 1}],
            },
        )
    assert db.execute("SELECT quantity, price FROM estimate_item ORDER BY id").fetchall() == [(120, 0), (30, 0)]
    assert db.execute("SELECT version FROM estimate").fetchone() == (1,)
    db.execute("ALTER TABLE sales_order_item ADD CHECK (quantity <> 30)")
    with pytest.raises(psycopg.errors.CheckViolation):
        app.register_order(db, order)
    assert db.execute("SELECT * FROM sales_order").fetchall() == []
    assert db.execute("SELECT * FROM sales_order_item").fetchall() == []


def test_order_during_price_change(db, order, web):
    # 단가 변경이 아직 커밋되지 않은 상태에서 기존 내용으로 수주를 요청한다.
    with ThreadPoolExecutor(1) as pool:
        with db.transaction():
            app.save_prices(
                db,
                {
                    "estimate": order["estimate"],
                    "version": 1,
                    "lines": [
                        {"kit_id": 2, "quantity": 100, "price": 11},
                        {"kit_id": 3, "quantity": 30, "price": 0},
                    ],
                },
            )
            pending = pool.submit(post, web + "/orders", order)
            # 수주 요청이 실제로 이 트랜잭션의 잠금을 기다리는지 확인한 뒤 커밋한다.
            deadline = monotonic() + 3
            while not db.execute("""
                SELECT 1 FROM pg_locks
                WHERE transactionid = pg_current_xact_id()::xid AND NOT granted
            """).fetchone():
                assert monotonic() < deadline, "수주 요청이 단가 저장을 기다리지 않았습니다."
                sleep(0.01)
        assert pending.result() == 400
    assert db.execute("SELECT * FROM sales_order").fetchall() == []
    assert db.execute("SELECT * FROM sales_order_item").fetchall() == []


def test_failed_delete_restores_items(db, estimate):
    db.execute("CREATE TABLE extra_reference (eid bigint REFERENCES estimate)")
    db.execute("INSERT INTO extra_reference VALUES (%s)", (estimate,))
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        app.delete_record(db, "estimates", estimate, 2)
    assert db.execute("SELECT quantity FROM estimate_item ORDER BY id").fetchall() == [(120,), (30,)]
