"""실제 웹 경로의 허용·거부 및 거부 전후 업무 자료와 시퀀스 비교."""
import app
import identity
import mail_sync
from conftest import seen
from test_mail_sync import CHANNEL, CONFIG, external, sent_letter
from test_order import model, new_order
from test_virtual_mail import draft

import pytest


pytestmark = pytest.mark.common


def client(*areas):
    actor = identity.Actor("tester", "검사", set(areas))
    desk = app.create_app(user_provider=lambda: actor).test_client()
    desk.environ_base["HTTP_X_QUOTE_IDENTITY"] = "unified-v1"
    return desk


def snapshot(db):
    tables = db.execute("SELECT tablename FROM pg_tables WHERE schemaname=current_schema()").fetchall()
    rows = {name: db.execute(f'SELECT to_jsonb(t) FROM "{name}" t ORDER BY 1').fetchall() for name, in tables}
    rows["sequences"] = db.execute("""
        SELECT sequencename,last_value FROM pg_sequences WHERE schemaname=current_schema() ORDER BY 1
    """).fetchall()
    return rows


def checked(db, area, path, data, status=204, others=()):
    """area의 권한이 있어야 저장된다. others는 그 대신 있어도 되는 권한이다."""
    before = snapshot(db)
    for user in (client(), client("orders" if area == "mail" else "mail"), client(*(identity.ALL_PERMISSIONS - {area, *others}))):
        response = user.post(path, json={**data, "permissions": [area]})
        assert response.status_code == 403, path
        assert "권한" in response.json["message"]
    assert snapshot(db) == before
    response = client(area).post(path, json=data)
    assert response.status_code == status, (path, response.data)
    return response.json if response.data else None


def new_sheet(db, mid):
    """모델 하나를 넣은 새 사양서."""
    spec, quantity = db.execute("SELECT spec,quantity FROM order_model WHERE id=%s", (mid,)).fetchone()
    return dict(head=dict(cells={}, manual=[]), rows=[dict(model=mid, cells={}, seen=dict(spec=spec, quantity=quantity, due_date=None))])


def test_registered_actions(db, kit_estimate):
    db.execute("INSERT INTO mail(sender,title) VALUES ('합성','요청'), ('합성','참고')")
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (2,'합성','contact@example.test'), (1,'합성','')")
    actions = {
        "customers": {
            "customers": dict(name="새 고객사"),
            "customer-names": dict(customer=3, version=1, name="고친 고객사"),
            "customer-states": dict(customer=3, version=2, active=False),
            "customer-contacts": dict(contact=1, version=1, action="remove"),
        },
        "products": {
            "products": dict(name="신제품", customer_id=1),
            "product-specs": dict(product=4, layers=2),
            "product-size": dict(product=4, width=20, height=10),
            "kits": dict(cols=1, rows=1, width=20, height=10, items=[dict(product=4, quantity=1)]),
        },
        "quotes": {
            "quotes": dict(id=2, customer="테스트 전자"),
            "quote-items": dict(quote=2, action="add", product=4),
            "quote-review": dict(quote=2, item=3, version=2, decision="완료"),
            "quote-combos": dict(quote=2, action="create", items=[3, 4]),
            "quote-memo": dict(quote=2, before="", memo="참고"),
            "quote-status": dict(quote=2, canceled=True, reason="중복"),
            "order-analysis": None,
        },
        "estimates": {
            "estimates": dict(customer=1),
            "estimate-sheet": None,
            "estimate-mails": dict(estimate=3, action="link", mail=3),
            "quote-party": dict(quote=3, version=2, person="합성", email="", phone=""),
            "estimate-status": dict(estimate=3, version=3, action="cancel", reason="중복"),
            "prices": dict(estimate=kit_estimate, version=2, lines=[dict(kit_id=2, quantity=1, price=20)]),
        },
        "orders": {
            "orders": new_order(model("제어", 1)),
            "order-models": dict(order=2, version=2, models=[model("제어", 1, id=2, quantity=5)]),
            "order-memo": dict(order=2, before="", memo="발주"),
            "order-mails": dict(order=2, action="link", mail=3),
            "order-contacts": dict(order=2, version=3, contact_id=2),
            "order-status": dict(model=2, version=4, status="투입"),
            "order-party": dict(order=2, version=5, person="", email="", phone="02"),
        },
        "specifications": {
            "specs": None,
            "spec-recall": dict(sheet=1, version=2, moves=2, reason="중단"),
            "spec-holds": dict(screen="screen-1", models=[]),
        },
        "processes": {
            "process-scan": None,
            "process-removal": dict(scan=1),
        },
        "mail": {
            "tags": dict(action="add", name="긴급", description=""),
            "mail-tags": dict(action="add", mail=2, tag=1),
        },
    }
    # 회수한 사양서는 찍을 수 없으므로 공정 다음에 본다.
    actions["specifications recall"] = {"spec-recall": actions["specifications"].pop("spec-recall")}
    registered = {rule.rule for rule in app.create_app().url_map.iter_rules()
                  if rule.methods - {"GET", "HEAD", "OPTIONS"}}
    assert registered == {"/" + key for group in actions.values() for key in group} | {
        app.MAILBOX_PATH, app.MAILBOX_PATH + "/<int:mid>", "/records/<kind>/<string(minlength=0):raw_id>",
        # 자기만 쓰는 설정이라 변경 권한을 보지 않는 단 하나의 저장이다. 소유자의 확인은 test_saved_filters가 본다.
        "/saved-filters", "/documents/<kind>/editor/<name>", "/specs/<int:sid>/cancel"}
    for area, group in actions.items():
        for key, data in group.items():
            if key == "quote-combos":
                app.update_item(db, dict(quote=2, action="add", product=1))
            if key == "estimate-sheet":
                data = dict(estimate=3, version=1, **db.execute("SELECT sheet FROM estimate WHERE id=3").fetchone()[0])
            if key == "product-specs":
                data["seen"] = seen(db, product=4)
            if key == "order-analysis":
                # 발주에 올린 신규 모델의 분석은 견적요청 권한으로 마친다.
                app.create_order(db, new_order(model("새 보드")))
                spec, = db.execute("SELECT spec FROM order_model").fetchone()
                data = dict(model=1, seen=dict(spec=spec, type="신규"), spec=spec, type="신규", done=True)
            if key == "specs":
                # 앞의 모델은 투입해 사양서에 넣을 수 없으므로 대기 모델을 하나 더 둔다.
                app.create_order(db, new_order(model("전원", 3)))
                data = new_sheet(db, 3)
            if key == "process-scan":
                checked(db, "specifications", "/specs", dict(sheet=1, version=1, action="issue"), 204)
                data = dict(text=db.execute("SELECT number FROM spec_sheet").fetchone()[0], process="P1")
            status = 201 if key in ("customers", "products", "kits", "estimates", "orders", "specs") else 200 if key in ("process-scan", "spec-holds") else 204
            # 메일 연결과 담당자 바로잡기는 접수와 분석을 맡은 사람도 한다.
            checked(db, area.split()[0], "/" + key, data, status, others={"quotes"} if key in ("estimate-mails", "quote-party") else ())
    assert db.execute("SELECT area,action FROM business_history ORDER BY id").fetchall() == [
        (area, action) for area, names in [
            ("customers", "add rename deactivate contact_remove"),
            ("products", "create edit resize save"),
            ("quotes", "receive item_add item_review combo_create memo cancel"),
            ("orders", "model_analyze"),
            ("estimates", "create mail_link"),
            ("quotes", "party"),
            ("estimates", "cancel prices"),
            ("orders", "create model_add model_edit memo mail_link contact model_release party"),
            ("specifications", "create"),
            ("orders", "model_release"),
            ("specifications", "issue"),
            ("processes", "enter remove"),
            ("mail", "create tag_add"),
            ("specifications", "recall"),
            ("orders", "model_resume"),
        ] for action in names.split()]
    assert client("quotes").post("/estimate-mails", json=dict(estimate=1, action="link", mail=2)).status_code == 204
    assert client("orders").post("/order-models", json=actions["orders"]["order-models"]).status_code == 409
    assert client("quotes").post("/quote-memo", json=actions["quotes"]["quote-memo"]).status_code == 409
    for path in ("/estimate-rows/1/1", "/estimate-rows/1/orders/1", "/estimate-models/1"):
        assert client().get(path).status_code == 200


def test_delete(db, quote):
    app.estimates.draft_from_items(db, 1, record=app.record)
    app.create_order(db, new_order(model("제어", 1)))
    with db.transaction():
        app.save_spec(db, new_sheet(db, 1))
    kinds = ["specs", "orders", "estimates", "quotes", "mail", "kits", "products", "customers"]
    areas = {"kits": "products", "specs": "specifications"}
    assert {*kinds} == app.RECORDS.keys()
    db.execute("INSERT INTO customer(name) VALUES ('미사용')")
    db.execute("INSERT INTO mail(title) VALUES ('삭제 가능')")
    db.execute("INSERT INTO product(customer_id,code,name) VALUES(1,'DEL','삭제 가능')")
    for kind in kinds:
        area = areas.get(kind, kind)
        rid = {"customers": 3, "mail": 2, "products": 4}.get(kind, 1)
        path = f"/records/{kind}/{rid}"
        info = client().get(path)
        assert info.status_code == 200
        headers = {"X-Item-Count": str(info.json["count"])}
        before = snapshot(db)
        for user in (client(), client("orders" if area == "mail" else "mail"), client(*(identity.ALL_PERMISSIONS - {area}))):
            assert user.delete(path, headers=headers).status_code == 403
        assert snapshot(db) == before
        if kind in ("quotes", "estimates"):
            assert client(area).delete(path, headers=headers).status_code == 409
            assert snapshot(db) == before
            continue
        assert client(area).delete(path, headers=headers).status_code == 200
        assert client(area).delete(path, headers=headers).status_code == 404
        assert db.execute("""SELECT area,target_kind,target_id,actor_id FROM business_history
                             WHERE action='delete' ORDER BY id DESC LIMIT 1""").fetchone() == (
            area, app.RECORDS[kind][0], path.split("/")[-1], "tester")
    # 사양서를 삭제하면 넣은 모델이 대기로 돌아간다.
    assert db.execute("SELECT area,action FROM business_history ORDER BY id").fetchall() == [
        *((areas.get(kind, kind), "delete") for kind in kinds if kind not in ("quotes", "estimates"))]


def test_shared_targets(db, quote):
    app.estimates.draft_from_items(db, 1, record=app.record)
    app.create_order(db, new_order(model("제어", 1)))
    before = snapshot(db)
    for action, pair in (("memo", ("quote", "order")), ("mails", ("estimate", "order"))):
        for source, other in (pair, pair[::-1]):
            user = client(source + "s")
            third, = {"quote", "estimate", "order"} - set(pair)
            for targets in ({other: 1}, {source: 1, other: 1}, {source: 1, third: 1}):
                data = dict(targets, action="link", mail=1, memo="수정", before="")
                assert user.post(f"/{source}-{action}", json=data).status_code == 400
    assert snapshot(db) == before


def test_item_normalizes_product_once(db, quote):
    data = dict(quote=quote, action="update", item=1, name="제어", cu_outer="1 oz oz", seen=seen(db, item=1))
    assert client("quotes", "products").post("/quote-items", json=data).status_code == 204
    assert db.execute("SELECT spec->>'cu_outer' FROM quote_item WHERE id=1").fetchone() == ("1 oz",)
    assert client("quotes").post("/quote-items", json=data).status_code == 204


def test_product_writes(db, quote):
    quotes = client("quotes")
    item = dict(action="update", quote=1, item=1, array_cols=3, array_rows=1)
    for change in ({"name": "제어"}, {"type": "수정"}):
        assert quotes.post("/quote-items", json=dict(item, **change, seen=seen(db, item=1))).status_code == 204
    item["seen"] = seen(db, item=1)
    before = snapshot(db)
    assert client("products").post("/quote-items", json=dict(item, name="수정")).status_code == 403
    change = dict(quote=1, action="create", name="신규")
    for user in (quotes, client("products")):
        assert user.post("/quote-items", json=change).status_code == 403
    assert snapshot(db) == before
    assert client("quotes", "products").post("/quote-items", json=change).status_code == 204
    orders = client("orders")
    line = model("전원", 3)
    edited = dict(model("수정", 1), initial={"name": "제어"})
    before = snapshot(db)
    assert orders.post("/orders", json=new_order(line, model("신제품"), mails=[1])).status_code == 403
    assert snapshot(db) == before
    # 발주에서 바꾼 값은 그 수주 품목만의 사양이다. 제품 등록과 기본값 갱신은 여전히 별도 권한이다.
    assert orders.post("/orders", json=new_order(line, edited)).status_code == 201
    change = dict(order=1, version=2, models=[line, model("새 이름", 3, id=1)])
    before = snapshot(db)
    assert orders.post("/order-models", json=dict(change, models=[model("신제품")])).status_code == 403
    assert snapshot(db) == before
    assert orders.post("/order-models", json=change).status_code == 204
    assert db.execute("SELECT spec->>'name' FROM order_model WHERE id=1").fetchone() == ("새 이름",)
    assert db.execute("SELECT name FROM product WHERE id=3").fetchone() == ("전원",)


def test_virtual_mail(db, monkeypatch):
    monkeypatch.setenv("MAIL_DEMO", "1")
    guest = "/messages/a@example.test"
    payload = draft(files=[{"filename": "도면.txt", "data": "YWJj"}])
    mid = checked(db, "mail", guest, payload, 200)
    reader = client()
    message = reader.post(f"/messages/staff/{mid}", json={}).json
    assert not message["can_reply"]
    assert db.execute("SELECT is_read FROM mailbox_entry WHERE mailbox='staff'").fetchone() == (True,)
    assert reader.get(f"/messages/staff/{mid}/1").data == b"abc"
    assert reader.get(f"/messages/staff/{mid}/1/view").json["text"] == "abc"
    checked(db, "mail", "/messages/staff", draft("a@example.test", reply_to=mid), 200)
    assert reader.post(guest + "/" + str(mid), json={}).status_code == 200
    assert client("mail").post(guest, json=payload).json == mid
    assert db.execute("SELECT action,actor_id,related_id FROM business_history ORDER BY id").fetchall() == [
        ("virtual_send", "tester", None), ("virtual_reply", "tester", mid)]


def test_external_mail(db, external):
    path = "/messages/staff"
    settings = dict(mode="external", channel=CONFIG)
    key = checked(db, "mail", path, draft("visitor@example.test", **settings), 200)["request_id"]
    with mail_sync.claim(*CHANNEL):
        mail_sync.finish(key, 1, "failed")
    checked(db, "mail", path, dict(settings, retry=key, attempt=1), 200)
    with mail_sync.claim(*CHANNEL) as job:
        mail_sync.finish(key, 2, "unknown")
    mid = mail_sync.register(db, **dict(sent_letter(job), original_id=None))
    args = dict(settings, attempt=2, mid=mid)
    request = client().get(path + "/requests").json["requests"][0]
    assert request["can_compare"] and not request["can_link"]
    before = snapshot(db)
    assert client().post(path, json=dict(args, compare=key)).json == {"different": []}
    assert snapshot(db) == before
    checked(db, "mail", path, dict(args, link=key), 200)
    assert db.execute("SELECT mid FROM mail_dispatch").fetchone() == (mid,)


def test_read_recovers_abandoned_dispatch(db, external):
    path = "/messages/staff"
    payload = draft("visitor@example.test", mode="external", channel=CONFIG)
    assert client("mail").post(path, json=payload).status_code == 200
    db.execute("UPDATE mail_dispatch SET state='processing',attempt=1")
    assert client().get(path + "/overview").json["requests"][0]["state"] == "unknown"
    assert db.execute("SELECT state FROM mail_dispatch").fetchone() == ("unknown",)
    assert client().get(path + "/progress").status_code == 200
    assert db.execute("SELECT action,actor_id FROM business_history ORDER BY id").fetchall() == [
        ("send", "tester"), ("recover", "system:mail-sender")]
