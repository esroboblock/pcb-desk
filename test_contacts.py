"""확인한 메일 주소를 고객사의 담당자로 저장하고, 견적서의 담당자에 쓰고, 고치고 지우는 규칙."""
import pytest

import app
import identity
from backend.customers import service as customers
from backend.quote_requests import service as quotes
from test_order import model, new_order
from test_transactions import post, simultaneous

pytestmark = pytest.mark.module


def letter(db, address, sender="김담당"):
    return db.execute("INSERT INTO mail(sender,sender_address,title,body) VALUES (%s,%s,'문의','센서') RETURNING id", (sender, address)).fetchone()[0]


def saved(db):
    return db.execute("SELECT customer_id,name,address FROM customer_contact ORDER BY id").fetchall()


def history(db):
    return db.execute("SELECT area,target_kind,target_id,action,related_id FROM business_history WHERE action LIKE 'contact%' ORDER BY id").fetchall()


def test_save_while_registering(db, quote, web):
    """견적요청이나 발주로 올리며 고른 고객사에 저장한다. 같은 주소는 한 번만 저장하고 이름을 덮어쓰지 않는다. 고르지 않았거나 주소가 없으면 저장하지 않는다. 이름을 모르면 주소를 이름으로 적는다."""
    register = lambda mid, customer="테스트 전자", **data: post(web + "/quotes", {"id": mid, "customer": customer, **data})  # noqa: E731
    first, again = letter(db, " Kim@Example.test "), letter(db, "kim@example.TEST", "다른 이름")
    assert simultaneous(web + "/quotes", {"id": first, "customer": "테스트 전자", "contact": True},
                        {"id": again, "customer": "테스트 전자", "contact": True}) == [204, 204]
    (owner, name, address), = saved(db)
    assert (owner, address) == (1, "kim@example.test") and name in ("김담당", "다른 이름")
    before = saved(db)
    assert register(letter(db, "kim@example.test", "또 다른 이름"), contact=True) == 204 and saved(db) == before
    for mid, data in ((letter(db, "no@example.test"), {"contact": False}), (letter(db, "old@example.test"), {}), (letter(db, None), {"contact": True})):
        assert register(mid, **data) == 204 and saved(db) == before
    assert register(letter(db, "no@example.test"), contact="예") == 400
    # 다른 고객사에도 저장할 수 있고 먼저 저장한 담당자는 그대로다. 발주는 이은 메일의 주소만 저장한다.
    mid, other = letter(db, "KIM@example.test", None), letter(db, "lee@example.test")
    order = lambda contact: post(web + "/orders", {**new_order(model("제어"), customer=2, mails=[mid]), "contact": contact})  # noqa: E731
    assert [order(wrong) for wrong in (other, str(mid), True)] == [400] * 3 and saved(db) == before
    assert order(mid) == 201 and saved(db) == [*before, (2, "kim@example.test", "kim@example.test")]
    ids = [row[0] for row in db.execute("SELECT id FROM customer_contact ORDER BY id")]
    assert history(db) == [("customers", "customer", "1", "contact_add", ids[0]), ("customers", "customer", "2", "contact_add", ids[1])]


def test_change_and_remove(db, quote, caplog):
    """화면이 읽은 뒤에 바뀌었으면 고치거나 지우지 않는다. 이력과 안내와 서버 기록에 주소를 남기지 않는다."""
    for cid, address in ((1, "kim@example.test"), (1, "lee@example.test"), (2, "park@example.test")):
        customers.save_contact(db, cid, "담당", address)
    client = app.create_app(user_provider=lambda: identity.Actor("editor", "작성자", {"customers"})).test_client()
    ids = [contact["id"] for contact in client.get("/products").json["contacts"]]

    def change(contact, version, action="edit", **data):
        answer = client.post("/customer-contacts", json={"contact": contact, "version": version, "action": action, "name": "김 <b>", "address": "kim@example.test", **data})
        return answer.status_code, (answer.json or {}).get("message")

    assert change(ids[0], 1, address=" Kim.New@Example.test ") == (204, None)
    assert saved(db)[0] == (1, "김 <b>", "kim.new@example.test")
    assert change(ids[0], 2, address="KIM.new@example.test") == (204, None)  # 바뀐 것이 없으면 이력도 없다.
    gone = "다른 화면에서 고치거나 지운 담당자입니다. 새로고침해 확인해 주세요."
    refused = [change(ids[0], 1), change(ids[0], 1, "remove"), change(99, 1), change(ids[1], 1, address="KIM.NEW@example.test"),
               change(ids[1], 1, name=" "), change(ids[1], 1, address="주소 아님")]
    assert refused == [(409, gone)] * 3 + [(409, "이미 이 고객사의 담당자로 저장된 주소입니다."), (400, "담당자 이름을 적어 주세요."), (400, "메일 주소를 확인해 주세요.")]
    assert [change(*wrong)[0] for wrong in (("1", 1), (ids[1], "1"), (ids[1], 1, "add"), (ids[1], True))] == [400] * 4
    # 다른 고객사에는 같은 주소가 있어도 된다.
    assert change(ids[2], 1, address="kim.new@example.test") == (204, None)
    assert change(ids[1], 1, "remove") == (204, None) and [row[0] for row in saved(db)] == [1, 2]
    assert history(db) == [("customers", "customer", "1", "contact_edit", ids[0]), ("customers", "customer", "2", "contact_edit", ids[2]),
                           ("customers", "customer", "1", "contact_remove", ids[1])]
    assert "@" not in caplog.text + str(db.execute("SELECT to_jsonb(h) FROM business_history h").fetchall())


def test_person_of_the_estimate(db, quote):
    """견적서의 담당자는 그 고객사에 저장한 이름이고, 없으면 보낸 사람이다. 이미 만든 견적서는 바꾸지 않는다."""
    def person(data):
        with db.transaction():
            if "quote" in data:
                # 같은 문의에서 연락처만 달라지는 세 경우를 서로 독립적으로 확인한다.
                with db.transaction(force_rollback=True):
                    eid = app.estimates.draft_from_items(db, data["quote"])
                    head, = db.execute("SELECT sheet->'head' FROM estimate WHERE id=%s", (eid,)).fetchone()
                return head["person"]
            eid = app.create_estimate(db, data)
        return db.execute("SELECT sheet->'head'->>'person' FROM estimate WHERE id=%s", (eid,)).fetchone()[0]

    db.execute("UPDATE mail SET sender_address='Kim@example.test'")
    app.create_order(db, new_order(model("제어", 1), mails=[letter(db, "lee@example.test", "보낸 이름")]))
    customers.save_contact(db, 2, "다른 고객사의 담당", "kim@example.test")
    assert [person({"quote": 1}), person({"order_models": [1]})] == ["담당자", "보낸 이름"]
    customers.save_contact(db, 1, "김 과장", "kim@example.test")
    customers.save_contact(db, 1, "이 대리", "lee@example.test")
    assert [person({"quote": 1}), person({"order_models": [1]})] == ["김 과장", "이 대리"]
    db.execute("UPDATE customer_contact SET name=''")
    assert [person({"quote": 1}), person({"order_models": [1]})] == ["담당자", "보낸 이름"]
    assert [row[0] for row in db.execute("SELECT sheet->'head'->>'person' FROM estimate ORDER BY id")][:2] == ["보낸 이름", "이 대리"]


def test_delete_with_the_customer(db, quote):
    """고객사를 지우면 담당자도 함께 지운다. 화면에서 본 수와 다르면 지우지 않는다."""
    cid = customers.create_customer(db, "연결 없음")
    for address in ("a@example.test", "b@example.test"):
        customers.save_contact(db, cid, "담당", address)
    customers.save_contact(db, 1, "담당", "a@example.test")
    assert app.deletion_info(db, "customers", cid) == {"links": [], "count": 2}
    assert app.delete_record(db, "customers", cid, 0) == (409, {"links": [], "count": 2}) and len(saved(db)) == 3
    assert app.delete_record(db, "customers", cid, 2) == (200, {}) and saved(db) == [(1, "담당", "a@example.test")]


def test_party_at_intake(db):
    """견적요청, 새 견적, 새 발주를 접수할 때 고른 담당자나 함께 저장한 보낸 사람의 값이 업무에 남는다."""
    cid = customers.create_customer(db, "가 전자")
    kim, = db.execute("""INSERT INTO customer_contact(customer_id,name,address,phone)
                         VALUES (%s,'김담당','kim@a.example','010-1') RETURNING id""", (cid,)).fetchone()
    chosen = {"customer": "가 전자", "person": "김담당", "email": "kim@a.example", "phone": "010-1"}
    saved = {"customer": "가 전자", "person": "이담당", "email": "lee@a.example", "phone": ""}
    party = lambda table, rid: db.execute(f"SELECT party FROM {table} WHERE id=%s", (rid,)).fetchone()[0]  # noqa: E731
    first, second, third = (letter(db, "lee@a.example", "이담당") for _ in range(3))
    assert party("quote", quotes.receive(db, first, cid, person=kim)) == chosen
    assert party("quote", quotes.receive(db, second, cid, contact=True)) == saved
    assert party("quote", app.create_estimate(db, {"customer": cid, "contact_id": kim})) == chosen
    assert party("quote", app.create_estimate(db, {"customer": cid})) == {"customer": "가 전자", "person": "", "email": "", "phone": ""}
    order = {"customer": cid, "memo": "", "models": [model("제어")]}
    assert party("sales_order", app.create_order(db, {**order, "mails": [], "contact_id": kim})) == chosen
    assert party("sales_order", app.create_order(db, {**order, "mails": [{"mail": third, "note": ""}], "contact": third})) == saved
