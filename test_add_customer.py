"""고객사를 추가하고 이름을 고치는 규칙. 대소문자와 띄어쓰기 개수만 다른 이름은 같은 고객사다."""
import unicodedata

import pytest

import app
import identity
from backend.customers import service as customers
from test_order import model, new_order
from test_spec_sheet import body
from test_transactions import post, simultaneous

pytestmark = pytest.mark.module


@pytest.fixture
def send(db, quote):
    """고객사와 견적요청 권한으로 보내고 (상태, 본문이나 새 번호)를 돌려준다. 고객사 1은 테스트 전자, 2는 다른 고객이다."""
    client = app.create_app(user_provider=lambda: identity.Actor("editor", "작성자", {"customers", "quotes"})).test_client()

    def send(path, **data):
        answer = client.post(path, json=data)
        return answer.status_code, answer.json or answer.headers.get("Location")
    return send


def names(db):
    return [name for name, in db.execute("SELECT name FROM customer ORDER BY id")]


def history(db):
    return db.execute("SELECT area,target_kind,target_id,action FROM business_history WHERE target_kind='customer' ORDER BY id").fetchall()


def test_add(db, send):
    """다듬은 이름으로 추가한다. 이미 있으면 새로 만들지 않고 그 고객사를 알린다. 이력에는 이름을 남기지 않는다."""
    assert send("/customers", name=unicodedata.normalize("NFD", "  Hanbit   <전자> ")) == (201, "/#customers/3")
    for same in ("hanbit <전자>", "HANBIT\u3000 <전자>", unicodedata.normalize("NFD", "Hanbit <전자>")):
        assert send("/customers", name=same) == (409, {"message": "이미 있는 고객사입니다: Hanbit <전자>", "customer": 3})
    # 띄어쓰기가 있고 없는 것은 다른 이름이다.
    other = send("/customers", name="Hanbit<전자>")
    assert other[0] == 201
    for wrong, why in (("  ", "고객사 이름을 적어 주세요."), ("가" * 101, "고객사 이름은 100자까지 적을 수 있습니다."),
                       ("가\u200b나", "고객사 이름에 보이지 않는 글자가 있습니다. 지우고 다시 적어 주세요."),
                       ("가\n나", "고객사 이름에 보이지 않는 글자가 있습니다. 지우고 다시 적어 주세요.")):
        assert send("/customers", name=wrong) == (400, {"message": why})
    assert send("/customers", name=1)[0] == send("/customers")[0] == 400
    assert names(db)[2:] == ["Hanbit <전자>", "Hanbit<전자>"]
    assert history(db) == [("customers", "customer", cid, "add") for cid in ("3", other[1].split("/")[-1])]
    assert "anbit" not in str(db.execute("SELECT to_jsonb(h) FROM business_history h").fetchall())


def test_together(db, web):
    """두 사람이 같은 이름을 함께 추가해도 하나만 만들어지고, 함께 고치면 한 사람 것만 남는다. 거절한 것은 이력에도 없다."""
    for n in range(5):
        assert simultaneous(web + "/customers", {"name": f"Same {n}"}, {"name": f"SAME  {n}"}) == [201, 409]
    ids = [cid for cid, in db.execute("SELECT id FROM customer ORDER BY id")]
    assert len(ids) == 5
    # 같은 고객사를 함께 고치기, 두 고객사를 같은 이름으로 함께 고치기
    rename = lambda cid, version, name: dict(customer=cid, version=version, name=name)  # noqa: E731
    assert simultaneous(web + "/customer-names", rename(ids[0], 1, "먼저"), rename(ids[0], 1, "나중")) == [204, 409]
    assert simultaneous(web + "/customer-names", rename(ids[1], 1, "One Name"), rename(ids[2], 1, "ONE name")) == [204, 409]
    assert db.execute("SELECT sum(version) FROM customer").fetchone() == (7,)
    assert [row[3] for row in history(db)] == ["add"] * 5 + ["rename"] * 2


def test_rename(db, send):
    """이름을 고쳐도 이미 만든 견적서와 사양서에 적힌 이름은 그대로다. 화면이 읽은 뒤에 바뀌었거나 다른 고객사의 이름이면 고치지 않는다."""
    app.estimates.draft_from_items(db, 1, record=app.record)
    app.create_order(db, new_order(model("제어", 1)))
    with db.transaction():
        app.save_spec(db, body(db, 1, head={"cells": {"company": "테스트 전자"}, "manual": []}))
        app.save_spec(db, dict(sheet=1, version=1, action="issue"))
    assert send("/customer-names", customer=1, version=1, name="테스트  Electronics")[0] == 204
    assert send("/customer-names", customer=1, version=1, name="늦은 이름") == (409, {"message": "다른 화면에서 고치거나 삭제한 고객사입니다. 새로고침해 확인해 주세요."})
    assert send("/customer-names", customer=1, version=2, name=" 다른  고객") == (409, {"message": "이미 있는 고객사입니다: 다른 고객", "customer": 2})
    # 자기 이름의 대소문자만 고칠 수 있고, 그대로면 이력도 없다.
    assert [send("/customer-names", customer=1, version=version, name="테스트 ELECTRONICS")[0] for version in (2, 3)] == [204, 204]
    assert [send("/customer-names", **wrong)[0] for wrong in (dict(customer="1", version=3, name="가"), dict(customer=1, version=True, name="가"),
                                                                dict(customer=99, version=1, name="가"), dict(customer=1, version=3, name=""))] == [400, 400, 409, 400]
    assert db.execute("SELECT name,version FROM customer ORDER BY id").fetchall() == [("테스트 ELECTRONICS", 3), ("다른 고객", 1)]
    assert db.execute("SELECT sheet->'head'->>'company' FROM estimate").fetchone() == ("테스트 전자",)
    assert db.execute("SELECT head->'cells'->>'company' FROM spec_sheet").fetchone() == ("테스트 전자",)
    assert history(db) == [("customers", "customer", "1", "rename")] * 2


def test_register_after_renaming(db, quote, web):
    """화면을 연 뒤에 이름이 바뀌어도 고른 고객사로 접수한다. 삭제한 고객사면 알린다."""
    db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','문의'), ('담당자','문의')")
    db.execute("UPDATE customer SET name='새 이름' WHERE id=1")
    db.execute("INSERT INTO customer(name) VALUES ('테스트 전자')")
    assert [post(web + "/quotes", {"id": 2, "customer": 1}), post(web + "/quotes", {"id": 3, "customer": 99})] == [204, 409]
    assert db.execute("SELECT mid,customer_id FROM quote ORDER BY id").fetchall() == [(1, 1), (2, 1)]


def test_stop_using(db, send):
    """사용하지 않는 고객사로는 새 업무를 시작하지 못하고 까닭을 알린다. 진행 중인 업무는 이어서 하고, 다시 사용하면 담당자도 그대로다."""
    everything = app.create_app(user_provider=lambda: identity.Actor("editor", "작성자", identity.ALL_PERMISSIONS)).test_client()

    def ask(path, data):
        answer = everything.post(path, json=data, headers={"X-Quote-Identity": "unified-v1"})
        return answer.status_code, (answer.json or {}).get("message")

    contact, = db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,'김담당','kim@example.test') RETURNING id").fetchone()
    mid, = db.execute("INSERT INTO mail(sender,sender_address,title) VALUES ('김담당','kim@example.test','문의') RETURNING id").fetchone()
    assert ask("/orders", new_order(model("제어", 1)))[0] == 201 and ask("/estimates", {"customer": 1})[0] == 201
    eid, = db.execute("SELECT max(id) FROM quote").fetchone()
    state = lambda version, active: send("/customer-states", customer=1, version=version, active=active)[0]  # noqa: E731
    assert [state(1, "아니오"), state(1, False), state(1, True), state(2, False)] == [400, 204, 409, 204]
    works = {"/quotes": dict(id=mid, customer=1), "/estimates": dict(customer=1), "/orders": new_order(model("새 모델")),
             "/products": dict(name="새 제품", customer_id=1)}
    why = "사용하지 않는 고객사입니다: 테스트 전자. 새 업무를 시작하려면 고객사 상세에서 [다시 사용]을 눌러 주세요."
    count = lambda: db.execute("SELECT (SELECT count(*) FROM quote),(SELECT count(*) FROM sales_order),(SELECT count(*) FROM product)").fetchone()  # noqa: E731
    before = count()
    assert [ask(path, data) for path, data in [*works.items(), ("/estimates", dict(copy=eid))]] == [(409, why)] * 5 and count() == before
    assert customers.contact_at(db, 1, "kim@example.test") is None
    assert send("/customers", name="테스트  전자") == (409, {"message": "이미 있는 고객사이며 ‘사용 안 함’ 상태입니다: 테스트 전자. 고객사 상세에서 [다시 사용]을 눌러 주세요."})
    # 이미 접수한 메일을 다시 보낸 것과, 접수한 요청의 품목과 발주 뒤의 견적은 막지 않는다.
    first, = db.execute("SELECT mid FROM quote WHERE id=1").fetchone()
    assert ask("/quotes", dict(id=first, customer=1))[0] == 204
    assert ask("/quote-items", dict(quote=1, action="add", product=1))[0] == 204
    ordered, = db.execute("SELECT id FROM order_model").fetchone()
    assert ask("/estimates", dict(order_models=[ordered]))[0] == 201
    assert state(2, True) == 204 and customers.contact_at(db, 1, "kim@example.test") == contact
    assert ask("/quotes", works["/quotes"])[0] == 204
    assert [row[3] for row in history(db)] == ["deactivate", "activate"]
