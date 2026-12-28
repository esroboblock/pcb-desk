import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psycopg
import pytest

import app


pytestmark = pytest.mark.integration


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


def test_catalog(db, kit_estimate, web):
    with urlopen(web + "/products", timeout=5) as response:
        catalog = json.load(response)
    assert catalog["lines"][0]["parts"] == [{"product": 1, "quantity": 1}]
    with urlopen(web + "/data", timeout=5) as response:
        (mail,) = json.load(response)
    assert mail["time"] == "10:30"
    assert len(mail["created"]) == 19


def test_concurrent_prices(db, kit_estimate, web):
    def change(price):
        return {
            "estimate": kit_estimate,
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


def test_failed_writes_roll_back(db, kit_estimate):
    db.execute("UPDATE estimate_item SET price=0")
    with pytest.raises(ValueError):
        app.save_prices(
            db,
            {
                "estimate": kit_estimate,
                "version": 1,
                "lines": [{"kit_id": 2, "quantity": 10, "price": 100}, {"kit_id": 3, "quantity": 0, "price": 1}],
            },
        )
    assert db.execute("SELECT quantity, price FROM estimate_item ORDER BY id").fetchall() == [(120, 0), (30, 0)]
    assert db.execute("SELECT version FROM estimate").fetchone() == (1,)


def test_failed_delete_restores_items(db, kit_estimate):
    db.execute("CREATE TABLE extra_reference (eid bigint REFERENCES estimate)")
    db.execute("INSERT INTO extra_reference VALUES (%s)", (kit_estimate,))
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        app.delete_record(db, "estimates", kit_estimate, 2)
    assert db.execute("SELECT quantity FROM estimate_item ORDER BY id").fetchall() == [(120,), (30,)]


def test_concurrent_quote_numbers(db, quote, web):
    day = db.execute("SELECT to_char(now() AT TIME ZONE 'Asia/Seoul', 'YYMMDD')").fetchone()[0]
    assert db.execute("SELECT number FROM quote").fetchall() == [(f"Q{day}0001",)]
    for _ in range(4):
        db.execute("INSERT INTO mail(sender, sender_company_id, title) VALUES ('담당자', 1, '추가 요청')")
    requests = [{"id": mid, "customer": "테스트 전자"} for mid in (2, 3, 4, 4)]
    assert simultaneous(web + "/quotes", *requests) == [204] * 4
    # 같은 메일을 두 번 등록해도 한 건만 만들고 순번을 건너뛰지 않는다.
    numbers = [n for (n,) in db.execute("SELECT number FROM quote ORDER BY number")]
    assert numbers == [f"Q{day}{n:04}" for n in range(1, 5)]
    last = db.execute("SELECT id FROM quote WHERE number=%s", (numbers[-1],)).fetchone()[0]
    assert app.delete_record(db, "quotes", last, 0)[0] == 200
    assert post(web + "/quotes", {"id": 5, "customer": "테스트 전자"}) == 204
    assert db.execute("SELECT number FROM quote WHERE mid=5").fetchone() == (f"Q{day}0005",)


def test_concurrent_estimate_numbers(db, quote, web):
    day = db.execute("SELECT to_char(now() AT TIME ZONE 'Asia/Seoul', 'YYMMDD')").fetchone()[0]
    db.execute("INSERT INTO mail(sender_company_id) VALUES (1)")
    other = app.create_quote(db, 2, 1)
    app.update_item(db, {"quote": other, "action": "add", "product": 1})
    requests = [{"quote": quote}, {"quote": other}, {"quote": quote}]
    assert simultaneous(web + "/estimates", *requests) == [201] * 3
    numbers = "SELECT number FROM estimate ORDER BY number"
    assert db.execute(numbers).fetchall() == [(f"E-{day}{n:04}",) for n in (1, 2, 3)]
    # 실패한 생성은 번호를 쓰지 않고 삭제한 번호는 다시 쓰지 않는다.
    last = db.execute("SELECT id FROM estimate WHERE number=%s", (f"E-{day}0003",)).fetchone()[0]
    count = app.deletion_info(db, "estimates", last)["count"]
    assert app.delete_record(db, "estimates", last, count)[0] == 200
    db.execute("INSERT INTO mail(sender_company_id) VALUES (1)")
    assert post(web + "/estimates", {"quote": app.create_quote(db, 3, 1)}) == 400
    assert post(web + "/estimates", {"quote": quote}) == 201
    assert db.execute(numbers).fetchall() == [(f"E-{day}{n:04}",) for n in (1, 2, 4)]


def test_quote_status(db, quote, web):
    def status():
        with urlopen(web + "/data", timeout=5) as response:
            return json.load(response)[0]["status"]

    def change(canceled):
        return post(web + "/quote-status", {"quote": quote, "canceled": canceled, "reason": "중복"})

    assert status() == "접수"
    assert change(True) == 204
    assert status() == "취소"
    # 취소한 요청은 화면을 거치지 않고 요청해도 바꿀 수 없다.
    assert post(web + "/estimates", {"quote": quote}) == 409
    for data in (
        {"action": "remove", "item": 1},
        {"action": "add", "product": 1},
        {"action": "create", "name": "새 제품"},
        {"action": "update", "item": 1, "name": "바뀐 제품"},
    ):
        assert post(web + "/quote-items", dict(data, quote=quote)) == 409
    assert db.execute("SELECT product_id,name FROM quote_item JOIN product ON product.id=product_id ORDER BY quote_item.id").fetchall() == [
        (1, "제어"), (3, "전원")]
    assert db.execute("SELECT count(*) FROM estimate").fetchone() == (0,)
    assert change(False) == 204
    assert status() == "접수"
    assert post(web + "/estimates", {"quote": quote}) == 201
    assert status() == "완료"
    assert change(True) == 409
    assert status() == "완료"
    assert app.delete_record(db, "estimates", 1, 2)[0] == 200
    assert status() == "접수"
    assert change("yes") == 400
    assert post(web + "/quote-status", {"quote": 99, "canceled": True, "reason": "중복"}) == 400


def test_cancel_and_estimate_race(db, quote, web):
    # 견적서 생성과 취소가 동시에 와도 한쪽만 성공한다.
    ready = Barrier(2)

    def send(args):
        ready.wait(timeout=5)
        return post(*args)

    with ThreadPoolExecutor(2) as pool:
        made, canceled = pool.map(
            send,
            [
                (web + "/estimates", {"quote": quote}),
                (web + "/quote-status", {"quote": quote, "canceled": True, "reason": "중복"}),
            ],
        )
    assert (made, canceled) in ((201, 409), (409, 204))
