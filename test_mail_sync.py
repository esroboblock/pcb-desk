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
    eid = app.create_estimate(db, {"quote": quote})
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
                folder="Sent", uid="42", original_id="<out>", sent=True, sent_at=NOW)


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
        mid = finish(key, 1, "success", folder="Sent", uid="42", result="접수")
    assert mid == register(db, **letter) == register(db, **letter)
    assert len([m for m in read(url) if m["sent"]]) == 1
    m = read(f"{url}/{mid}", {})
    assert m["reply_to"] == parent and m["request_id"] == key and m["result"] == "접수"
    assert m["original_id"] == "<out>" and m["uid"] == "42"
    assert read(url + "/overview")["requests"] == []
    assert db.execute("SELECT count(*) FROM estimate_revision").fetchone() == (0,)
    assert read(web+"/messages/staff")[0]["source"] == "external"
    with pytest.raises(HTTPError) as error:
        urlopen(web + "/guest")
    assert error.value.code == 404


def test_failed_retry(external, web, db):
    url = web + "/messages/staff"
    key = submit(web)
    with claim(*CHANNEL):
        finish(key, 1, "failed", result="거절")
    assert read(url + "/overview")["requests"][0]["can_retry"]
    with claim(*CHANNEL) as empty:
        assert not empty
    retry = dict(mode="external", channel=CONFIG, retry=key, attempt=1)
    assert simultaneous(url, retry, retry) == [200, 409]
    with claim(*CHANNEL) as job:
        assert job["attempt"] == 2
        with pytest.raises(RetryConflict):
            finish(key, 1, "failed")
        finish(key, 2, "success", folder="Sent", uid="42")
    assert post(url, retry) == 409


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
    finish(key, 1, "success", folder="Sent", uid="42")
    assert len(read(url)) == 1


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
    with pytest.raises(DBAPIError, match="발송 이력"):
        command.downgrade(Config("alembic.ini"), "0013")
    assert mid == register(db, **LETTER)


def test_upgrade_preserves_attachments(empty_database, migrate):
    from virtual_mail import PostgresMailbox as VirtualMailbox

    migrate("0013")
    with psycopg.connect(empty_database, autocommit=True) as db:
        box = VirtualMailbox(db, "visitor@example.test")
        mid = box.send(draft())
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
                finish(job["request_id"], job["attempt"], "success", folder="Sent", uid="42")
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
