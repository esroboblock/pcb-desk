"""격리된 PostgreSQL에서 실제 저장 이력과 트랜잭션 경계를 검사한다."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from flask import request
from sqlalchemy.exc import DBAPIError

import app
import database
import identity
import mail_sync
import samples
from conftest import seen
from test_estimate import priced
from test_mail_sync import CHANNEL, CONFIG, LETTER, external as external, sent_letter
from test_order import model, new_order
from test_virtual_mail import draft


pytestmark = pytest.mark.common


def actions(db):
    return [a for a, in db.execute("SELECT action FROM business_history ORDER BY id")]


def test_acceptance(db, quote):
    calls = []

    def identify():
        calls.append(user.actor_id)
        return user

    client = app.create_app(user_provider=identify).test_client()
    a = identity.Actor("A", "처음", {"quotes"})
    b = identity.Actor("B", "독자", set())
    for user in (a, b):
        assert client.get("/data").json[0]["qid"] == quote
        assert client.get("/records/quotes/1").json["count"] == 2
    assert not actions(db)

    def memo(before, value):
        return client.post("/quote-memo", json=dict(quote=1, before=before, memo=value,
                                                    actor_id="spoof", display_name="무시")).status_code

    user = a
    assert memo("", "첫째") == 204
    user = b
    assert memo("첫째", "둘째") == 403
    assert actions(db) == ["memo"]
    user = identity.Actor("B", "작성자", {"quotes"})
    assert memo("첫째", "둘째") == 204
    assert memo("둘째", " 둘째 ") == 204
    assert memo("첫째", "충돌") == 409
    user = identity.Actor("A", "변경", identity.ALL_PERMISSIONS)
    for canceled, code in ((True, 204), (True, 409), (False, 204)):
        assert client.post("/quote-status", json=dict(quote=1, canceled=canceled, reason="중복")).status_code == code
    assert client.delete("/records/quotes/1", headers={"X-Item-Count": "2"}).status_code == 409
    assert db.execute("SELECT 1 FROM quote").fetchone()
    assert len(calls) == 13
    assert db.execute("""SELECT actor_id,display_name,action FROM business_history
                         WHERE target_kind='quote' AND target_id='1' AND actor_kind='user' ORDER BY id""").fetchall() == [
        ("A", "처음", "memo"), ("B", "작성자", "memo"), ("A", "변경", "cancel"),
        ("A", "변경", "resume")]
    assert len(actions(db)) == 4


def test_concurrent_users(db, quote):
    ready = Barrier(2)

    def identify():
        actor = request.environ["test.actor"]
        ready.wait(timeout=5)
        return actor

    web = app.create_app(user_provider=identify)

    def save(pid):
        actor = identity.Actor(str(pid), f"작성자 {pid}", {"products"})
        return web.test_client().post("/product-size", environ_overrides={"test.actor": actor},
                                      json=dict(product=pid, width=1, height=2)).status_code

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(save, [1, 3, 2, 2])) == [204] * 4
    assert db.execute("SELECT target_id,actor_id FROM business_history ORDER BY target_id").fetchall() == [
        ("1", "1"), ("2", "2"), ("3", "3")]


def test_products_and_quotes(db, quote):
    client = app.create_app().test_client()

    def post(path, **data):
        assert client.post("/" + path, json=data).status_code in (201, 204)

    post("products", name="새 제품", customer_id=1)
    kit = dict(id=2, name="새 제품", cols=1, rows=1, width=20, height=30)
    for pid in (4, 4, 1, 1):
        post("kits", **kit, items=[dict(product=pid, quantity=1)], seen=seen(db, kit=2))
        post("product-specs", product=4, layers=2, cu_outer="1 oz", seen=seen(db, product=4))
    post("quotes", id=1, customer="테스트 전자")
    post("quote-combos", quote=1, action="create", items=[1, 2])
    for _ in range(2):
        post("quote-combos", quote=1, action="size", combo=1, kit_width=10, kit_height=10)
    post("quote-combos", quote=1, action="release", combo=1)
    post("quote-items", quote=1, action="create", name="신규")
    for _ in range(2):
        post("quote-items", quote=1, item=3, action="update", name="수정", array_rows=2, array_cols=1, seen=seen(db, item=3))
    post("quote-items", quote=1, item=3, action="remove")
    post("quote-items", quote=1, action="add", product=5)
    assert actions(db) == ["create", "save", "edit", "save", "combo_create", "combo_size", "combo_release",
                           "create", "item_add", "item_edit", "item_remove", "item_add"]
    assert db.execute("SELECT DISTINCT actor_id,display_name FROM business_history").fetchall() == [
        ("standalone", "기본 사용자")]


def test_orders(db, quote):
    client = app.create_app().test_client()
    lines = [model("제어", 1), dict(model("복사"), copy=True)]
    assert client.post("/orders", json=new_order(*lines, mails=[1])).status_code == 201
    edits = [model("제어", 1, id=1), model("복사", 4, id=2, type="신규")]
    for version, models in enumerate([edits, [model("변경", 1, id=1)]], 2):
        assert client.post("/order-models", json=dict(order=1, version=version, models=models)).status_code == 204
    assert actions(db) == ["create", "mail_link", "model_add", "copy", "model_add",
                           "model_remove", "model_edit"]
    assert db.execute("SELECT target_id,action FROM business_history WHERE area='products' ORDER BY id").fetchall() == [
        ("4", "copy")]


def test_model_status_actions(db, quote):
    client = app.create_app().test_client()
    assert client.post("/orders", json=new_order(model("제어", 1))).status_code == 201
    for version, status in enumerate(("투입", "대기", "취소", "대기"), 2):
        data = dict(model=1, version=version, status=status, reason="합성")
        assert client.post("/order-status", json=data).status_code == 204
        assert client.post("/order-status", json=data).status_code == 409
    assert actions(db) == ["create", "model_add", "model_release", "model_resume", "model_cancel", "model_resume"]


def test_estimate_workflow(db, kit_estimate):
    from test_estimate import finish_reanalysis
    client = app.create_app().test_client()
    client.environ_base["HTTP_X_QUOTE_IDENTITY"] = "unified-v1"
    for version in (2, 3):
        data = dict(estimate=1, version=version, lines=[dict(kit_id=2, quantity=5, price=3)])
        assert client.post("/prices", json=data).status_code == 204
    assert client.post("/estimates", json=dict(customer=1)).status_code == 201
    version = None
    for action, note in [("link", ""), ("update", "자료"), ("update", " 자료 "), ("remove", "")]:
        result = client.post("/estimate-mails", json=dict(estimate=2, mail=1, action=action, note=note, version=version))
        assert result.status_code == 204
        version = result.headers.get("Mail-Version")
    for version in (1, 2):
        head = db.execute("SELECT sheet->'head' FROM estimate WHERE id=2").fetchone()[0]
        data = dict(estimate=2, version=version, head=head, rows=priced())
        assert client.post("/estimate-sheet", json=data).status_code == 204
        assert client.post("/estimate-sheet", json=data).status_code == 409
    finish_reanalysis(db, 2)
    for action in ("cancel", "resume", "complete", "send", "revise", "discard", "revise", "complete"):
        version, = db.execute("SELECT version FROM estimate WHERE id=2").fetchone()
        assert client.post("/estimate-status", json=dict(estimate=2, action=action, version=version, reason="중복", revision=1)).status_code == 204
    undo = dict(estimate=2, action="unsend", revision=1, send_id=1, orders=[], reason="잘못 누름")
    assert [client.post("/estimate-status", json=undo).status_code for _ in range(2)] == [204, 409]
    assert client.post("/estimates", json=dict(copy=2)).status_code == 201
    assert actions(db) == ["prices", "create", "mail_link", "mail_note", "mail_remove", "sheet", "cancel",
                           "resume", "complete", "send", "revise", "discard", "revise", "complete", "unsend", "analysis_inherit", "copy"]


def send(client):
    payload = draft("visitor@example.test", mode="external", channel=CONFIG)
    for _ in range(2):
        assert client.post("/messages/staff", json=payload).json == {"request_id": payload["key"]}
    return payload["key"]


@pytest.mark.parametrize("first", [True, False])
def test_external_actors(db, external, first):
    actor = identity.Actor("A", "작성자", {"mail"})
    key = send(app.create_app(user_provider=lambda: actor).test_client())
    with mail_sync.claim(*CHANNEL) as job:
        letter = sent_letter(job)
        if first:
            mail_sync.register(db, **letter)
        mail_sync.finish(key, 1, "unknown")
        mail_sync.finish(key, 1, "unknown")
        mail_sync.finish(key, 1, "success")
        mid = mail_sync.register(db, **letter)
        assert mid == mail_sync.register(db, **letter)
    collector, sender = identity.MAIL_COLLECTOR, identity.MAIL_SENDER
    events = [("send", actor, key, 0), ("claim", sender, key, 1)]
    results = [("unknown", sender, key, 1), ("success", sender, key, 1)]
    collected = [("collect", collector, str(mid), None), ("auto_link", collector, key, 1)]
    events += collected + results if first else results + collected
    assert db.execute("""SELECT action,actor_kind,actor_id,display_name,target_id,attempt FROM business_history
                         ORDER BY id""").fetchall() == [
        (action, who.kind, who.actor_id, who.display_name, target, attempt) for action, who, target, attempt in events]
    assert db.execute("SELECT related_id FROM business_history WHERE action='auto_link'").fetchone() == (mid,)


def reject(db, action):
    # 기존 행은 그대로 두고 새 INSERT만 실제 CHECK 위반으로 거부한다.
    db.execute(f"ALTER TABLE business_history ADD CONSTRAINT injected CHECK (action <> '{action}') NOT VALID")


def stored():
    with database.connect() as db:
        return {name: db.execute(f"SELECT to_jsonb(t) FROM {name} t ORDER BY 1").fetchall()
                for name, in db.execute("SELECT tablename FROM pg_tables WHERE schemaname=current_schema()")}


@pytest.mark.parametrize("action", ["create", "memo", "delete", "item_add", "model_add", "send", "collect"])
def test_rejected_insert(db, quote, external, action, caplog):
    db.execute("INSERT INTO product(customer_id,code,name) VALUES(1,'DEL','삭제 대상')")
    reject(db, action)
    before = stored()
    client = app.create_app().test_client()
    response = None
    if action == "collect":
        with pytest.raises(psycopg.errors.CheckViolation):
            mail_sync.register(db, **LETTER)
    elif action == "delete":
        response = client.delete("/records/products/4", headers={"X-Item-Count": "0"})
    else:
        path, payload = {
            "create": ("products", dict(customer_id=1, name="신규")),
            "memo": ("quote-memo", dict(quote=1, before="", memo="변경")),
            "item_add": ("quote-items", dict(quote=1, action="create", name="신규")),
            "model_add": ("orders", new_order(model("신규"), mails=[1])),
            "send": ("messages/staff", draft("visitor@example.test", mode="external", channel=CONFIG)),
        }[action]
        response = client.post("/" + path, json=payload)
    if response is not None:
        assert response.status_code == 500
        assert response.json == {"message": "업무 이력을 저장하지 못했습니다."}
    assert f"action={action} sqlstate=23514" in caplog.text
    assert "기본 사용자" not in caplog.text and "메일 수집기" not in caplog.text
    assert stored() == before


def test_sender_rollback(db, external):
    key = send(app.create_app().test_client())
    reject(db, "claim")
    before = stored()
    with pytest.raises(psycopg.errors.CheckViolation), mail_sync.claim(*CHANNEL):
        pytest.fail("선점 커밋 실패")
    assert stored() == before
    db.execute("ALTER TABLE business_history DROP CONSTRAINT injected")
    with mail_sync.claim(*CHANNEL):
        reject(db, "success")
        before = stored()
        with pytest.raises(psycopg.errors.CheckViolation):
            mail_sync.finish(key, 1, "success")
        assert stored() == before
    assert actions(db) == ["send", "claim", "recover"]
    with mail_sync.claim(*CHANNEL) as empty:
        assert empty is None
    assert stored()["mail_dispatch"][0][0]["state"] == "unknown"


def test_recovery_rollback(db, external):
    for _ in range(2):
        send(app.create_app().test_client())
    db.execute("UPDATE mail_dispatch SET state='processing',attempt=1")
    reject(db, "recover")
    before = stored()
    with pytest.raises(psycopg.errors.CheckViolation):
        mail_sync.recover(db)
    assert stored() == before
    db.execute("ALTER TABLE business_history DROP CONSTRAINT injected")
    mail_sync.recover(db)
    mail_sync.recover(db)
    assert actions(db) == ["send", "send", "recover", "recover"]


def test_reconcile_savepoint(db, external):
    key = send(app.create_app().test_client())
    with mail_sync.claim(*CHANNEL) as job:
        reject(db, "auto_link")
        mid = mail_sync.register(db, **sent_letter(job))
        state = stored()
        assert len(state["external_mail"]) == 1 and state["mail_dispatch"][0][0]["mid"] is None
        assert actions(db) == ["send", "claim", "collect"]
        mail_sync.finish(key, 1, "unknown")
        assert stored()["mail_dispatch"][0][0]["state"] == "unknown"
        assert actions(db) == ["send", "claim", "collect", "unknown"]
        db.execute("ALTER TABLE business_history DROP CONSTRAINT injected")
        mail_sync.finish(key, 1, "success")
    assert stored()["mail_dispatch"][0][0]["mid"] == mid
    assert db.execute("SELECT actor_id FROM business_history WHERE action='auto_link'").fetchall() == [
        ("system:mail-sender",)]


def test_upgrade_and_preservation(empty_database, migrate, monkeypatch):
    # 자료는 지금 버전에서 넣고 내린다. 사양서와 공정 기록이 있으면 내릴 수 없다.
    migrate()
    # 0016의 자료 보존을 대조할 수 있도록 계산표만 쓰던 방식으로 예제를 준비한다.
    with monkeypatch.context() as legacy:
        legacy.setattr(samples, "insert_sheets", lambda db: None)
        legacy.setattr(app.estimates, "sync", lambda *args, **kwargs: None)
        with database.connect() as db:
            samples.insert(db)
            db.execute("UPDATE quote_revision SET publication=NULL")
            # 0016 예제에는 분석 완료 근거 문서가 없었다. 견적·발행본 연결은 그대로 검사한다.
            db.execute("UPDATE order_model SET analysis_source=NULL")
    command.downgrade(Config("alembic.ini"), "0016")
    migrate("0017_sent")
    with database.connect() as db:
        mid, = db.execute("INSERT INTO mail(source,title) VALUES ('external','보낸 메일') RETURNING id").fetchone()
        db.execute("INSERT INTO mail_file(mid,filename,content) VALUES (%s,'자료','abc')", (mid,))
        db.execute("""INSERT INTO external_mail(source,account,folder,uid,mid,collected,sent)
                      VALUES ('sample','staff-1','Sent','42',%s,true,true)""", (mid,))
        db.execute("""INSERT INTO mail_dispatch(request_id,source,account,payload,state,attempt,result,mid,link_method)
                      VALUES (gen_random_uuid(),'sample','staff-1','{}','success',1,'접수',%s,'auto')""", (mid,))
        db.execute("INSERT INTO dispatch_key SELECT request_id,attempt,'<test>' FROM mail_dispatch")
    before = stored()
    with pytest.raises(DBAPIError, match="발송 이력"):
        command.downgrade(Config("alembic.ini"), "0016")
    with pytest.raises(SystemExit, match="버전"):
        database.check_database()
    migrate("0035")
    after = stored()
    assert not after.pop("business_history")
    for state in (before, after):
        state.pop("alembic_version")
    # 사양서·공정의 표, 고객사의 버전, 견적요청과 발주의 담당자, 발주 모델과 취소 사유와 리비전에 남긴 사양의 빈 칸, 견적요청으로 만든 견적서의 제품이 더해지고 SILK 방식이 없어질 뿐이다.
    assert {(row.pop("sheet_id"), row.pop("analysis")) for row, in after["order_model"]} == {(None, "")}
    assert {row.pop("cancel_reason") for row, in after["quote"]} == {""}
    assert {row.pop("version") for row, in after["customer"]} == {1}
    assert {row.pop("contact_id") for name in ("quote", "sales_order") for row, in after[name]} == {None}
    from test_migrations import legacy_quote_snapshot, remove_price_refs

    remove_price_refs(row for row, in after["order_model"])
    after = legacy_quote_snapshot(after)
    assert all(row.pop("spec")["name"] for row, in after["quote_item"])
    assert {row.pop("specs") for row, in after["estimate_revision"]} == {None}
    assert all(bool(row.pop("analyzed")) == bool(row["quote_id"]) for row, in after["estimate"])
    for row in [row for row, in before["product"]] + [row["spec"] for row, in before["order_model"]]:
        row.pop("silk_method", None)
    assert {name: after[name] for name in before} == before
    migrate()
    database.check_database()
    client = app.create_app().test_client()
    assert client.post("/products", json=dict(customer_id=1, name="신규")).status_code == 201
    saved = stored()
    assert len(saved["business_history"]) == 1
    with pytest.raises(DBAPIError, match="업무 이력"):
        command.downgrade(Config("alembic.ini"), "0017_sent")
    assert stored() == saved
