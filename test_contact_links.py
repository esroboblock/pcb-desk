"""담당자를 화면에서 추가하고, 견적요청과 발주에 잇고, 견적서의 담당자와 연락처에 쓰는 규칙."""
import threading

import psycopg
import pytest
from psycopg.types.json import Jsonb

import app
import identity
from backend.customers import service as customers
from test_contacts import letter
from test_order import model, new_order

pytestmark = pytest.mark.module


@pytest.fixture
def send(db, quote):
    """고객사, 견적요청, 견적서, 발주 권한으로 보내고 (상태, 안내나 새 담당자의 번호)를 돌려준다. 고객사 1은 테스트 전자, 2는 다른 고객이다."""
    client = app.create_app(user_provider=lambda: identity.Actor("editor", "작성자", {"customers", "quotes", "estimates", "orders", "products"})).test_client()

    def send(path, **data):
        answer = client.post(path, json=data)
        return answer.status_code, answer.json or int(answer.headers.get("Contact-Id", 0))
    return send


def person(db, cid, name, address="", phone=""):
    return db.execute("INSERT INTO customer_contact(customer_id,name,address,phone) VALUES (%s,%s,%s,%s) RETURNING id", (cid, name, address, phone)).fetchone()[0]


def history(db, *kinds):
    return db.execute("SELECT target_kind,target_id,action,related_id FROM business_history WHERE target_kind=ANY(%s) ORDER BY id", (list(kinds),)).fetchall()


def test_add(db, send, caplog):
    """주소나 전화가 없어도 추가한다. 이미 저장한 주소면 그 담당자를 알린다. 이력과 안내와 서버 기록에 주소와 전화를 남기지 않는다."""
    add = lambda **data: send("/customer-contacts", **{"action": "add", "customer": 1, "name": " 김 <b> ", "address": "", "phone": "", **data})  # noqa: E731
    first = add(address=" Kim@Example.test ", phone=" 02-000-1234 ")[1]
    # 주소가 없는 담당자는 이름이 같아도 여럿 둘 수 있다.
    others = [add(phone="02-000-5678")[1], add()[1]]
    assert add(address="KIM@example.test") == (409, {"message": "이미 이 고객사의 담당자로 저장된 주소입니다.", "contact": first})
    assert add(customer=2, address="kim@example.test")[0] == 204
    assert [add(**wrong) for wrong in (dict(name=" "), dict(address="주소 아님"), dict(phone="0" * 51), dict(customer=99))] == [
        (400, {"message": "담당자 이름을 적어 주세요."}), (400, {"message": "메일 주소를 확인해 주세요."}),
        (400, {"message": "전화번호는 50자까지 적을 수 있습니다."}), (409, {"message": "다른 화면에서 삭제한 고객사입니다. 새로고침해 확인해 주세요."})]
    assert add(customer="1")[0] == 400
    assert db.execute("SELECT name,address,phone FROM customer_contact WHERE customer_id=1 ORDER BY id").fetchall() == [
        ("김 <b>", "kim@example.test", "02-000-1234"), ("김 <b>", "", "02-000-5678"), ("김 <b>", "", "")]
    # 전화를 보내지 않으면 그대로 두고, 주소를 비울 수 있다.
    edit = dict(action="edit", contact=first, name="김담당")
    assert send("/customer-contacts", **edit, version=1, address="kim@example.test")[0] == 204
    assert db.execute("SELECT name,phone FROM customer_contact WHERE id=%s", (first,)).fetchone() == ("김담당", "02-000-1234")
    assert send("/customer-contacts", **edit, version=2, address="", phone="02-000-9999")[0] == 204
    assert db.execute("SELECT name,address,phone,version FROM customer_contact WHERE id=%s", (first,)).fetchone() == ("김담당", "", "02-000-9999", 3)
    assert [row[2:] for row in history(db, "customer")][:3] == [("contact_add", cid) for cid in (first, *others)]
    assert not any(secret in caplog.text + str(db.execute("SELECT to_jsonb(h) FROM business_history h").fetchall()) for secret in ("@", "02-000", "김"))


def test_link(db, send):
    """고른 담당자나 함께 저장한 담당자를 견적요청과 발주에 잇는다. 그 고객사의 담당자가 아니거나 그사이 지웠으면 아무것도 만들지 않는다."""
    mine, other = person(db, 1, "김담당"), person(db, 2, "박담당")
    first, second, third, fourth = (letter(db, address) for address in ("a@example.test", " B@example.test", None, "c@example.test"))
    register = lambda mid, **data: send("/quotes", id=mid, customer=1, **data)  # noqa: E731
    order = lambda *mails, **data: send("/orders", **{**new_order(model("제어"), customer=1, mails=list(mails)), **data})  # noqa: E731
    gone = (409, {"message": "고른 담당자가 이 고객사에 없습니다. 다른 화면에서 지웠을 수 있습니다. 담당자를 다시 골라 주세요."})
    for refused in (lambda **data: register(first, **data), lambda **data: order(first, **data)):
        assert [refused(contact_id=wrong) for wrong in (other, 99)] == [gone] * 2
        assert refused(contact_id=str(mine))[0] == refused(contact_id=True)[0] == 400
    # 고른 담당자가 있으면 보낸 사람을 저장하지 않으므로 함께 보내지 못한다.
    assert register(first, contact=True, contact_id=mine)[0] == order(first, contact=first, contact_id=mine)[0] == 400
    assert db.execute("SELECT (SELECT count(*) FROM quote),(SELECT count(*) FROM sales_order),(SELECT count(*) FROM business_history)").fetchone() == (1, 0, 0)

    assert [register(first, contact_id=mine)[0], register(second, contact=True)[0], register(third, contact=True)[0]] == [204] * 3
    assert [order(fourth, contact=fourth)[0], order(contact_id=mine)[0], order()[0]] == [201] * 3
    saved = dict(db.execute("SELECT address,id FROM customer_contact WHERE address<>''").fetchall())
    assert db.execute("SELECT contact_id FROM quote ORDER BY id").fetchall() == [(None,), (mine,), (saved["b@example.test"],), (None,)]
    assert db.execute("SELECT contact_id FROM sales_order ORDER BY id").fetchall() == [(saved["c@example.test"],), (mine,), (None,)]


def test_change_in_an_order(db, send):
    """발주의 담당자를 바꾸고 뺀다. 화면이 읽은 뒤에 바뀐 발주면 바꾸지 않는다."""
    mine, other = person(db, 1, "김담당"), person(db, 2, "박담당")
    oid = app.create_order(db, new_order(model("제어")))
    version = db.execute("SELECT version FROM sales_order").fetchone()[0]
    change = lambda contact, version: send("/order-contacts", order=oid, version=version, contact_id=contact)[0]  # noqa: E731
    assert [change(mine, version), change(None, version), change(other, version + 1), change("1", version + 1)] == [204, 409, 409, 400]
    assert db.execute("SELECT contact_id,version FROM sales_order").fetchone() == (mine, version + 1)
    assert [change(mine, version + 1), change(None, version + 1)] == [204, 204]  # 같은 담당자면 이력이 없다.
    assert db.execute("SELECT contact_id,version FROM sales_order").fetchone() == (None, version + 2)
    assert [row[2:] for row in history(db, "sales_order")] == [("contact", mine), ("contact_release", mine), ("contact", None)]


def test_remove_after_releasing(db, send):
    """발주에서 뺀 담당자도 이력에 번호가 남으므로 지우지 않는다. 업무에 쓴 적이 없으면 주소록의 이력이 있어도 지운다."""
    ids = {name: send("/customer-contacts", action="add", customer=1, name=name, address="")[1] for name in ("지정", "올릴 때", "바꿈", "발주 삭제", "오등록")}
    change = lambda oid, contact: send("/order-contacts", order=oid, contact_id=contact,  # noqa: E731
                                       version=db.execute("SELECT version FROM sales_order WHERE id=%s", (oid,)).fetchone()[0])[0]
    for contact in (None, ids["올릴 때"], ids["바꿈"], ids["발주 삭제"]):
        assert send("/orders", **new_order(model("제어")), contact_id=contact)[0] == 201
    first, second, third, fourth = (oid for oid, in db.execute("SELECT id FROM sales_order ORDER BY id"))
    assert [change(first, ids["지정"]), change(first, None), change(second, None), change(third, ids["지정"]), change(third, None)] == [204] * 5
    owner = app.create_app(user_provider=lambda: identity.Actor("editor", "작성자", {"orders"})).test_client()
    assert owner.delete(f"/records/orders/{fourth}", headers={"X-Item-Count": "1"}).status_code == 200
    assert db.execute("SELECT count(*) FROM sales_order WHERE contact_id IS NOT NULL").fetchone() == (0,)
    remove = lambda name: send("/customer-contacts", contact=ids[name], version=1, action="remove")  # noqa: E731
    assert [remove(name)[0] for name in ("지정", "올릴 때", "바꿈", "발주 삭제")] == [409] * 4
    assert "[사용 안 함]" in remove("올릴 때")[1]["message"] and remove("오등록")[0] == 204


def test_remove_the_customer_of_a_deleted_order(db, send):
    """담당자를 골라 올린 발주를 지워 이어진 자료가 없어도 고객사와 담당자는 남는다. 업무에 쓴 적이 없으면 담당자와 함께 지운다."""
    client = app.create_app(user_provider=lambda: identity.Actor("editor", "작성자", {"customers", "orders"})).test_client()
    delete = lambda path, count: client.delete(path, headers={"X-Item-Count": str(count)})  # noqa: E731
    worked, unused = (customers.create_customer(db, name) for name in ("업무 고객사", "잘못 등록"))
    mine, _ = person(db, worked, "김담당"), person(db, unused, "이담당")
    assert send("/orders", **{**new_order(model("제어"), customer=worked), "contact_id": mine})[0] == 201
    oid, = db.execute("SELECT id FROM sales_order").fetchone()
    assert delete(f"/records/orders/{oid}", 1).status_code == 200
    # 발주가 만든 제품과 키트까지 지워 이어진 자료를 없앤다.
    for table in ("kit_product", "kit", "product"):
        db.execute(f"DELETE FROM {table} WHERE customer_id=%s", (worked,))
    answer = delete(f"/records/customers/{worked}", 1)
    assert answer.status_code == 409 and answer.json["links"] == [] and "[사용 안 함]" in answer.json["blocked"]
    assert delete(f"/records/customers/{unused}", 1).status_code == 200
    assert db.execute("SELECT id FROM customer_contact").fetchall() == [(mine,)]


def test_estimate(db, quote):
    """견적서의 담당자와 연락처는 이은 담당자, 주소가 같은 담당자, 보낸 사람 차례다. 신규 견적은 고른 담당자다. 이은 담당자는 업무에 적힌 것이다."""
    def head(**data):
        with db.transaction():
            if "quote" in data:
                # 같은 문의에서 연락처만 달라지는 세 경우를 서로 독립적으로 확인한다.
                with db.transaction(force_rollback=True):
                    eid = app.estimates.draft_from_items(db, data["quote"])
                    head, = db.execute("SELECT sheet->'head' FROM estimate WHERE id=%s", (eid,)).fetchone()
                return (head["person"], head["contact"])
            eid = app.create_estimate(db, data)
        return db.execute("SELECT sheet->'head'->>'person',sheet->'head'->>'contact' FROM estimate WHERE id=%s", (eid,)).fetchone()

    app.create_order(db, new_order(model("제어", 1), mails=[letter(db, "lee@example.test", "보낸 이름"), letter(db, "", "주소 없는 메일")]))
    person(db, 1, "주소 없는 담당자", phone="02-000-0000")
    db.execute("UPDATE mail SET sender_address='' WHERE id=1")
    # 주소가 없는 메일과 주소가 없는 담당자는 같은 사람이 아니다.
    assert [head(quote=1), head(order_models=[1])] == [("담당자", ""), ("보낸 이름", "")]
    db.execute("UPDATE mail SET sender_address='Kim@example.test' WHERE id=1")
    person(db, 1, "김 과장", "kim@example.test", "02-000-1111")
    person(db, 1, "이 대리", "lee@example.test", "02-000-2222")
    assert [head(quote=1), head(order_models=[1])] == [("김 과장", "02-000-1111"), ("이 대리", "02-000-2222")]
    chosen = person(db, 1, "최 부장", "choi@example.test")
    for kind in ("quote", "sales_order"):
        db.execute(f"UPDATE {kind} SET contact_id=%s,party=%s", (chosen, Jsonb(customers.party(db, 1, chosen))))
    # 이은 담당자에게 전화가 없으면 다른 사람의 전화를 적지 않는다.
    assert [head(quote=1), head(order_models=[1])] == [("최 부장", "")] * 2
    assert [head(customer=1), head(customer=1, contact_id=chosen), head(customer=1, contact_id=chosen - 1)] == [("", ""), ("최 부장", ""), ("이 대리", "02-000-2222")]
    with pytest.raises(app.Conflict):
        head(customer=2, contact_id=chosen)


def test_a_new_person_at_the_same_address(db, send):
    """퇴사한 담당자의 주소를 새 담당자가 이어받아도 지난 업무의 담당자는 그대로다. 메일은 새 담당자에게만 이어지고, 옛 담당자는 주소가 겹치는 동안 다시 사용하지 못한다."""
    old, idle = person(db, 1, "김담당", "kim@example.test", "02-000-1111"), person(db, 1, "이담당")
    state = lambda contact, version, action: send("/customer-contacts", contact=contact, version=version, action=action)  # noqa: E731
    mails = [letter(db, "kim@example.test", name) for name in ("김담당", None, "박담당", "박담당")]
    assert send("/quotes", id=mails[0], customer=1, contact_id=old)[0] == 204
    assert send("/orders", **new_order(model("제어")), contact_id=old)[0] == 201
    assert state(old, 1, "deactivate")[0] == state(old, 2, "deactivate")[0] == 204  # 이미 사용하지 않으면 이력이 없다.
    assert state(old, 1, "activate")[0] == 409
    # 새로 고르는 것은 거절하고, 이미 이은 것을 그대로 저장하는 것은 거절하지 않는다.
    stopped = (409, {"message": "고른 담당자는 ‘사용 안 함’ 상태입니다. 담당자를 다시 골라 주세요."})
    assert send("/quotes", id=mails[1], customer=1, contact_id=old) == send("/orders", **new_order(model("제어")), contact_id=old) == stopped
    assert send("/estimates", customer=1, contact_id=old) == stopped
    version, = db.execute("SELECT version FROM sales_order").fetchone()
    assert send("/order-contacts", order=1, version=version, contact_id=old)[0] == 204
    # 보낸 사람을 저장하는 기능은 그대로이고, 이름을 모르면 주소를 적는다.
    assert send("/quotes", id=mails[1], customer=1, contact=True)[0] == 204
    new, name = db.execute("SELECT id,name FROM customer_contact WHERE address='kim@example.test' AND active").fetchone()
    assert name == "kim@example.test" and customers.contact_at(db, 1, " KIM@example.test") == new
    assert send("/quotes", id=mails[2], customer=1, contact=True)[0] == 204
    assert db.execute("SELECT mid,contact_id FROM quote WHERE mid=ANY(%s) ORDER BY id", (mails,)).fetchall() == [(mails[0], old), (mails[1], new), (mails[2], new)]
    assert db.execute("SELECT contact_id FROM sales_order").fetchall() == [(old,)]
    refused = state(old, 2, "activate")
    assert refused[0] == 409 and refused[1]["message"].startswith("같은 메일 주소를 쓰는 담당자가 있어 다시 사용할 수 없습니다: kim@example.test.")
    # 사용하지 않는 담당자의 이름을 고치는 데에는 겹친 주소가 걸리지 않는다.
    assert send("/customer-contacts", contact=old, version=2, action="edit", name="김 과장", address="kim@example.test")[0] == 204
    assert send("/customer-contacts", contact=new, version=1, action="edit", name="박담당", address="park@example.test")[0] == 204
    assert state(old, 3, "activate")[0] == 204
    # 이어진 담당자는 지우지 않는다.
    kept = (409, {"message": "견적이나 발주에 이은 적이 있는 담당자라 삭제할 수 없습니다. 더 쓰지 않으려면 [사용 안 함]을 눌러 주세요."})
    assert [state(old, 4, "remove"), state(new, 2, "remove")] == [kept] * 2 and state(idle, 1, "remove")[0] == 204
    assert [row[2:] for row in history(db, "customer")] == [("contact_deactivate", old), ("contact_add", new), ("contact_edit", old), ("contact_edit", new),
                                                            ("contact_activate", old), ("contact_remove", idle)]


def test_stop_while_choosing(db, quote, empty_database):
    """담당자나 고객사를 중지하는 저장이 끝나기 전에 고르면 기다렸다가 거절한다."""
    mine = person(db, 1, "김담당")
    for stop in ("UPDATE customer_contact SET active=false WHERE id=1", "UPDATE customer SET active=false WHERE id=1"):
        refused = []

        def choose():
            with psycopg.connect(empty_database) as other:
                try:
                    app.create_order(other, {**new_order(model("제어")), "contact_id": mine})
                except app.Conflict as error:
                    refused.append(str(error))

        choosing = threading.Thread(target=choose)
        with psycopg.connect(empty_database) as stopping:
            stopping.execute("SELECT 1 FROM customer WHERE id=1 FOR UPDATE")
            stopping.execute(stop)
            choosing.start()
            for _ in range(100):
                if db.execute("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'").fetchone()[0]:
                    break
                threading.Event().wait(.02)
            else:
                pytest.fail("고르는 요청이 중지하는 저장을 기다리지 않는다.")
        choosing.join(10)
        assert len(refused) == 1 and ("사용 안 함" in refused[0] or "사용하지 않는 고객사" in refused[0])
        db.execute("UPDATE customer_contact SET active=true")
    assert db.execute("SELECT count(*) FROM sales_order").fetchone() == (0,)
