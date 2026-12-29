import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import urlopen

import psycopg
import pytest

import app
from database import connect
from mail_store import PostgresMailbox, RetryConflict
from mail_sync import claim, finish, register
from test_transactions import post, simultaneous
from test_virtual_mail import draft, read

pytestmark = pytest.mark.contract


CHANNEL = ("sample", "staff-1")
CONFIG = json.dumps([*CHANNEL, "sales@example.test"])
NOW = datetime.now(timezone.utc)
LETTER = dict(source="sample", account="staff-1", folder="Inbox", uid="1", sent=False,
              sender="합성", sender_address="visitor@example.test", recipients=["sales@example.test"],
              cc=["team@example.test"], title="등록", body="본문", original_id="<test>",
              sent_at=NOW, received_at=NOW, in_reply_to="<prior>", refs=["<first>", "<prior>"],
              files=[("도면.txt", b"a"), ("도면.txt", b"b")])


@pytest.fixture
def external(monkeypatch):
    for key, value in dict(MAIL_MODE="external", MAIL_SOURCE="sample", MAIL_ACCOUNT="staff-1",
                           MAIL_FROM="sales@example.test", MAIL_DEMO="1").items():
        monkeypatch.setenv(key, value)


def test_register(db, quote):
    eid = app.estimates.draft_from_items(db, quote, record=app.record)
    def collect(_):
        with connect() as conn:
            return register(conn, **LETTER)

    with ThreadPoolExecutor(6) as pool:
        ids = list(pool.map(collect, range(6)))
    mid = ids[0]
    assert len(set(ids)) == 1
    box = PostgresMailbox(db, "staff")
    m = box.detail(mid)
    assert m["original_id"] == "<test>" and m["refs"] == LETTER["refs"]
    assert m["in_reply_to"] == "<prior>" and m["cc"] == LETTER["cc"]
    assert [box.attachment(mid, f["id"])["content"] for f in m["files"]] == [b"a", b"b"]
    with db.transaction():
        qid = app.create_quote(db, mid, 1)
        app.link_mail(db, dict(estimate=eid, mail=mid, action="link", note="보존"))
    assert register(db, **LETTER) == mid
    item = box.messages()[0]
    assert item["qid"] == qid and item["is_read"] and item["sender_company_id"] is None
    assert db.execute("SELECT note FROM estimate_mail WHERE mid=%s", (mid,)).fetchone() == ("보존",)
    for change in [dict(body="수정"), dict(files=LETTER["files"][::-1]), dict(original_id=None),
                   dict(sent=True), dict(received_at=None), dict(refs=[])]:
        with pytest.raises(RetryConflict):
            register(db, **dict(LETTER, **change))
    assert register(db, **dict(LETTER, account="staff-2")) != mid
    assert register(db, **dict(LETTER, uid="2")) != mid
    assert register(db, **dict(LETTER, uid="3", original_id=None)) != mid
    assert len(box.messages()) == 5


def test_register_attachment_pairs(db):
    files = [list(pair) for pair in LETTER["files"]]
    mid = register(db, **dict(LETTER, files=files))
    assert register(db, **dict(LETTER, files=files)) == mid
    assert register(db, **LETTER) == mid
    files[1][1] = b"changed"
    with pytest.raises(RetryConflict):
        register(db, **dict(LETTER, files=files))


def test_rollback(db):
    db.execute("ALTER TABLE mail_file ADD CHECK(content <> 'b'::bytea)")
    with pytest.raises(psycopg.errors.CheckViolation):
        register(db, **LETTER)
    for table in ["mail", "mail_file", "mailbox_entry", "external_mail"]:
        assert db.execute(f"SELECT * FROM {table}").fetchall() == []


def submit(web, **changes):
    url = web + "/messages/staff"
    payload = draft("visitor@example.test", mode="external", channel=CONFIG, **changes)
    assert simultaneous(url, payload, payload) == [200, 200]
    assert post(url, dict(payload, body="수정")) == 409
    return read(url, payload)["request_id"]


def sent_letter(job):
    return dict({k: job[k] for k in ("source", "account", "sender", "sender_address", "recipients",
                                     "cc", "title", "body", "files")},
                folder="Sent", uid="42", original_id=job["message_id"], sent=True, sent_at=NOW)


@pytest.mark.parametrize("first", [True, False])
def test_delivery(external, web, db, first, kit_estimate):
    url = web + "/messages/staff"
    parent = register(db, **LETTER)
    key = submit(web, reply_to=parent, cc="team@example.test")
    assert read(url + "/overview")["requests"][0]["state"] == "pending"
    with claim(*CHANNEL) as job:
        assert job["request_id"] == key and job["reply"]["original_id"] == "<test>"
        assert job["files"][1][1] == b"\2\3" and job["cc"] == ["team@example.test"]
        assert read(url + "/overview")["requests"][0]["state"] == "processing"
        with claim(*CHANNEL) as duplicate:
            assert not duplicate
        letter = sent_letter(job)
        if first:
            register(db, **letter)
        assert finish(key, 1, "success", result="접수") is None
        if not first:
            assert not any(m["sent"] for m in read(url))
        mid = register(db, **letter)
    assert mid == register(db, **letter) == register(db, **letter)
    assert len([m for m in read(url) if m["sent"]]) == 1
    m = read(f"{url}/{mid}", {})
    assert m["reply_to"] == parent and m["request_id"] == key and m["result"] == "접수"
    assert m["original_id"] == job["message_id"] and m["uid"] == "42"
    assert read(url + "/overview")["requests"][0]["mid"] == mid
    assert db.execute("SELECT count(*) FROM estimate_revision").fetchone() == (0,)
    assert read(web+"/messages/staff")[0]["source"] == "external"
    with pytest.raises(HTTPError) as error:
        urlopen(web + "/guest")
    assert error.value.code == 404


def test_failed_retry(external, web, db):
    url = web + "/messages/staff"
    key = submit(web)
    with claim(*CHANNEL) as old:
        finish(key, 1, "failed", result="거절")
    assert read(url + "/overview")["requests"][0]["can_retry"]
    with claim(*CHANNEL) as empty:
        assert not empty
    retry = dict(mode="external", channel=CONFIG, retry=key, attempt=1)
    assert simultaneous(url, retry, retry) == [200, 409]
    with claim(*CHANNEL) as job:
        assert job["attempt"] == 2 and job["message_id"] != old["message_id"]
        register(db, **sent_letter(old))
        assert read(url + "/overview")["requests"][0]["mid"] is None
        with pytest.raises(RetryConflict):
            finish(key, 1, "failed")
        finish(key, 2, "success")
    mid = register(db, **dict(sent_letter(job), uid="43"))
    with pytest.raises(RetryConflict):
        finish(key, 1, "success")
    assert read(url + "/overview")["requests"][0]["mid"] == mid
    assert post(url, retry) == 409
    assert db.execute("""SELECT action,attempt FROM business_history WHERE target_id=%s ORDER BY id""", (key,)).fetchall() == [
        ("send", 0), ("claim", 1), ("failed", 1), ("retry", 1), ("claim", 2), ("success", 2), ("auto_link", 2)]


@pytest.mark.parametrize("crash", [False, True])
def test_unknown(external, web, db, crash):
    url = web + "/messages/staff"
    key = submit(web)
    if crash:
        subprocess.run([sys.executable, "-c", """
import os
from mail_sync import claim
with claim('sample','staff-1') as job:
    assert job
    os._exit(0)
"""], check=True)
    else:
        with pytest.raises(TimeoutError):
            with claim(*CHANNEL) as job:
                register(db, **sent_letter(job))
                raise TimeoutError
    with claim(*CHANNEL) as empty:
        assert not empty
    assert read(url + "/overview")["requests"][0]["state"] == "unknown"
    assert post(url, dict(mode="external", channel=CONFIG, retry=key, attempt=1)) == 409
    finish(key, 1, "success")
    assert len(read(url)) == (0 if crash else 1)
    assert db.execute("SELECT actor_id,attempt FROM business_history WHERE action='recover'").fetchall() == [
        ("system:mail-sender", 1)]


@pytest.fixture
def disabled(monkeypatch):
    monkeypatch.setenv("MAIL_MODE", "off")
    monkeypatch.setenv("MAIL_DEMO", "1")


def test_off(disabled, web, db):
    mid = register(db, **LETTER)
    url = web + "/messages/staff"
    assert read(f"{url}/{mid}", {})["body"] == "본문"
    assert post(url, draft()) == 503
    assert post(web + "/messages/a@example.test", draft()) == 404
    db.execute("INSERT INTO customer(name) VALUES ('합성')")
    assert post(web + "/quotes", dict(id=mid, customer="합성")) == 204


def test_channel_and_address(external, web, db):
    url = web + "/messages/staff"
    payload = draft("Buyer@example.test", cc="Team@example.test", mode="external")
    assert post(url, dict(payload, channel=json.dumps(["sample", "other", "sales@example.test"]))) == 400
    assert post(url, draft()) == 400
    assert not read(url + "/overview")["requests"]
    read(url, dict(payload, channel=CONFIG))
    with claim(*CHANNEL) as job:
        assert job["recipients"] == ["Buyer@example.test"] and job["cc"] == ["Team@example.test"]


def test_file_limits_and_downgrade(db):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import DBAPIError

    with pytest.raises(ValueError):
        register(db, **dict(LETTER, files=[("../x", b"x")]))
    with pytest.raises(OverflowError):
        register(db, **dict(LETTER, files=[("x", bytes(10485761))]))
    mid = register(db, **LETTER)
    with pytest.raises(DBAPIError, match="업무 이력"):
        command.downgrade(Config("alembic.ini"), "0013")
    assert mid == register(db, **LETTER)


def test_upgrade_preserves_attachments(empty_database, migrate):
    from virtual_mail import PostgresMailbox as VirtualMailbox

    migrate("0013")
    with psycopg.connect(empty_database, autocommit=True) as db:
        box = VirtualMailbox(db, "visitor@example.test")
        # 0013에는 업무 이력 테이블이 없으므로 당시 구조에 직접 입력한다.
        mid, = db.execute("INSERT INTO mail(source,title) VALUES ('virtual','문의') RETURNING id").fetchone()
        db.execute("INSERT INTO mailbox_entry(mailbox,mid,sent) VALUES ('staff',%s,false),('visitor@example.test',%s,true)",
                   (mid, mid))
        db.execute("INSERT INTO mail_file(mid,filename,content) VALUES (%s,'설계.bin',%s)", (mid, b"\0\1"))
        db.execute("INSERT INTO customer(name) VALUES ('합성')")
        qid = db.execute("INSERT INTO quote(number,mid,customer_id) VALUES ('Q2601020001',%s,1) RETURNING id", (mid,)).fetchone()[0]
        db.execute("INSERT INTO estimate(quote_id,number) VALUES (%s,'E-2601020001')", (qid,))
        db.execute("INSERT INTO estimate_mail VALUES (1,%s,'메모')", (mid,))
        migrate()
        assert box.attachment(mid, 1)["content"] == b"\0\1"
        assert PostgresMailbox(db, "staff").messages()[0]["qid"] == qid
        assert db.execute("SELECT mid,note FROM estimate_mail").fetchone() == (mid, "메모")


def test_competing_workers(external, web, db):
    key = submit(web)

    def worker(_):
        with claim(*CHANNEL) as job:
            if job:
                finish(job["request_id"], job["attempt"], "success")
                return job["request_id"]

    with ThreadPoolExecutor(5) as pool:
        assert [k for k in pool.map(worker, range(5)) if k] == [key]


@pytest.mark.parametrize("field", ["recipients", "cc", "refs"])
@pytest.mark.parametrize("invalid", [
    "abc@example.test", b"bytes", None, {"key": "value"}, {"unordered"},
    [None], [" "], ["ok\nnext"], [42],
])
def test_invalid_lists(db, field, invalid):
    with pytest.raises(ValueError, match=field):
        register(db, **dict(LETTER, **{field: invalid}))
    assert db.execute("SELECT count(*) FROM mail").fetchone() == (0,)


def test_invalid_address_and_valid_tuple(db):
    for field in ("cc", "recipients"):
        for invalid in ("not an address", "buyer", "buyer@.", "x..y@example.test"):
            with pytest.raises(ValueError, match=field):
                register(db, **dict(LETTER, **{field: ["buyer@example.test", invalid]}))
    mid = register(db, **dict(LETTER, recipients=("O'Neil@example.test",), cc=(), refs=("<test>",)))
    item = PostgresMailbox(db, "staff").detail(mid)
    assert item["recipients"] == ["O'Neil@example.test"] and item["cc"] == [] and item["refs"] == ["<test>"]


def test_external_reply_bound_to_original(external, web, db, quote):
    from virtual_mail import PostgresMailbox as VirtualMailbox

    url = web + "/messages/staff"
    virtual = VirtualMailbox(db, "buyer@example.test").send(draft())
    other = register(db, **dict(LETTER, account="other"))
    provider = register(db, **dict(LETTER, source="other"))
    for mid in (1, virtual, other, provider):
        assert not read(f"{url}/{mid}", {})["can_reply"]
        assert post(url, draft("buyer@example.test", reply_to=mid, mode="external", channel=CONFIG)) == 403
    assert not read(url + "/overview")["requests"]
    own = register(db, **LETTER)
    assert read(f"{url}/{own}", {})["can_reply"]
    submit(web, reply_to=own)


def test_virtual_reply_blocks_external(web, db, quote):
    url = web + "/messages/staff"
    mid = register(db, **LETTER)
    assert not read(f"{url}/{mid}", {})["can_reply"]
    assert post(url, draft("buyer@example.test", reply_to=mid)) == 403
    assert not any(m["sent"] for m in read(url))
    assert read(url + "/1", {})["can_reply"]
    assert post(url, draft("buyer@example.test", reply_to=1)) == 200


def test_old_mismatched_dispatch_is_not_sent(external, web, db):
    other = register(db, **dict(LETTER, account="other"))
    key = submit(web)
    db.execute("UPDATE mail_dispatch SET parent=%s WHERE request_id=%s", (other, key))
    with claim(*CHANNEL) as job:
        assert job is None
    url = web + "/messages/staff"
    item = read(url + "/overview")["requests"][0]
    assert item["state"] == "failed" and not item["can_retry"]
    assert post(url, dict(mode="external", channel=CONFIG, retry=key, attempt=item["attempt"])) == 409


@pytest.mark.parametrize("reply", [False, True])
def test_acceptance_without_uid(external, web, db, quote, reply):
    url = web + "/messages/staff"
    parent = register(db, **LETTER)
    eid = app.estimates.draft_from_items(db, quote, record=app.record)
    stale = draft("visitor@example.test", mode="external", channel=CONFIG, estimate_id=eid)
    assert app.create_app().test_client().post("/messages/staff", json=stale).status_code == 409
    assert db.execute("SELECT count(*) FROM mail_dispatch").fetchone() == (0,)
    key = submit(web, estimate_id=eid, **({"reply_to": parent} if reply else {}))
    with claim(*CHANNEL) as job:
        assert finish(key, 1, "success") is None
    assert db.execute("SELECT count(*) FROM external_mail WHERE sent").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM mail_file WHERE mid<>%s", (parent,)).fetchone() == (0,)
    assert not any(m["sent"] for m in read(url))
    request, = read(url + "/overview")["requests"]
    assert request["state"] == "success" and request["mid"] is None
    assert request["requester"] == "staff" and request["estimate_id"] == eid
    assert "payload" not in request and "body" not in request
    assert job["message_id"] not in ("<test>", "<prior>", "<first>")
    mid = register(db, **sent_letter(job))
    assert register(db, **sent_letter(job)) == mid
    item = read(f"{url}/{mid}", {})
    assert item["request_id"] == key and item["reply_to"] == (parent if reply else None)
    assert db.execute("SELECT content FROM mail_file WHERE mid=%s ORDER BY id", (mid,)).fetchall() == [
        (b"\0\1",), (b"\2\3",)]
    assert db.execute("SELECT mid,estimate_id FROM mail_dispatch").fetchall() == [(mid, eid)]
    assert db.execute("SELECT count(*) FROM estimate_revision").fetchone() == (0,)
    assert len([m for m in read(url) if m["sent"]]) == 1


def test_racing_collection_and_result(external, web, db):
    from threading import Barrier

    parent = register(db, **LETTER)
    db.execute("INSERT INTO customer(name) VALUES ('합성')")
    qid = app.create_quote(db, parent, 1)
    key = submit(web, reply_to=parent)
    ready = Barrier(4)

    def worker(i):
        with connect() as conn:
            ready.wait(timeout=5)
            if i == 0:
                return finish(key, 1, "success")
            return register(conn, **sent_letter(job))

    with claim(*CHANNEL) as job, ThreadPoolExecutor(4) as pool:
        assert db.execute("SELECT message_id FROM dispatch_key WHERE request_id=%s AND attempt=1",
                          (key,)).fetchone() == (job["message_id"],)
        _, a, b, c = pool.map(worker, range(4))
    assert a == b == c
    assert db.execute("SELECT action FROM business_history WHERE target_id=%s ORDER BY action", (key,)).fetchall() == [
        ("auto_link",), ("claim",), ("reply",), ("success",)]
    assert db.execute("SELECT count(*) FROM business_history WHERE action='collect'").fetchone() == (2,)
    assert db.execute("SELECT state,mid,quote_id FROM mail_dispatch").fetchall() == [("success", a, qid)]
    assert db.execute("SELECT id FROM mail WHERE reply_to=%s", (parent,)).fetchall() == [(a,)]


def test_unknown_then_collected(external, web, db):
    key = submit(web)
    with claim(*CHANNEL) as job:
        finish(key, 1, "unknown")
    mid = register(db, **sent_letter(job))
    assert db.execute("SELECT state,mid FROM mail_dispatch").fetchone() == ("unknown", mid)
    with claim(*CHANNEL) as empty:
        assert not empty
    finish(key, 1, "success")
    assert db.execute("SELECT state,mid FROM mail_dispatch").fetchone() == ("success", mid)


@pytest.mark.parametrize("change", [
    dict(source="other"), dict(account="other"), dict(sent=False), dict(original_id=None),
    dict(original_id="<direct@example.test>"), dict(original_id="<test>"),
    dict(sender_address="other@example.test"), dict(recipients=["other@example.test"]),
    dict(cc=["other@example.test"]), dict(title="수정"), dict(body="수정"), dict(files=[]),
    dict(in_reply_to="<other@example.test>"),
])
def test_no_guess_or_loss(external, web, db, change):
    parent = register(db, **LETTER)
    key = submit(web, reply_to=parent)
    with claim(*CHANNEL) as job:
        finish(key, 1, "success")
    mid = register(db, **dict(sent_letter(job), **change))
    item = PostgresMailbox(db, "staff").detail(mid)
    assert item["request_id"] is None and item["reply_to"] is None
    assert db.execute("SELECT mid FROM mail_dispatch").fetchone() == (None,)


def test_concurrent_uid_collision(external, web, db):
    key = submit(web)
    with claim(*CHANNEL) as job:
        finish(key, 1, "success")

    def collect(uid):
        with connect() as conn:
            return register(conn, **dict(sent_letter(job), uid=uid))

    with ThreadPoolExecutor(2) as pool:
        left, right = pool.map(collect, ("7", "8"))
    assert left != right
    assert db.execute("SELECT mid FROM mail_dispatch").fetchone() == (None,)
    assert len(read(web + "/messages/staff")) == 2


def test_collision_and_manual_confirmation(external, web, db):
    url = web + "/messages/staff"
    parent = register(db, **LETTER)
    key = submit(web, reply_to=parent)
    with claim(*CHANNEL) as job:
        finish(key, 1, "unknown")
    letter = sent_letter(job)
    first = register(db, **letter, uidvalidity="12")
    second = register(db, **letter, uidvalidity="13")
    assert first != second
    assert db.execute("SELECT mid FROM mail_dispatch").fetchone() == (None,)
    assert db.execute("SELECT id FROM mail WHERE reply_to IS NOT NULL").fetchall() == []
    link = dict(mode="external", channel=CONFIG, link=key, attempt=1, mid=second)
    assert post(url, link) == 200
    assert post(url, dict(link, mid=first)) == 409
    register(db, **letter, uidvalidity="12")
    finish(key, 1, "success")
    assert db.execute("SELECT state,mid FROM mail_dispatch").fetchone() == ("success", second)
    assert db.execute("SELECT id FROM mail WHERE reply_to=%s", (parent,)).fetchall() == [(second,)]
    assert db.execute("""SELECT action,related_id,actor_id FROM business_history
                         WHERE target_id=%s AND related_id IS NOT NULL ORDER BY id""", (key,)).fetchall() == [
        ("reply", parent, "standalone"), ("auto_link", first, "system:mail-collector"),
        ("auto_unlink", first, "system:mail-collector"), ("manual_link", second, "standalone")]


def test_manual_permissions_and_race(external, web, db):
    url = web + "/messages/staff"
    keys = []
    for _ in range(2):
        key = submit(web)
        keys.append(key)
        with claim(*CHANNEL) as job:
            finish(key, 1, "success")
    letter = dict(sent_letter(job), original_id=None)
    link = dict(mode="external", channel=CONFIG, link=key, attempt=1)
    for change in [dict(account="other"), dict(source="other"), dict(sent=False, folder="Inbox")]:
        mid = register(db, **dict(letter, **change))
        assert post(url, dict(link, mid=mid)) == 403
    mid = register(db, **letter)
    link["mid"] = mid
    assert post(web + "/messages/guest@example.test", link) == 404
    assert post(url, dict(link, attempt=2)) == 409
    db.execute("DELETE FROM mailbox_entry WHERE mid=%s", (mid,))
    assert post(url, link) == 403
    mid = register(db, **dict(letter, uid="43"))
    assert simultaneous(url, *(dict(link, mid=mid, link=k) for k in keys)) == [200, 409]
    assert db.execute("SELECT mid FROM mail_dispatch WHERE mid IS NOT NULL").fetchall() == [(mid,)]
    other, = db.execute("SELECT request_id::text FROM mail_dispatch WHERE mid IS NULL").fetchone()
    assert_link_conflict(url, dict(link, mid=mid, link=other), "이미 연결된 원본")


def test_matching_error_isolated(external, web, db):
    key = submit(web)
    with claim(*CHANNEL) as job:
        finish(key, 1, "success")
    db.execute("ALTER TABLE mail_dispatch ADD CONSTRAINT reject_match CHECK(mid IS NULL)")
    mid = register(db, **sent_letter(job))
    assert register(db, **LETTER) != mid
    db.execute("ALTER TABLE mail_dispatch DROP CONSTRAINT reject_match")
    assert register(db, **sent_letter(job)) == mid
    assert db.execute("SELECT mid FROM mail_dispatch").fetchone() == (mid,)


def test_upgrade_legacy_dispatch(empty_database, migrate):
    migrate("0016")
    with psycopg.connect(empty_database, autocommit=True) as db:
        # 이전 판의 네 문자열 키와 접수 시 생성한 원본을 그대로 구성한다.
        db.execute("""INSERT INTO mail(source,message_id,sender,title,body) VALUES
                      ('external','["sample","staff-1","Inbox","1"]','합성','문의','문의')""")
        parent = 1
        db.execute("""INSERT INTO external_mail(source,account,folder,uid,mid,collected,sent)
                      VALUES ('sample','staff-1','Inbox','1',1,true,false)""")
        db.execute("INSERT INTO mailbox_entry(mailbox,mid,sent) VALUES('staff',1,false)")
        db.execute("INSERT INTO customer(name) VALUES ('합성')")
        qid, = db.execute("INSERT INTO quote(mid,customer_id,number) VALUES(1,1,'Q1') RETURNING id").fetchone()
        eid, = db.execute("INSERT INTO estimate(quote_id,number) VALUES(1,'E1') RETURNING id").fetchone()
        db.execute("INSERT INTO estimate_mail(estimate_id,mid) VALUES(1,1)")
        letter = dict(LETTER, sent=True, folder="Sent", uid="7", sender_address="sales@example.test",
                      recipients=["buyer@example.test"], original_id=None)
        mid = db.execute("""INSERT INTO mail(source,message_id,sender,sender_address,recipients,cc,title,body,reply_to)
                            VALUES ('external','["sample","staff-1","Sent","7"]','합성','sales@example.test',
                                    '{buyer@example.test}','{team@example.test}','등록','본문',1) RETURNING id""").fetchone()[0]
        db.execute("""INSERT INTO external_mail(source,account,folder,uid,mid,collected,sent)
                      VALUES ('sample','staff-1','Sent','7',2,false,true)""")
        db.execute("INSERT INTO mailbox_entry(mailbox,mid,sent) VALUES('staff',2,true)")
        db.execute("INSERT INTO mail_file(mid,filename,content) VALUES(2,'도면.txt','a'),(2,'도면.txt','b')")
        db.execute("INSERT INTO estimate_mail VALUES (%s,%s,'보존')", (eid, mid))
        key = draft()["key"]
        db.execute("""INSERT INTO mail_dispatch(request_id,source,account,payload,parent,state,attempt,result,mid)
                      VALUES(%s,'sample','staff-1','{}',%s,'success',2,'기존 접수',%s)""", (key, parent, mid))
        db.execute("""INSERT INTO mail_dispatch(request_id,source,account,payload,state,attempt,result)
                      VALUES(gen_random_uuid(),'sample','staff-1','{}','failed',1,'거절')""")
        before = db.execute("SELECT * FROM mail_dispatch ORDER BY request_id").fetchall()
        migrate()
        assert db.execute("""SELECT request_id,source,account,payload,parent,state,attempt,updated,result,mid
                             FROM mail_dispatch ORDER BY request_id""").fetchall() == before
        assert db.execute("SELECT quote_id FROM mail_dispatch WHERE mid=%s", (mid,)).fetchone() == (qid,)
        assert not db.execute("SELECT 1 FROM business_history").fetchall()
        for _ in range(2):
            assert register(db, **dict(letter, original_id="<legacy>")) == mid
        assert db.execute("SELECT target_kind,target_id,action,actor_id FROM business_history").fetchall() == [
            ("mail", str(mid), "collect", "system:mail-collector")]
        assert db.execute("SELECT note FROM estimate_mail WHERE mid=%s", (mid,)).fetchone() == ("보존",)
        assert db.execute("SELECT content FROM mail_file WHERE mid=%s ORDER BY id", (mid,)).fetchall() == [
            (b"a",), (b"b",)]
        item = PostgresMailbox(db, "staff").detail(mid)
        assert item["request_id"] == key and item["reply_to"] == parent and item["original_id"] == "<legacy>"


def assert_link_conflict(url, payload, reason):
    with pytest.raises(HTTPError) as error:
        read(url, payload)
    assert error.value.code == 409
    assert reason in json.load(error.value)["message"]


def test_manual_cannot_reuse_earlier_attempt_or_own_parent(external, web, db):
    url = web + "/messages/staff"
    parent = register(db, **dict(LETTER, sent=True, folder="Sent"))
    key = submit(web, reply_to=parent)
    with claim(*CHANNEL) as first:
        finish(key, 1, "failed")
    assert post(url, dict(mode="external", channel=CONFIG, retry=key, attempt=1)) == 200
    with claim(*CHANNEL):
        finish(key, 2, "success")
    old_mid = register(db, **sent_letter(first))
    link = dict(mode="external", channel=CONFIG, link=key, attempt=2)
    assert_link_conflict(url, dict(link, mid=old_mid), "다른 발송 시도")
    assert_link_conflict(url, dict(link, mid=old_mid, attempt=1), "요청 상태")
    assert post(url, dict(link, mid=parent)) == 409
    assert db.execute("SELECT mid FROM mail_dispatch").fetchone() == (None,)


def test_work_is_part_of_dispatch_identity(external, web, db, quote):
    url = web + "/messages/staff"
    payload = draft("visitor@example.test", mode="external", channel=CONFIG)
    assert post(url, dict(payload, quote_id=quote)) == 200
    assert post(url, payload) == 409
    assert post(url, dict(payload, key=draft()["key"], estimate_id=999)) == 404


def test_completed_estimate_requires_manual_send_record(external, web, db, quote):
    from test_estimate import finish_reanalysis, change, priced, save, status

    eid = app.estimates.draft_from_items(db, quote, record=app.record)
    save(db, priced())
    finish_reanalysis(db)
    change(db, "complete")
    key = submit(web, estimate_id=eid)
    with claim(*CHANNEL) as job:
        finish(key, 1, "success")
    register(db, **sent_letter(job))
    assert status(db) == "발행 완료"
    change(db, "send")
    assert status(db) == "발송 완료"


def test_order_reference_is_read_only(external, web, db, quote):
    from test_order import model, new_order

    with db.transaction():
        oid = app.create_order(db, new_order(model("합성 보드")))
    key = submit(web, order_id=oid)
    with claim(*CHANNEL) as job:
        finish(key, 1, "success")
    mid = register(db, **sent_letter(job))
    item, = read(web + "/messages/staff/overview")["requests"]
    assert item["order_id"] == oid and item["mid"] == mid
    assert db.execute("SELECT status FROM order_model WHERE order_id=%s", (oid,)).fetchall() == [("대기",)]
    assert not db.execute("SELECT 1 FROM order_mail").fetchone()


def test_staff_can_compare_without_linking_or_copying_payload(external, web, db):
    url = web + "/messages/staff"
    key = submit(web)
    with claim(*CHANNEL) as job:
        finish(key, 1, "unknown")
    letter = dict(sent_letter(job), original_id=None, files=[("수정.txt", b"changed")], body="변환")
    mid = register(db, **letter)
    compare = dict(mode="external", channel=CONFIG, compare=key, attempt=1, mid=mid)
    assert read(url, compare) == {"different": ["본문", "첨부"]}
    assert db.execute("SELECT state,mid FROM mail_dispatch").fetchone() == ("unknown", None)
    other = register(db, **dict(letter, account="other"))
    assert post(url, dict(compare, mid=other)) == 403
    assert post(url, dict(compare, attempt=2)) == 409


def test_manual_link_rejects_reply_cycle(external, web, db):
    url = web + "/messages/staff"
    first = register(db, **dict(LETTER, sent=True, folder="Sent"))
    key = submit(web, reply_to=first)
    with claim(*CHANNEL) as job:
        finish(key, 1, "success")
    second = register(db, **sent_letter(job))
    key = submit(web, reply_to=second)
    with claim(*CHANNEL):
        finish(key, 1, "success")
    assert_link_conflict(url, dict(mode="external", channel=CONFIG, link=key, attempt=1, mid=first), "순환")
    assert db.execute("SELECT reply_to FROM mail ORDER BY id").fetchall() == [(None,), (first,)]


@pytest.mark.parametrize("collect_first", [True, False])
def test_failed_result_and_conflicting_originals(external, web, db, collect_first):
    parent = register(db, **LETTER)
    key = submit(web, reply_to=parent)
    with claim(*CHANNEL) as job:
        if collect_first:
            register(db, **sent_letter(job))
        finish(key, 1, "failed")
    mid = register(db, **sent_letter(job))
    url = web + "/messages/staff"
    item, = read(url + "/overview")["requests"]
    assert item["state"] == "failed" and item["mid"] == mid and not item["can_retry"]
    assert post(url, dict(mode="external", channel=CONFIG, retry=key, attempt=1)) == 409
    register(db, **dict(sent_letter(job), uid="43"))
    assert db.execute("SELECT state,mid FROM mail_dispatch").fetchone() == ("failed", None)
    assert db.execute("SELECT id FROM mail WHERE reply_to IS NOT NULL").fetchall() == []
    item, = read(url + "/overview")["requests"]
    assert not item["can_retry"]
    assert post(url, dict(mode="external", channel=CONFIG, retry=key, attempt=1)) == 409
    with claim(*CHANNEL) as empty:
        assert empty is None


def test_only_current_sent_candidates_block_retry(external, web, db):
    url = web + "/messages/staff"
    key = submit(web)
    with claim(*CHANNEL) as job:
        finish(key, 1, "failed")
    for change in [dict(sent=False), dict(source="other"), dict(account="other"), dict(original_id=None, uid="9")]:
        register(db, **dict(sent_letter(job), **change))
    assert read(url + "/overview")["requests"][0]["can_retry"]
    register(db, **dict(sent_letter(job), uid="10", body="서비스 변환"))
    item, = read(url + "/overview")["requests"]
    assert item["mid"] is None and not item["can_retry"]
    assert post(url, dict(mode="external", channel=CONFIG, retry=key, attempt=1)) == 409


def test_sent_candidate_between_retry_and_claim(external, web, db):
    url = web + "/messages/staff"
    key = submit(web)
    with claim(*CHANNEL) as job:
        finish(key, 1, "failed", result="거절")
    assert post(url, dict(mode="external", channel=CONFIG, retry=key, attempt=1)) == 200
    register(db, **dict(sent_letter(job), body="서비스 변환"))
    with claim(*CHANNEL) as empty:
        assert empty is None
    item, = read(url + "/overview")["requests"]
    assert (item["state"], item["attempt"], item["can_retry"]) == ("failed", 1, False)
    assert db.execute("SELECT actor_id,attempt FROM business_history WHERE action='blocked'").fetchall() == [
        ("system:mail-collector", 1)]


def test_deleted_parent_prevents_manual_link(external, web, db):
    url = web + "/messages/staff"
    parent = register(db, **LETTER)
    key = submit(web, reply_to=parent)
    with claim(*CHANNEL) as job:
        finish(key, 1, "success")
    mid = register(db, **dict(sent_letter(job), original_id=None))
    assert app.delete_record(db, "mail", parent, 0)[0] == 200
    item, = read(url + "/overview")["requests"]
    assert not item["can_link"]
    assert post(url, dict(mode="external", channel=CONFIG, link=key, attempt=1, mid=mid)) == 404


def test_competing_manual_replies_cannot_form_cycle(external, web, db):
    url = web + "/messages/staff"
    a, b = (register(db, **dict(LETTER, uid=uid, sent=True, folder="Sent")) for uid in ("1", "2"))
    links = []
    for parent, mid in [(a, b), (b, a)]:
        key = submit(web, reply_to=parent)
        with claim(*CHANNEL):
            finish(key, 1, "success")
        links.append(dict(mode="external", channel=CONFIG, link=key, attempt=1, mid=mid))
    assert simultaneous(url, *links) == [200, 409]
    assert db.execute("SELECT count(reply_to) FROM mail").fetchone() == (1,)


def test_recent_requests_and_on_demand_history(external, web, db):
    url = web + "/messages/staff"
    key = submit(web)
    db.execute("""INSERT INTO mail_dispatch(request_id, source, account, payload, state, updated)
                  SELECT gen_random_uuid(),source,account,payload,'success',updated - i * interval '1 hour'
                  FROM mail_dispatch CROSS JOIN generate_series(1,30) i""")
    overview = read(url + "/overview")
    assert len(overview["requests"]) == 25 and overview["more_requests"]
    assert overview["requests"][0]["request_id"] == key
    assert read(url + "/requests") == {"requests": overview["requests"], "more_requests": True}
    progress = read(url + "/progress")
    assert progress == [[r["request_id"], r["version"], r["retry_blocked"]] for r in overview["requests"]]
    history = read(url + "/history")
    assert not history["more_requests"] and len(history["requests"]) == 31
    with claim(*CHANNEL):
        finish(key, 1, "success")
    assert read(url + "/requests")["requests"][0]["state"] == "success"
    assert read(url + "/progress") != progress
    for endpoint in ("requests", "history", "progress"):
        with pytest.raises(HTTPError) as error:
            read(web + "/messages/guest@example.test/" + endpoint)
        assert error.value.code == 404
