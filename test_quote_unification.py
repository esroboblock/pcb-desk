"""접수부터 발신 정정까지 같은 견적과 발행본을 따라간다."""
import pytest

import app
from test_estimate import finish_reanalysis, priced
from test_quote_handoff import handoff, review
from test_quote_requests import client, mails
from test_transactions import simultaneous

pytestmark = pytest.mark.integration


def requests():
    return {line["qid"]: line for line in client().get("/data").json}


def sales():
    return {line["id"]: line for line in client().get("/products").json["estimates"]}


def act(qid, action, *, area="estimates", code=204, **fields):
    payload = dict(estimate=qid, action=action, version=sales()[qid]["version"])
    response = client(area).post("/estimate-status", json={**payload, **fields})
    assert response.status_code == code, response.data


def draft(db, qid, note="초안"):
    version, sheet = db.execute("SELECT version,sheet FROM quote WHERE id=%s", (qid,)).fetchone()
    data = dict(estimate=qid, version=version, head=sheet["head"], rows=priced(note=note))
    assert client("estimates").post("/estimate-sheet", json=data).status_code == 204
    finish_reanalysis(db, qid)


def transfer(db, quote):
    for item in (1, 2):
        review(db, item, "완료")
    response = client("quotes").post("/estimates", json=handoff(db))
    assert response.status_code == 201, response.data


def test_receipt_without_number_and_immutable_origin(db, quote, web):
    mid, related = mails(db, 2)
    body = {"id": mid, "customer": "테스트 전자"}
    assert simultaneous(web + "/quotes", body, body) == [204, 204]
    qid, number = db.execute("SELECT id,number FROM quote WHERE mid=%s", (mid,)).fetchone()
    assert number is None
    assert qid not in sales()
    desk = client("quotes")
    assert desk.post("/quote-status", json=dict(quote=qid, canceled=True, reason="중복")).status_code == 204
    assert desk.post("/quotes", json=body).status_code == 409
    assert db.execute("SELECT id,number FROM quote WHERE mid=%s", (mid,)).fetchall() == [(qid, number)]
    assert desk.post("/quote-status", json=dict(quote=qid, canceled=False)).status_code == 204
    app.update_item(db, dict(quote=qid, action="add", product=1))
    line = next(line for line in app.quote_requests.list_items(db) if line["quote_id"] == qid)
    payload = dict(quote=qid, item=line["id"], version=line["review_version"], decision="완료", update_product=False)
    assert desk.post("/quote-review", json=payload).status_code == 204
    assert desk.post("/estimates", json=handoff(db, qid)).status_code == 201
    assert sales()[qid]["mid"] == mid and sales()[qid]["quote_id"] == qid
    seller = client("estimates")
    url = "/estimate-mails"
    original, = [link for link in seller.get("/products").json["mails"] if link["estimate_id"] == qid]
    assert original["original"] and original["mid"] == mid
    remove = dict(estimate=qid, mail=mid, action="remove", version=original["version"])
    assert seller.post(url, json=remove).status_code == 409
    assert seller.post(url, json=dict(estimate=qid, mail=related, action="link", note="관련")).status_code == 204
    assert db.execute("SELECT mid FROM quote_mail WHERE quote_id=%s ORDER BY mid", (qid,)).fetchall() == [(mid,), (related,)]
    version, = db.execute("SELECT xmin::text FROM quote_mail WHERE quote_id=%s AND mid=%s", (qid, related)).fetchone()
    assert seller.post(url, json=dict(remove, mail=related, version=version)).status_code == 204
    assert sales()[qid]["mid"] == mid


@pytest.mark.parametrize("stage", ["접수", "분석 중", "견적 대기", "작성 중"])
def test_cancel_returns_to_stage_with_its_permission(db, quote, stage):
    if stage == "접수":
        db.execute("DELETE FROM quote_item")
    elif stage in ("견적 대기", "작성 중"):
        transfer(db, quote)
        if stage == "작성 중":
            act(quote, "start")
    early = stage in ("접수", "분석 중")
    owner, other = ("quotes", "estimates") if early else ("estimates", "quotes")
    assert (requests()[quote]["stage"], requests()[quote]["status"]) == (stage, stage)
    number, = db.execute("SELECT number FROM quote WHERE id=1").fetchone()

    def toggle(area, canceled):
        if early:
            return client(area).post("/quote-status", json=dict(quote=quote, canceled=canceled, reason="오접수")).status_code
        return client(area).post("/estimate-status", json=dict(estimate=quote, action="cancel" if canceled else "resume",
                                                                reason="오접수", version=sales()[quote]["version"])).status_code

    for canceled in (True, False):
        before = sales().get(quote)
        assert toggle(other, canceled) == 403
        assert toggle(owner, canceled) == 204
        line = requests()[quote]
        assert (line["status"], line["stage"]) == ("취소" if canceled else stage, stage)
        if before:
            assert sales()[quote]["version"] > before["version"]
    assert db.execute("SELECT number FROM quote WHERE id=1").fetchone() == (number,)


def test_no_deletion_even_before_first_issue(db, quote):
    desk = client("quotes", "estimates")
    for phase in ("분석 중", "견적 대기"):
        assert requests()[quote]["status"] == phase
        for resource in ("quotes", "estimates"):
            reply = desk.delete(f"/records/{resource}/{quote}", headers={"X-Item-Count": "2"})
            assert reply.status_code in (404, 409)
        assert db.execute("SELECT id FROM quote WHERE id=1").fetchone() == (1,)
        if phase == "분석 중":
            transfer(db, quote)


def test_one_number_concurrent_issue_and_independent_copy(db, quote, web):
    number, = db.execute("SELECT number FROM quote WHERE id=1").fetchone()
    transfer(db, quote)
    assert sales()[quote]["status"] == "견적 대기"
    act(quote, "start", area="quotes", code=403)
    act(quote, "start")
    draft(db, quote)
    payload = dict(estimate=quote, version=sales()[quote]["version"], action="complete")
    assert simultaneous(web + "/estimate-status", payload, payload) == [204, 204]
    assert db.execute("SELECT quote_id,revision FROM quote_revision").fetchall() == [(quote, 1)]
    act(quote, "cancel", reason="발행 뒤", code=409)
    act(quote, "send", revision=1)
    assert client("quotes").post("/estimates", json={"copy": quote}).status_code == 403
    assert client("estimates").post("/estimates", json={"copy": quote}).status_code == 201
    original, copy = sorted(sales().values(), key=lambda line: line["id"])
    assert number is None and original["number"].startswith("E-") and original["status"] == "발송 완료"
    assert copy["copied_from"] == quote and copy["number"] is None and copy["mid"] is None
    assert copy["quote_id"] is None and copy["stage"] == "작성 중"
    assert not db.execute("SELECT revision FROM quote_revision WHERE quote_id=%s", (copy["id"],)).fetchall()
    assert not db.execute("SELECT id FROM quote_send WHERE quote_id=%s", (copy["id"],)).fetchall()


def test_sends_and_corrections_are_revision_specific(db, quote):
    transfer(db, quote)
    act(quote, "start")
    draft(db, quote)
    act(quote, "complete")
    act(quote, "send", revision=1)
    act(quote, "send", revision=1)

    def sends():
        return sorted(client().get("/products").json["sends"], key=lambda line: line["id"])

    first, second = sends()
    assert all(line["revision"] == 1 and line["estimate_id"] == quote and line["sent"] and line["sender"] for line in sends())
    act(quote, "unsend", revision=1, send_id=first["id"], reason="  ", code=400)
    act(quote, "unsend", revision=1, send_id=first["id"], reason="중복", area="quotes", code=403)
    act(quote, "unsend", revision=1, send_id=first["id"], reason="중복")
    assert sales()[quote]["status"] == "발송 완료"
    act(quote, "unsend", revision=1, send_id=first["id"], reason="재정정", code=409)
    act(quote, "unsend", revision=1, send_id=second["id"], reason="대상 오류")
    assert sales()[quote]["status"] == "발행 완료"
    assert sends() == [first, second]
    corrections = client().get("/products").json["unsends"]
    assert {(line["send_id"], line["reason"]) for line in corrections} == {(first["id"], "중복"), (second["id"], "대상 오류")}
    assert all(line["actor"] for line in corrections)
    act(quote, "send", revision=1)
    latest = sends()[-1]
    act(quote, "revise")
    draft(db, quote, "둘째")
    act(quote, "complete")
    act(quote, "revise")
    draft(db, quote, "작성 중인 셋째")
    before = db.execute("SELECT sheet FROM quote WHERE id=1").fetchone()
    act(quote, "unsend", revision=1, send_id=latest["id"], reason="과거 발송 정정")
    act(quote, "send", revision=1)
    assert sales()[quote]["status"] == "작성 중"
    assert db.execute("SELECT sheet FROM quote WHERE id=1").fetchone() == before
    act(quote, "discard")
    assert sales()[quote]["status"] == "발행 완료"
    assert db.execute("SELECT revision FROM quote_revision ORDER BY revision").fetchall() == [(1,), (2,)]


def test_direct_entry_and_stale_sales_version(db, quote):
    before = set(sales())
    assert client("quotes").post("/estimates", json={"customer": 1}).status_code == 403
    assert client("estimates").post("/estimates", json={"customer": 1}).status_code == 201
    qid, = set(sales()) - before
    direct = sales()[qid]
    assert direct["status"] == "작성 중" and direct["number"] is None
    assert direct["mid"] is None and direct["quote_id"] is None and direct["copied_from"] is None
    assert client("quotes").post("/quote-status", json=dict(quote=qid, canceled=True, reason="오접수")).status_code in (403, 409)
    act(qid, "cancel", reason="오접수")
    act(qid, "resume", version=direct["version"], code=409)
    act(qid, "resume")
    assert sales()[qid]["number"] == direct["number"]
    assert sales()[qid]["status"] == "작성 중"


def test_wrong_send_target_does_not_change_another_revision(db, quote):
    transfer(db, quote)
    act(quote, "start")
    draft(db, quote)
    act(quote, "complete")
    act(quote, "send", revision=1)
    original, = client().get("/products").json["sends"]
    act(quote, "revise")
    act(quote, "complete")
    act(quote, "send", revision=2)
    act(quote, "unsend", revision=2, send_id=original["id"], reason="대상 오류", code=409)
    assert not client().get("/products").json["unsends"]
    act(quote, "unsend", revision=1, send_id=original["id"], reason="이전 발송 정정")
    assert sales()[quote]["status"] == "발송 완료"
    act(quote, "revise")
    act(quote, "discard")
    assert sales()[quote]["status"] == "발송 완료"


def test_late_send_requires_target_after_reload(db, quote):
    """R1을 열어 둔 동안 R2를 발행했다. 새로 읽고 R1을 다시 전송해도 R2는 미발송이다."""
    transfer(db, quote)
    act(quote, "start")
    draft(db, quote)
    act(quote, "complete")
    old = sales()[quote]["version"]
    act(quote, "revise")
    draft(db, quote, "둘째")
    act(quote, "complete")
    desk = client("estimates")
    payload = dict(estimate=quote, action="send", version=sales()[quote]["version"])
    assert desk.post("/estimate-status", json=payload).status_code == 400
    act(quote, "send", revision=1, version=old, code=409)
    assert not desk.get("/products").json["sends"]
    act(quote, "send", revision=1)
    fresh = desk.get("/products").json
    sent, = fresh["sends"]
    assert sent["revision"] == 1
    assert [(line["revision"], bool(line["sent"])) for line in fresh["revisions"]] == [(2, False), (1, True)]
    assert sales()[quote]["status"] == "발행 완료"


def test_pre_unification_tab_cannot_overwrite_another_customer(db, quote, migrate):
    """0035의 견적서 1과 0036의 견적 1은 번호와 버전이 같아도 고객사가 다르다."""
    from alembic import command
    from psycopg.types.json import Jsonb

    from backend.estimates.service import new_document
    from test_migrations import CONFIG
    from test_order import model, new_order

    db.execute("UPDATE quote SET number=concat('OLD-',id) WHERE number IS NULL")
    command.downgrade(CONFIG, "0035")
    # 이미 쓴 요청 번호 2는 새 견적에 다시 쓰지 않는다.
    db.execute("SELECT nextval(pg_get_serial_sequence('quote','id'))")
    old = new_document(db, "다른 고객", "", "", priced(note="이전 창"))
    current = new_document(db, "테스트 전자", "", "", priced(note="인계 원본"))
    db.execute("INSERT INTO estimate(customer_id,number,sheet) VALUES (2,'E-2610010001',%s)", (Jsonb(old),))
    db.execute("INSERT INTO estimate(quote_id,number,sheet) VALUES (1,'E-2610010002',%s)", (Jsonb(current),))
    payload = dict(estimate=1, version=1, head=old["head"], rows=priced(note="다른 고객의 수정"))
    migrate()
    assert db.execute("SELECT estimate_id,quote_id FROM legacy_estimate_map ORDER BY estimate_id").fetchall() == [(1, 3), (2, 1)]
    assert db.execute("SELECT id,customer_id,version FROM quote ORDER BY id").fetchall() == [(1, 1, 1), (3, 2, 1)]
    converted = db.execute("SELECT sheet FROM quote ORDER BY id").fetchall()
    assert [doc["head"] for doc, in converted] == [current["head"], old["head"]]
    assert [[line["cells"] for line in doc["rows"]] for doc, in converted] == [
        [line["cells"] for line in original["rows"]] for original in (current, old)]
    server = app.create_app()
    server.config.update(DELIVER=True, MAIL_MODE="external")
    tab = server.test_client()
    mid, = mails(db, 1)
    line = model("다른 고객의 수정", estimate=1, revision=1)
    writes = [
        ("/estimate-sheet", payload),
        ("/estimate-status", dict(estimate=1, version=1, action="cancel", reason="중복")),
        ("/estimates", {"copy": 1}),
        ("/estimate-mails", dict(estimate=1, action="link", mail=mid, note="예전 창")),
        ("/prices", dict(estimate=1, version=1, lines=[dict(kit_id=1, quantity=2, price=10)])),
        ("/orders", new_order(line, customer=2)),
        ("/order-models", dict(order=1, version=1, models=[line])),
        ("/messages/staff", {"estimate_id": 1, "mode": "external"}),
    ]
    for url, body in writes:
        response = tab.post(url, json=body)
        assert response.status_code == 409 and "새로고침" in response.json["message"], (url, response.data)
    assert tab.post("/estimate-sheet", json=payload, headers={"X-Quote-Identity": "old"}).status_code == 409
    assert db.execute("SELECT sheet FROM quote ORDER BY id").fetchall() == converted
    assert not db.execute("SELECT id FROM business_history").fetchall()
    assert client("estimates").post("/estimate-sheet", json=dict(payload, estimate=3)).status_code == 204
    assert db.execute("SELECT sheet FROM quote WHERE id=1").fetchone() == converted[0]
    assert db.execute("SELECT sheet->'head'->>'company',version FROM quote WHERE id=3").fetchone() == ("다른 고객", 2)


def test_extension_validation_then_same_number_and_output(db, quote, monkeypatch):
    from backend.common.publication import Registry
    transfer(db, quote)
    act(quote, "start")
    draft(db, quote)
    version = sales()[quote]["version"]
    url = f"/documents/estimate/{quote}/1/"
    monkeypatch.setenv("DATABASE_URL", db.info.dsn)
    registry = Registry(required={"issue": ("trade",)})
    user = app.create_app(documents={"estimate": registry}).test_client()
    command = dict(estimate=quote, action="complete", version=version)
    headers = {"X-Quote-Identity": "unified-v1"}
    assert user.get(url+"preview").status_code == 409
    assert user.post("/estimate-status", json=command, headers=headers).status_code == 409
    assert db.execute("SELECT number,version FROM quote").fetchone() == (None, version)
    registry.required.clear()
    assert user.post("/estimate-status", json=command, headers=headers).status_code == 204
    frozen = user.get(url+"print").json
    assert frozen["id"] == quote and frozen["revision"] == 1 and frozen["number"].startswith("E-")
    assert frozen["actor"] and frozen["issued"]
    db.execute("UPDATE customer SET name='새 이름' WHERE id=1")
    act(quote, "revise")
    assert user.get(f"/documents/estimate/{quote}/2/pdf").status_code == 409
    draft(db, quote, "정정")
    act(quote, "complete")
    assert user.post("/estimate-status", json=command, headers=headers).status_code == 204
    assert user.get(url+"print").json == frozen
    assert user.get(f"/documents/estimate/{quote}/2/print").json["number"] == frozen["number"]
    assert db.execute("SELECT revision FROM quote_revision ORDER BY revision").fetchall() == [(1,), (2,)]
    book = user.get(url+"excel")
    assert book.status_code == 200 and frozen["number"] in book.text and "새 이름" not in book.text
    assert "application/vnd.ms-excel" in book.content_type
