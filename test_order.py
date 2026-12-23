"""발주 메일로 받은 수주의 상태, 메모, 메일과 이전 수주를 옮기는 마이그레이션."""

import json
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config

import app
from test_transactions import post, simultaneous


@pytest.fixture
def mails(db, quote):
    """메일 1은 견적요청으로 등록했고 2와 3은 아직 등록하지 않았다."""
    db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','발주서'), ('다른 사람','추가 발주')")


@pytest.fixture
def order(db, mails):
    return app.receive_order(db, {"mail": 2, "customer": 1})


def change(db, order, action, **data):
    version = db.execute("SELECT version FROM sales_order WHERE id=%s", (order,)).fetchone()[0]
    app.change_order(db, {"order": order, "action": action, "version": version, **data})


def state(db, order):
    return db.execute(f"SELECT {app.ORDER_STATUS},number,cancel_reason FROM sales_order o WHERE id=%s", (order,)).fetchone()


def links(db, order):
    return db.execute("SELECT mid,note FROM order_mail WHERE order_id=%s ORDER BY mid", (order,)).fetchall()


def test_receive(db, mails, web):
    # 두 번 눌러도 한 건만 만든다. 견적요청과 동시에 등록하면 먼저 한 쪽만 남는다.
    first = {"mail": 2, "customer": 1}
    assert simultaneous(web + "/orders", first, first) == [201, 409]
    (order,) = db.execute("SELECT id FROM sales_order").fetchone()
    assert state(db, order) == ("대기", None, "")
    assert links(db, order) == [(2, "")]
    assert db.execute("SELECT customer_id,estimate_id,due_date FROM sales_order").fetchone() == (1, None, None)
    assert post(web + "/quotes", {"id": 2, "customer": "테스트 전자"}) == 409
    # 견적요청으로 등록한 메일은 그 고객사의 수주로만 받는다.
    assert post(web + "/orders", {"mail": 1, "customer": 2}) == 409
    assert post(web + "/orders", {"mail": 1, "customer": 1}) == 201
    assert post(web + "/quotes", {"id": 1, "customer": "테스트 전자"}) == 204
    assert post(web + "/orders", {"mail": 3, "customer": 99}) == 409
    for wrong in ({"mail": 99, "customer": 1}, {"mail": "3", "customer": 1}, {"mail": 3, "customer": True}, {"mail": 3}):
        assert post(web + "/orders", wrong) == 400
    assert db.execute("SELECT count(*) FROM sales_order").fetchone() == (2,)
    rows = {row["id"]: row for row in app.PostgresMailbox(db, "staff").messages()}
    assert [(rows[i]["ordered"], bool(rows[i]["qid"])) for i in (1, 2, 3)] == [(True, True), (True, False), (False, False)]


def test_cancel_and_resume(db, order, web):
    with pytest.raises(app.Invalid):
        change(db, order, "cancel", reason="  ")
    with pytest.raises(app.Invalid):
        change(db, order, "cancel", reason="가" * 301)
    with pytest.raises(app.Conflict):
        change(db, order, "resume")
    cancel = {"order": order, "action": "cancel", "version": 1, "reason": " 고객이 거둠 "}
    assert simultaneous(web + "/order-status", cancel, cancel) == [204, 409]
    assert state(db, order) == ("취소", None, "고객이 거둠")
    for path, data in (("/order-memo", {"memo": "가", "before": ""}), ("/order-mails", {"mail": 3, "action": "link"}),
                       ("/order-mails", {**current_link(db, order, 2), "action": "remove"}), ("/order-status", {"action": "cancel", "version": 2, "reason": "또"}),
                       ("/order-status", {"action": "resume", "version": 1})):
        assert post(web + path, {"order": order, **data}) == 409
    change(db, order, "resume")
    assert state(db, order) == ("대기", None, "")
    with pytest.raises(ValueError):
        change(db, order, "send")
    with pytest.raises(app.Conflict, match="삭제한 수주"):
        app.lock_order(db, 99)


def current_link(db, order, mid):
    version = db.execute("SELECT xmin::text FROM order_mail WHERE order_id=%s AND mid=%s", (order, mid)).fetchone()[0]
    return {"order": order, "mail": mid, "version": version}


def test_memo_and_mails(db, order, web):
    assert post(web + "/order-memo", {"order": order, "memo": "납품은 본사\r\n", "before": ""}) == 204
    assert post(web + "/order-memo", {"order": order, "memo": "예전 화면", "before": ""}) == 409
    assert db.execute("SELECT memo FROM sales_order").fetchone() == ("납품은 본사",)
    app.link_mail(db, {"order": order, "mail": 3, "action": "link", "note": " 도면 "})
    app.link_mail(db, {"order": order, "mail": 1, "action": "link"})
    assert links(db, order) == [(1, ""), (2, ""), (3, "도면")]
    # 메모를 고쳐도 먼저 이은 차례는 그대로다.
    app.link_mail(db, {**current_link(db, order, 2), "action": "update", "note": "발주서"})
    linked = db.execute("SELECT mid FROM order_mail ORDER BY linked,mid").fetchall()
    assert linked == [(2,), (3,), (1,)]
    app.link_mail(db, {**current_link(db, order, 1), "action": "remove"})
    # 이어진 메일은 지울 수 없고 수주를 지우면 메일은 남아 다시 등록할 수 있다.
    assert app.delete_record(db, "mail", 2, 0) == (409, {"links": [{"kind": "orders", "id": order}], "count": 0})
    assert {"kind": "orders", "id": order} in app.deletion_info(db, "customers", 1)["links"]
    db.execute("""UPDATE sales_order SET sheet='{"rows": [{"cells": {"model": "가"}, "product": 3}]}'""")
    assert {"kind": "orders", "id": order} in app.deletion_info(db, "products", 3)["links"]
    assert app.delete_record(db, "orders", order, 1) == (200, {})
    assert links(db, order) == []
    assert app.receive_order(db, {"mail": 2, "customer": 2}) == order + 1


def test_registered_orders(db, kit_estimate, web):
    db.execute("UPDATE estimate_item SET price=0")
    data = {"estimate": kit_estimate, "due_date": "2027-05-20",
            "prices": {"1": 0, "2": 0}, "quantities": {"1": 120, "2": 30}}
    order = app.register_order(db, data)
    status, number, _ = state(db, order)
    assert status == "등록" and number.startswith("SO-") and number.endswith("0001")
    change(db, order, "cancel", reason="잘못 등록")
    assert state(db, order) == ("취소", number, "잘못 등록")
    # 취소한 수주도 견적서에 남아 있으므로 하나 더 등록하지 않는다. 재개하면 등록으로 돌아가고 번호도 그대로다.
    assert post(web + "/orders", data) == 409
    change(db, order, "resume")
    assert state(db, order) == ("등록", number, "")


ROWS = [{"cells": {"model": "가", "pcs": "10", "price": "5", "amount": "50"}, "product": 1},
        {"cells": {"model": "나", "pcs": "10", "price": "5", "amount": "50"}, "format": {"model": {"color": "red"}}},
        {"cells": {"model": "필름", "amount": "7"}, "fee": True}]


@pytest.fixture
def before_orders(empty_database, migrate):
    """0013의 수주. 1은 견적요청 있는 표, 2는 견적요청 없는 표(별도 비용만), 3은 키트 수주다."""
    migrate("0013")
    with psycopg.connect(empty_database, autocommit=True) as db:
        db.execute("INSERT INTO customer(name) VALUES ('가 전자'), ('나 전자')")
        db.execute("INSERT INTO mail(title) VALUES ('견적 요청')")
        db.execute("INSERT INTO quote(mid,customer_id,number) VALUES (1,2,'Q1')")
        db.execute("INSERT INTO product(customer_id,code,name) VALUES (2,'P-1','가')")
        sheets = [json.dumps({"head": {}, "rows": rows}) for rows in (ROWS, ROWS[2:])]
        db.execute("INSERT INTO estimate(quote_id,customer_id,number,sheet) VALUES (1,NULL,'E1',%s), (NULL,1,'E2',%s), (1,NULL,'E3',NULL)",
                   sheets)
        db.execute("INSERT INTO estimate_revision(estimate_id,revision,sheet) VALUES (1,2,%s), (2,1,%s)", sheets)
        db.execute("""INSERT INTO sales_order(estimate_id,due_date,created,sheet,revision) VALUES
                      (1,'2027-01-05','2026-12-01 10:00+09',%s,2), (2,'2027-02-05','2026-12-02 10:00+09',%s,1),
                      (3,'2027-03-05','2026-12-03 10:00+09',NULL,NULL)""", sheets)
        yield db


def back():
    command.downgrade(Config(str(Path(__file__).with_name("alembic.ini"))), "0013")


def test_existing_orders(before_orders, migrate):
    db = before_orders
    old = db.execute("SELECT id,estimate_id,due_date,created,sheet,revision FROM sales_order ORDER BY id").fetchall()
    migrate("0014")
    assert db.execute(f"""SELECT id,number,customer_id,{app.ORDER_STATUS},registered=created
                          FROM sales_order o ORDER BY id""").fetchall() == [
        (1, "SO-0001", 2, "등록", True), (2, "SO-0002", 1, "등록", True), (3, "SO-0003", 2, "등록", True)]
    assert db.execute("SELECT id,estimate_id,due_date,created,sheet,revision FROM sales_order ORDER BY id").fetchall() == old
    back()
    assert db.execute("SELECT id,estimate_id,due_date,created,sheet,revision FROM sales_order ORDER BY id").fetchall() == old
    migrate("0014")


@pytest.mark.parametrize("change", [
    "UPDATE sales_order SET memo='확인' WHERE id=1",
    "UPDATE sales_order SET canceled=true,cancel_reason='중복' WHERE id=3",
    "UPDATE sales_order SET registered=NULL WHERE id=1",
    "UPDATE sales_order SET number='SO-2612230001' WHERE id=1",
    "UPDATE sales_order SET due_date=NULL WHERE id=1",
    "INSERT INTO order_mail(order_id,mid) VALUES (1,1)",
    "INSERT INTO sales_order(customer_id) VALUES (1)",
])
def test_downgrade_keeps_new_orders(before_orders, migrate, change):
    db = before_orders
    migrate("0014")
    db.execute(change)
    kept = db.execute("SELECT * FROM sales_order ORDER BY id").fetchall()
    with pytest.raises(RuntimeError, match="되돌릴 수 없습니다"):
        back()
    assert db.execute("SELECT * FROM sales_order ORDER BY id").fetchall() == kept
