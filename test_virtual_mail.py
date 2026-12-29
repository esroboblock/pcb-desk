import base64
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config

import app
from test_transactions import post, simultaneous
from virtual_mail import MAX_BYTES, STAFF, PostgresMailbox


pytestmark = pytest.mark.module


def draft(to=STAFF, **changes):
    return dict({"name": "합성", "to": to, "title": "문의", "body": "원문", "key": str(uuid4()),
                 "files": [{"filename": "설계.bin", "data": "AAE="},
                           {"filename": "설계.bin", "data": "AgM="}]}, **changes)


def read(url, data=None):
    req = Request(url, data=None if data is None else json.dumps(data).encode(), headers={"X-Quote-Identity": "unified-v1"})
    with urlopen(req, timeout=5) as res:
        return json.load(res)


@pytest.fixture(autouse=True)
def default_disabled(monkeypatch):
    monkeypatch.delenv("MAIL_DEMO", raising=False)


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("MAIL_DEMO", "1")


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_empty_mailbox(enabled, web):
    for path, body in (("", None), ("", b"{}"), ("/bodies", None), ("/1", b"{}"),
                       ("/1/2", None), ("/1/2/view", None)):
        with pytest.raises(HTTPError) as caught:
            urlopen(web + "/messages/" + path, data=body, timeout=5)
        with caught.value as error:
            assert error.code == 400
            assert error.headers["Content-Type"] == "application/json"
            assert json.load(error) == {"message": "이름과 주소, 제목, 첨부파일을 확인하세요."}


def test_upgrade(empty_database, migrate):
    migrate("0003")
    with psycopg.connect(empty_database, autocommit=True) as db:
        db.execute("INSERT INTO customer(name) VALUES ('등록 회사')")
        db.execute("INSERT INTO mail(sender_company_id,body,time) VALUES (1,'원문','어제')")
        db.execute("INSERT INTO quote(mid,customer_id,number) VALUES(1,1,'Q2612230001')")
        migrate()
        box = PostgresMailbox(db, "staff")
        assert box.messages()[0]["qid"] == 1
        row = box.detail(1)
        assert row["body"] == "원문" and row["time"] == "어제"
        assert row["sender_address"] is row["sent_at"] is row["received_at"] is None


def test_delivery(enabled, web, db):
    staff = web + "/messages/staff"
    guest = web + "/messages/a@example.test"
    payload = draft(cc="b@example.test")
    assert simultaneous(guest, payload, payload) == [200, 200]
    mid = read(guest, payload)
    assert len(read(guest)) == len(read(staff)) == 1
    assert read(guest)[0]["sent"] and not read(staff)[0]["is_read"]
    assert "qid" not in read(guest)[0]
    message = read(staff + f"/{mid}", {})
    assert read(staff)[0]["is_read"]
    assert not read(web + "/messages/b@example.test")[0]["is_read"]
    assert message["sender_address"] == "a@example.test" and message["cc"] == ["b@example.test"]
    assert [f["filename"] for f in message["files"]] == ["설계.bin"] * 2
    for f, content in zip(message["files"], [b"\0\1", b"\2\3"]):
        path = f"/{mid}/{f['id']}"
        for mailbox in (staff, guest):
            with urlopen(mailbox + path) as res:
                assert res.read() == content
        # 자기 메일함의 첨부는 종류 때문에 거부하고, 다른 메일함의 첨부는 있는지도 알리지 않는다.
        for url, code in ((guest + path + "/view", 403), (web + "/messages/c@example.test" + path, 404),
                          (web + "/messages/c@example.test" + path + "/view", 404)):
            with pytest.raises(HTTPError) as denied:
                urlopen(url)
            assert denied.value.code == code
    reply = read(staff, draft("a@example.test", reply_to=mid))
    assert read(guest + f"/{reply}", {})["reply_to"] == mid
    assert read(guest + f"/{mid}", {})["replies"] == [{"id": reply}]
    assert post(web + "/messages/c@example.test", draft(reply_to=mid)) == 404
    db.execute("INSERT INTO customer(name) VALUES ('거래처')")
    register = {"id": mid, "customer": "거래처"}
    assert simultaneous(web + "/quotes", register, register) == [204, 204]
    assert post(web + "/quotes", dict(register, id=reply)) == 400
    assert db.execute("SELECT mid,customer_id FROM quote").fetchall() == [(mid, 1)]
    assert read(staff)[1]["sender_company_id"] is None
    assert "body" not in read(web + "/data")[0]


def test_request_removal_keeps_mail(enabled, web, db, quote, kit_estimate):
    guest = web + "/messages/a@example.test"
    mids = [read(guest, draft()) for _ in range(2)]
    assert app.delete_record(db, "mail", 1, 0)[0] == 409
    assert db.execute("SELECT mid,canceled FROM quote").fetchall() == [(1, False)]
    assert read(web + "/data")[-1]["status"] == "견적 대기"
    assert len(read(guest + f"/{mids[0]}", {})["files"]) == 2
    assert app.delete_record(db, "estimates", kit_estimate, 2)[0] == 409
    assert app.delete_record(db, "quotes", quote, 2)[0] == 409
    assert len(read(guest)) == 2


def test_upgrade_drops_supplements(empty_database, migrate):
    """보완 메일을 잇던 DB를 올려도 메일, 견적요청, 견적서는 그대로이고 그 메일을 다시 쓸 수 있다."""
    migrate("0011")
    with psycopg.connect(empty_database, autocommit=True) as db:
        db.execute("INSERT INTO customer(name) VALUES ('등록 회사')")
        db.execute("INSERT INTO mail(sender,title,body) SELECT '담당자','메일 '||n,'원문' FROM generate_series(1,4) n")
        db.execute("INSERT INTO quote(mid,customer_id,number) VALUES(1,1,'Q2601020001')")
        db.execute("INSERT INTO quote_extra VALUES (2,1),(3,1),(4,1)")
        db.execute("INSERT INTO estimate(quote_id,number,sheet) VALUES(1,'E-2601020001','{\"head\":{},\"rows\":[]}')")
        db.execute("INSERT INTO estimate_mail(estimate_id,mid,note) VALUES (1,2,'도면')")
        tables = ("mail", "mailbox_entry", "quote", "estimate")
        kept = lambda: [db.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall() for table in tables]
        before = kept()
        migrate("0035")
        # 견적요청에는 취소 사유와 담당자, 검토 버전, 견적서에는 견적요청에서 분석한 제품의 빈 칸만 더해진다.
        before[2] = [(*quote, "", None, 1) for quote in before[2]]
        before[3] = [(*estimate, []) for estimate in before[3]]
        assert kept() == before
        migrate()
        assert db.execute("SELECT * FROM estimate_mail ORDER BY mid").fetchall() == [(1, 1, ""), (1, 2, "도면")]
        assert db.execute("SELECT to_regclass('quote_extra')").fetchone() == (None,)
        assert [m["qid"] for m in PostgresMailbox(db, "staff").messages()] == [None, None, None, 1]
        # 견적서에 넣은 메일은 견적서가, 그렇지 않은 메일은 아무것도 붙잡지 않는다.
        assert app.delete_record(db, "mail", 2, 0)[1]["links"] == [{"kind": "estimates", "id": 1}]
        assert app.delete_record(db, "mail", 3, 0) == (200, {})
        assert app.create_quote(db, 4, 1) == 2
        command.downgrade(Config("alembic.ini"), "0011")
        assert db.execute("SELECT * FROM quote_extra").fetchall() == []
        migrate()


def test_oversize_rollback(enabled, db, web):
    payload = draft()
    payload["files"][1]["data"] = base64.b64encode(bytes(MAX_BYTES)).decode()
    assert post(web + "/messages/a@example.test", payload) == 413
    for table in ("mail", "mailbox_entry", "mail_file"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_disabled(db, web):
    box = PostgresMailbox(db, "a@example.test")
    box.send(draft())
    path = web + "/messages/a@example.test"
    for url in (web + "/guest", path, path + "/1/1", web + "/messages/", web + "/messages//bodies"):
        with pytest.raises(HTTPError) as denied:
            urlopen(url)
        assert denied.value.code == 404
    assert post(path, draft()) == post(path + "/1", {}) == 404
    assert post(web + "/messages/", {}) == 404
    assert b'./guest' not in urlopen(web + "/").read()
    db.execute("DELETE FROM mailbox_entry WHERE mailbox='staff'")
    assert read(web + "/data") == read(web + "/messages/staff") == []
    assert post(web + "/messages/staff/1", {}) == 404


def test_staff_only_removes_its_copy(enabled, db, web):
    guest = web + "/messages/a@example.test"
    mid = read(guest, draft())
    reply = read(web + "/messages/staff", draft("a@example.test", reply_to=mid))
    assert app.delete_record(db, "mail", mid, 0)[0] == 200
    assert post(web + f"/messages/staff/{mid}", {}) == 404
    assert read(web + f"/messages/staff/{reply}", {})["reply_to"] is None
    assert read(guest + f"/{reply}", {})["reply_to"] == mid
    assert len(read(guest + f"/{mid}", {})["files"]) == 2
    assert app.delete_record(db, "mail", reply, 0)[0] == 404


def test_staff_sends_without_guest_screen(web, db):
    mid = read(web + "/messages/staff", draft("visitor@example.test"))
    assert read(web + "/data") == []
    message = PostgresMailbox(db, "visitor@example.test").detail(mid)
    assert message["sender_address"] == STAFF and not message["sent"]
    assert post(web + f"/messages/visitor@example.test/{mid}", {}) == 404


def test_changed_retry_conflicts(enabled, web, db):
    url = web + "/messages/a@example.test"
    first = draft()
    mid = read(url, first)
    a, b = first["files"]
    changes = [
        {"name": "다른 이름"}, {"title": "수정"}, {"body": "수정"}, {"cc": "b@example.test"},
        {"reply_to": mid}, {"files": [b, a]}, {"files": [a]}, {"files": [a, b, a]},
        {"files": [dict(a, filename="수정.bin"), b]}, {"files": [dict(a, data="AwQ="), b]},
    ]
    for change in changes:
        assert post(url, dict(first, **change)) == 409, change
    assert read(url, first) == mid
    assert db.execute("SELECT count(*) FROM mail_file").fetchone() == (2,)
    revised = dict(first, **changes[-1], key=str(uuid4()))
    assert read(url, revised) != mid
    staff = web + "/messages/staff"
    sent = draft("a@example.test")
    assert post(staff, sent) == 200
    assert post(staff, dict(sent, to="b@example.test")) == 409
    assert read(web + "/messages/b@example.test") == []


def test_bodies_are_read_apart_from_the_list(enabled, db, web):
    guest = web + "/messages/a@example.test"
    mid = read(guest, draft())
    db.execute("INSERT INTO mail(sender,title,body) VALUES ('다른 담당자','다른 메일','다른 본문')")
    for url in (web + "/messages/staff", guest):
        assert all("body" not in m for m in read(url))
    assert read(guest + "/bodies") == {str(mid): "원문"}
    assert read(web + "/messages/staff/bodies").items() >= {str(mid): "원문", str(mid + 1): "다른 본문"}.items()
    # 본문에서 찾는 것만으로는 읽은 것이 되지 않는다.
    assert not any(m["is_read"] for m in read(web + "/messages/staff"))
