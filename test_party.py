"""견적과 수주에 적힌 거래처(party). 접수할 때 남기고 주소록을 고쳐도 그대로이며, 발행본은 업무에 적힌 것을 쓴다."""
import pytest

import app
import identity
from backend.common.publication import issued
from conftest import handoff_data
from test_contact_links import person
from test_contacts import letter
from test_estimate import finish_reanalysis
from test_mail_search import find
from test_order import model, new_order
from test_spec_sheet import body

pytestmark = pytest.mark.module


@pytest.fixture
def send(db, quote):
    """고객사 1은 테스트 전자다. 견적 1은 담당자를 고르지 않고 접수했다."""
    client = app.create_app(user_provider=lambda: identity.Actor("editor", "작성자", identity.ALL_PERMISSIONS)).test_client()

    def send(path, **data):
        answer = client.post(path, json=data, headers={"X-Quote-Identity": "unified-v1"})
        return answer.status_code if answer.status_code < 400 else (answer.status_code, (answer.json or {}).get("message"))
    return send


def party(db, kind, key):
    found, = db.execute(f"SELECT party FROM {kind} WHERE id=%s", (key,)).fetchone()
    return tuple(found[name] for name in ("customer", "person", "email", "phone"))


def version(db, kind, key):
    return db.execute(f"SELECT version FROM {kind} WHERE id=%s", (key,)).fetchone()[0]


def rewrite_book(db):
    """접수한 뒤에 고객사 이름과 담당자 정보를 모두 고친다."""
    db.execute("UPDATE customer SET name='새 이름' WHERE id=1")
    db.execute("UPDATE customer_contact SET name='새 '||name,address='new@example.test',phone='02-9' WHERE id=1")


def published(db, kind, key, revision=1):
    document = issued(db, kind, key, revision)["document"]
    if kind == "estimate":
        return tuple(document[name] for name in ("company", "contact", "email", "phone"))
    return [tuple(document["models"][mid][name] for name in ("customer", "contact", "email", "phone")) for mid in sorted(document["models"])]


def complete(db, eid):
    """수량과 단가를 채워 발행한다. 빈 견적서에는 비용 한 줄을 적는다."""
    sheet, now = db.execute("SELECT sheet,version FROM quote WHERE id=%s", (eid,)).fetchone()
    for row in sheet["rows"]:
        if not row.get("fee"):
            row["cells"].update(pcs="10", price="1000")
    sheet["rows"] = sheet["rows"] or [{"fee": True, "cells": {"model": "운송비", "amount": "1000"}, "manual": ["amount"]}]
    with db.transaction():
        app.save_sheet(db, {"estimate": eid, "version": now, "head": sheet["head"], "rows": sheet["rows"]})
    if db.execute("SELECT reanalysis FROM quote WHERE id=%s", (eid,)).fetchone()[0]:
        finish_reanalysis(db, eid)
    with db.transaction():
        app.change_status(db, {"estimate": eid, "version": version(db, "quote", eid), "action": "complete"})


OLD, NEW = ("테스트 전자", "김담당", "kim@example.test", "02-1"), ("새 이름", "새 김담당", "new@example.test", "02-9")


def test_kept_after_the_book_changes(db, send):
    """지난 업무는 그대로이고 새로 접수한 업무에는 새 정보가 남는다. 두 이름 모두로 찾는다."""
    mine = person(db, 1, "김담당", "kim@example.test", "02-1")
    first, second = letter(db, "a@example.test"), letter(db, "b@example.test")
    order = lambda: send("/orders", **new_order(model("제어"), customer=1), contact_id=mine)  # noqa: E731
    assert [send("/quotes", id=first, customer=1, contact_id=mine), order(), send("/estimates", customer=1, contact_id=mine)] == [204, 201, 201]
    rewrite_book(db)
    assert [send("/quotes", id=second, customer=1, contact_id=mine), order(), send("/estimates", customer=1, contact_id=mine)] == [204, 201, 201]
    assert [party(db, "quote", key) for key in (1, 2, 3, 4, 5)] == [("테스트 전자", "", "", ""), OLD, OLD, NEW, NEW]
    assert [party(db, "sales_order", key) for key in (1, 2)] == [OLD, NEW]
    works = {row["id"]: row["works"][0]["customer"] for row in app.PostgresMailbox(db, "staff").messages() if row["id"] in (first, second)}
    assert works == {first: {"id": 1, "name": "테스트 전자", "now": "새 이름"}, second: {"id": 1, "name": "새 이름"}}
    assert len(find(db, words="새 이름")) > len(find(db, words="테스트 전자")) > 0


def test_change_and_correct(db, send):
    """담당자를 바꾸면 그 담당자의 지금 값으로 다시 적고 고객사명은 둔다. 바로잡은 것은 그 업무에만 남는다."""
    mine = person(db, 1, "김담당", "kim@example.test", "02-1")
    for _ in range(2):
        assert send("/orders", **new_order(model("제어"), customer=1), contact_id=mine) == 201
    rewrite_book(db)
    other = person(db, 1, "이담당", "lee@example.test")
    change = lambda contact: send("/order-contacts", order=1, version=version(db, "sales_order", 1), contact_id=contact)  # noqa: E731
    assert change(other) == 204 and party(db, "sales_order", 1) == ("테스트 전자", "이담당", "lee@example.test", "")
    assert change(None) == 204 and party(db, "sales_order", 1) == ("테스트 전자", "", "", "")
    book = db.execute("SELECT * FROM customer_contact ORDER BY id").fetchall()
    for kind, path, name in (("sales_order", "/order-party", "order"), ("quote", "/quote-party", "quote")):
        now, fix = version(db, kind, 1), dict(person=" 박 과장 ", email="park@example.test", phone="")
        assert send(path, **{name: 1}, version=now, **fix) == 204
        assert party(db, kind, 1) == ("테스트 전자", "박 과장", "park@example.test", "")
        assert version(db, kind, 1) == now + 1
        assert send(path, **{name: 1}, version=now, **fix)[0] == 409
        # 같은 내용이면 바뀐 것으로 치지 않는다.
        assert send(path, **{name: 1}, version=now + 1, **fix) == 204 and version(db, kind, 1) == now + 1
        assert send(path, **{name: 1}, version=now + 1, **{**fix, "email": "주소 아님"}) == (400, "메일 주소를 확인해 주세요.")
        assert send(path, **{name: 1}, version=now + 1, **{**fix, "phone": "0" * 51})[0] == 400
        assert send(path, **{name: 1}, version=now + 1, person="박")[0] == 400
        assert db.execute("SELECT count(*) FROM business_history WHERE target_kind=%s AND action='party'", (kind,)).fetchone() == (1,)
    assert party(db, "sales_order", 2) == OLD and db.execute("SELECT * FROM customer_contact ORDER BY id").fetchall() == book
    db.execute("UPDATE quote SET canceled=true WHERE id=1")
    assert send("/quote-party", quote=1, version=version(db, "quote", 1), person="", email="", phone="")[0] == 409


def test_published_estimate(db, send):
    """발행본에는 견적에 적힌 거래처가 남고, 그 뒤에 바로잡아도 바뀌지 않는다. 다음 발행본에는 바로잡은 것이 남는다."""
    mine = person(db, 1, "김담당", "kim@example.test", "02-1")
    assert send("/estimates", customer=1, contact_id=mine) == 201
    rewrite_book(db)
    complete(db, 2)
    assert published(db, "estimate", 2) == OLD
    assert send("/quote-party", quote=2, version=version(db, "quote", 2), person="박 과장", email="", phone="02-3") == 204
    assert published(db, "estimate", 2) == OLD
    with db.transaction():
        app.change_status(db, {"estimate": 2, "version": version(db, "quote", 2), "action": "revise"})
    complete(db, 2)
    assert [published(db, "estimate", 2, n) for n in (1, 2)] == [OLD, ("테스트 전자", "박 과장", "", "02-3")]


def heads(db, eid):
    """머리글, 업무, 발행본의 담당자명과 전화."""
    head, = db.execute("SELECT sheet->'head' FROM quote WHERE id=%s", (eid,)).fetchone()
    complete(db, eid)
    written, frozen = party(db, "quote", eid), published(db, "estimate", eid)
    assert written == frozen
    return (head["person"], head["contact"]), (written[1], written[3])


def made(db, send, **data):
    assert send("/estimates", **data) == 201
    return db.execute("SELECT max(id) FROM quote").fetchone()[0]


def test_made_from_orders_and_copied(db, send):
    """발주로 만들거나 복사한 견적은 앞 업무에 적힌 담당자를 묶음 그대로 가져오고 고객사명은 지금 이름이다. 머리글, 업무, 발행본이 모두 같다."""
    mine, other = person(db, 1, "김담당", "kim@example.test", "02-1"), person(db, 1, "이담당", "lee@example.test", "02-2")
    # 발주 1은 비었고, 2는 이름 없이 메일 주소와 전화만, 3은 전화만, 4는 모두 적혀 있다. 모두 보낸 사람을 아는 메일을 이었다.
    chosen = ({}, dict(contact_id=mine), dict(contact_id=mine), dict(contact_id=other))
    for n, data in enumerate(chosen, 1):
        assert send("/orders", **new_order(model("제어", 1), customer=1), **data) == 201
        db.execute("INSERT INTO order_mail(order_id,mid) VALUES (%s,%s)", (n, letter(db, "Lee@example.test", "보낸 이름")))
    for order, fixed in ((2, dict(email="part@example.test", phone="02-5")), (3, dict(email="", phone="02-6"))):
        assert send("/order-party", order=order, version=version(db, "sales_order", order), person="", **fixed) == 204
    rewrite_book(db)
    db.execute("UPDATE order_model SET analysis='완료'")
    empty, part, phone, full = ("", "", ""), ("", "part@example.test", "02-5"), ("", "", "02-6"), ("이담당", "lee@example.test", "02-2")
    # 하나라도 적힌 발주 가운데 먼저 올린 것을 통째로 쓴다. 이름이 없다고 뒤의 발주나 보낸 사람의 이름을 붙이지 않는다.
    for models, (name, email, tel) in (([1], empty), ([2], part), ([3], phone), ([4], full), ([4, 1], full), ([4, 3, 2, 1], part), ([1, 4, 3], phone)):
        eid = made(db, send, order_models=models)
        for key in (eid, made(db, send, copy=eid)):
            assert party(db, "quote", key) == ("새 이름", name, email, tel), models
            assert heads(db, key) == ((name, tel),) * 2, models


def test_forwarded_mail(db, send):
    """다른 회사 사람이 전달한 메일로 접수하고 담당자를 고르지 않으면 견적서와 사양서의 담당자는 빈칸이다. 그 주소의 담당자가 나중에 생겨도 같다."""
    mid = letter(db, "Kim@example.test", "전달한 사람")
    db.execute("UPDATE mail SET sender_company_id=1 WHERE id=%s", (mid,))
    assert send("/orders", **new_order(model("타사 보드", 2), model("타사 보드", 2), model("타사 보드", 2), customer=2, mails=[mid])) == 201
    received = letter(db, "Kim@example.test", "전달한 사람")
    assert send("/quotes", id=received, customer=2) == 204
    company, = db.execute("SELECT name FROM customer WHERE id=2").fetchone()
    db.execute("UPDATE order_model SET analysis='완료'")
    sheets = [issue_sheet(db, 1)]
    for cid in (1, 2):
        person(db, cid, "나중에 온 담당", "kim@example.test", "02-7")
    sheets.append(issue_sheet(db, 2))
    assert [published(db, "spec", sid) for sid in sheets] == [[(company, "", "", "")]] * 2
    eid = made(db, send, order_models=[3])
    assert heads(db, eid) == (("", ""),) * 2 and published(db, "estimate", eid) == (company, "", "", "")
    # 이름 없이 메일 주소와 전화만 바로잡으면 그 둘만 남는다.
    assert send("/order-party", order=1, version=version(db, "sales_order", 1), person="", email="b@example.test", phone="02-8") == 204
    fixed = (company, "", "b@example.test", "02-8")
    eid = made(db, send, order_models=[3])
    assert heads(db, eid) == (("", "02-8"),) * 2 and published(db, "estimate", eid) == fixed
    assert published(db, "spec", issue_sheet(db, 3)) == [fixed]
    assert [published(db, "spec", sid) for sid in sheets] == [[(company, "", "", "")]] * 2


@pytest.mark.parametrize("fixed", [None, dict(person="", email="b@example.test", phone="02-8"), dict(person="박 과장", email="", phone="")])
def test_made_from_a_request(db, quote, send, fixed):
    """견적요청으로 만드는 견적서도 견적에 적힌 담당자 그대로다. 메일을 보낸 주소의 담당자가 있어도 채우지 않는다."""
    person(db, 1, "보낸 담당", "kim@example.test", "02-1")
    db.execute("UPDATE mail SET sender_address='Kim@example.test' WHERE id=1")
    if fixed:
        assert send("/quote-party", quote=quote, version=version(db, "quote", quote), **fixed) == 204
    name, email, phone = (fixed or dict(person="", email="", phone="")).values()
    app.create_estimate(db, handoff_data(db, quote))
    assert heads(db, quote) == ((name, phone),) * 2
    assert published(db, "estimate", quote) == ("테스트 전자", name, email, phone)


def issue_sheet(db, *models):
    with db.transaction():
        sid = app.save_spec(db, body(db, *models))
        app.save_spec(db, dict(sheet=sid, version=1, action="issue"))
    return sid


def test_published_spec_sheet(db, send):
    """사양서에는 모델마다 그 수주에 적힌 거래처가 남고, 그 뒤에 바로잡아도 바뀌지 않는다."""
    mine = person(db, 1, "김담당", "kim@example.test", "02-1")
    for data in (dict(contact_id=mine), {}):
        assert send("/orders", **new_order(model("제어", 1), customer=1), **data) == 201
    db.execute("UPDATE order_model SET analysis='완료'")
    rewrite_book(db)
    sid = issue_sheet(db, 1, 2)
    assert published(db, "spec", sid) == [OLD, ("테스트 전자", "", "", "")]
    assert send("/order-party", order=1, version=version(db, "sales_order", 1), person="박 과장", email="", phone="") == 204
    assert published(db, "spec", sid) == [OLD, ("테스트 전자", "", "", "")]
