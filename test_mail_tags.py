"""메일 태그의 이름과 사용 여부, 메일에 붙이고 떼는 규칙과 이력."""
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from functools import partial

import pytest
from alembic import command

import app
import history
import identity
from backend.mail import tags
from database import connect
from test_history import actions, reject
from test_migrations import CONFIG, legacy_quote_snapshot, shape
from test_permissions import client, snapshot
from test_transactions import simultaneous
from test_virtual_mail import draft

pytestmark = pytest.mark.module


@pytest.fixture
def send(db):
    """메일 권한으로 보내고 (상태, 본문이나 새 번호)를 돌려준다."""
    user = client("mail")

    def send(path, **data):
        answer = user.post(path, json=data)
        return answer.status_code, answer.json if answer.data else answer.headers.get("Tag-Id")
    return send


def shown(user=None):
    """조회 권한만 있는 사람이 직원 메일함에서 보는 태그와 메일마다 붙은 태그."""
    answer = (user or client()).get("/messages/staff/overview").json
    return [(tag["name"], tag["active"], tag["count"]) for tag in answer["tags"]], answer["mail_tags"]


def test_names(db, send):
    """앞의 '#'은 떼고, 대소문자와 띄어쓰기 개수만 다르면 같은 태그다. 사용하지 않는 태그의 이름도 다시 쓸 수 없다."""
    assert send("/tags", action="add", name=unicodedata.normalize("NFD", " ## 견적  Request "), description=" 단가를\r\n묻는 메일 ") == (204, "1")
    assert db.execute("SELECT name,description,active,version FROM tag").fetchall() == [("견적 Request", "단가를\n묻는 메일", True, 1)]
    for same in ("견적 request", "#견적\u3000 REQUEST", "＃견적 Request"):
        assert send("/tags", action="add", name=same, description="") == (409, {"message": "이미 있는 태그입니다: 견적 Request", "tag": 1})
    assert send("/tags", action="deactivate", tag=1, version=1)[0] == 204
    used = (409, {"message": "이미 있는 태그입니다: 견적 Request ('사용 안 함' 상태)", "tag": 1})
    assert send("/tags", action="add", name="견적 REQUEST", description="") == used
    second = int(send("/tags", action="add", name="가" * 30, description="나" * 300)[1])
    assert send("/tags", action="edit", tag=second, version=1, name="견적 REQUEST", description="") == used
    for name, why in ((" # ", "태그 이름을 적어 주세요."), ("가" * 31, "태그 이름은 30자까지 적을 수 있습니다."),
                      ("#긴\u200b급", "태그 이름에 보이지 않는 글자가 있습니다. 지우고 다시 적어 주세요.")):
        assert send("/tags", action="add", name=name, description="") == (400, {"message": why})
    assert send("/tags", action="add", name="긴급", description="가" * 301) == (400, {"message": "태그 설명은 300자까지 적을 수 있습니다."})
    for wrong in (dict(action="add", name=1, description=""), dict(action="add", name="긴급"), dict(action="remove", tag=1, version=1),
                  dict(action="edit", tag=True, version=1, name="긴급", description=""), dict(action="activate", tag=1, version="2")):
        assert send("/tags", **wrong)[0] == 400
    assert db.execute("SELECT count(*) FROM tag").fetchone() == (2,) and actions(db) == ["create", "deactivate", "create"]


def test_change(db, send):
    """화면이 읽은 뒤에 바뀌었으면 먼저 저장한 값을 지키고, 값이 같으면 버전도 이력도 그대로다."""
    assert simultaneous_tags(db, dict(action="add", name="Same", description=""), dict(action="add", name="SAME ", description="")) == [204, 409]
    tag, = db.execute("SELECT id FROM tag").fetchone()
    edit = partial(dict, action="edit", tag=tag, description="")
    assert simultaneous_tags(db, edit(version=1, name="먼저"), edit(version=1, name="나중")) == [204, 409]
    name, = db.execute("SELECT name FROM tag").fetchone()
    assert send("/tags", **edit(version=1, name="늦음")) == (409, {"message": "다른 화면에서 먼저 바꾼 태그입니다. 새로고침해 확인해 주세요."})
    for action, version in (("activate", 2), ("deactivate", 2), ("deactivate", 3), ("activate", 3)):
        assert send("/tags", action=action, tag=tag, version=version)[0] == 204
    assert send("/tags", **edit(version=4, name=f"#{name}"))[0] == 204
    assert send("/tags", action="deactivate", tag=tag, version=3)[0] == 409
    assert db.execute("SELECT active,version FROM tag").fetchone() == (True, 4)
    assert db.execute("SELECT area,target_kind,target_id,action,related_id,actor_id FROM business_history WHERE id>2 ORDER BY id").fetchall() == [
        ("mail", "tag", str(tag), action, None, "tester") for action in ("deactivate", "activate")]


def simultaneous_tags(db, *payloads):
    with ThreadPoolExecutor(len(payloads)) as pool:
        return sorted(answer.status_code for answer in pool.map(lambda data: app.create_app().test_client().post("/tags", json=data), payloads))


@pytest.fixture
def mails(monkeypatch, db, quote):
    """견적요청이 있는 메일 1, 아무것도 이어지지 않은 메일 2, 가상 고객과 주고받은 메일 3(받음)과 4(보냄), 태그 셋."""
    monkeypatch.setenv("MAIL_DEMO", "1")
    db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','문의')")
    user = app.create_app().test_client()
    assert user.post("/messages/a@example.test", json=draft()).json == 3
    assert user.post("/messages/staff", json=draft("a@example.test", reply_to=3)).json == 4
    for name in ("발주요청", "긴급", "납기문의"):
        assert user.post("/tags", json=dict(action="add", name=name, description="")).status_code == 204
    db.execute("DELETE FROM business_history")
    return user


def test_attach(db, mails, send):
    """받은 메일과 보낸 메일에 여러 개를 붙이고 뗀다. 업무는 바뀌지 않고, 이미 그 상태면 이력도 늘지 않는다."""
    app.estimates.draft_from_items(db, 1)
    business = lambda: {name: rows for name, rows in snapshot(db).items() if name not in ("mail_tag", "business_history", "sequences")}  # noqa: E731
    before = business()
    act = lambda action, mail, tag: send("/mail-tags", action=action, mail=mail, tag=tag)  # noqa: E731
    for step in (("add", 1, 1), ("add", 1, 2), ("add", 4, 1), ("add", 1, 1), ("remove", 1, 2), ("remove", 1, 2), ("remove", 1, 99), ("add", 1, 3)):
        assert act(*step)[0] == 204
    assert shown() == ([("긴급", True, 0), ("납기문의", True, 1), ("발주요청", True, 2)], {"1": [3, 1], "4": [1]})
    assert business() == before
    assert db.execute("SELECT area,target_kind,target_id,action,related_id FROM business_history ORDER BY id").fetchall() == [
        ("mail", "mail", mail, action, tag) for mail, action, tag in (("1", "tag_add", 1), ("1", "tag_add", 2), ("4", "tag_add", 1), ("1", "tag_remove", 2), ("1", "tag_add", 3))]
    # 사용하지 않는 태그는 뗄 수만 있다. 다시 사용해도 그 사이에 뗀 것은 돌아오지 않는다.
    assert send("/tags", action="deactivate", tag=1, version=1)[0] == 204
    assert act("add", 2, 1) == (409, {"message": "사용하지 않는 태그라 붙일 수 없습니다: 발주요청"})
    assert act("add", 4, 1)[0] == act("remove", 1, 1)[0] == 204
    assert send("/tags", action="activate", tag=1, version=2)[0] == 204
    assert shown()[1] == {"1": [3], "4": [1]}
    assert act("add", 2, 99) == (409, {"message": "없는 태그입니다. 새로고침해 확인해 주세요."})
    assert [act("add", *wrong)[0] for wrong in (("1", 1), (1, "1"), (99, 1))] == [400, 400, 409] and act("edit", 1, 1)[0] == 400
    # 가상 고객과 메일 목록에는 태그를 싣지 않는다.
    for path in ("/messages/a@example.test", "/messages/staff", "/data"):
        answer = mails.get(path)
        assert "발주요청" not in answer.text and not any(key.startswith("tag") for row in answer.json for key in row)


def test_together(db, mails, web):
    """같은 태그를 함께 붙여도 연결과 이력이 하나씩만 남는다. 고치기, 비활성화, 붙이기가 겹치면 먼저 한 것이 끝나기를 기다린다."""
    add = dict(action="add", mail=2, tag=1)
    assert simultaneous(web + "/mail-tags", *[add] * 4) == [204] * 4
    assert (db.execute("SELECT * FROM mail_tag").fetchall(), actions(db)) == ([(2, 1)], ["tag_add"])
    stop, attach = dict(action="deactivate", tag=2, version=1), dict(action="add", mail=2, tag=2)
    start = dict(action="activate", tag=2, version=2)
    edit = partial(dict, action="edit", tag=3, version=1, description="")
    for first, path, second, expected in ((partial(tags.change_tag, data=stop), "/mail-tags", attach, 409), (partial(tags.change_tag, data=start), "/mail-tags", attach, 204),
                                          (partial(tags.change_mail_tag, data={**attach, "mail": 1}), "/tags", {**stop, "version": 3}, 204),
                                          (partial(tags.change_tag, data=edit(name="먼저")), "/tags", edit(name="나중"), 409)):
        with connect() as holder, ThreadPoolExecutor(1) as pool:
            first(holder)
            waiting = pool.submit(lambda: mails.post(path, json=second).status_code)
            while not db.execute("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid)))", (holder.info.backend_pid,)).fetchone()[0]:
                assert not waiting.done()
            holder.commit()
            assert waiting.result() == expected
    assert db.execute("SELECT mail_id FROM mail_tag WHERE tag_id=2 ORDER BY 1").fetchall() == [(1,), (2,)]
    assert db.execute("SELECT name,version FROM tag WHERE id=3").fetchone() == ("먼저", 2)


def test_refused(db, mails):
    """이력을 저장하지 못하면 태그도 바뀌지 않는다. 다른 주체로 불러도 같은 규칙과 이력이다."""
    assert mails.post("/mail-tags", json=dict(action="add", mail=1, tag=1)).status_code == 204
    for action, path, data in (("create", "/tags", dict(action="add", name="새 태그", description="")), ("edit", "/tags", dict(action="edit", tag=1, version=1, name="바꿈", description="")),
                               ("deactivate", "/tags", dict(action="deactivate", tag=1, version=1)), ("tag_add", "/mail-tags", dict(action="add", mail=1, tag=2)),
                               ("tag_remove", "/mail-tags", dict(action="remove", mail=1, tag=1))):
        before = snapshot(db)
        reject(db, action)
        assert mails.post(path, json=data).status_code == 500
        db.execute("ALTER TABLE business_history DROP CONSTRAINT injected")
        assert {**snapshot(db), "sequences": 0} == {**before, "sequences": 0}
    tags.change_mail_tag(db, dict(action="add", mail=2, tag=1), record=partial(history.record, actor=identity.MAIL_COLLECTOR))
    assert db.execute("SELECT action,target_id,related_id,actor_kind,actor_id FROM business_history ORDER BY id DESC LIMIT 1").fetchone() == (
        "tag_add", "2", 1, identity.MAIL_COLLECTOR.kind, identity.MAIL_COLLECTOR.actor_id)


def test_deleted_mail(db, mails):
    """태그는 메일의 삭제를 막지 않는다. 원문까지 지우면 연결도 지우고, 직원 메일함에서만 빼면 연결을 두되 세지 않고 새로 붙이지 못한다."""
    for mail in (2, 3):
        assert mails.post("/mail-tags", json=dict(action="add", mail=mail, tag=1)).status_code == 204
        assert mails.get(f"/records/mail/{mail}").json == {"links": [], "count": 0}
        assert mails.delete(f"/records/mail/{mail}", headers={"X-Item-Count": "0"}).status_code == 200
    assert db.execute("SELECT mail_id FROM mail_tag").fetchall() == [(3,)]
    assert shown(mails) == ([("긴급", True, 0), ("납기문의", True, 0), ("발주요청", True, 0)], {})
    for action in ("add", "remove"):
        assert mails.post("/mail-tags", json=dict(action=action, mail=3, tag=1)).status_code == 409
    assert actions(db) == ["tag_add", "delete"] * 2


def test_migration(db, mails, migrate):
    """0031을 내리면 태그와 연결만 지워지고, 다시 올리면 빈 표가 생긴다."""
    assert mails.post("/mail-tags", json=dict(action="add", mail=1, tag=1)).status_code == 204
    # 기존 초안의 분석 근거를 이관한 상태에서 비교한다.
    command.downgrade(CONFIG, "0034")
    migrate()
    new = shape(db)
    command.downgrade(CONFIG, "0035")
    before = snapshot(db)
    rest = lambda rows: {name: value for name, value in rows.items() if name not in ("tag", "mail_tag", "saved_filter", "estimate_unsend", "alembic_version", "sequences")}  # noqa: E731
    command.downgrade(CONFIG, "0030")
    legacy = legacy_quote_snapshot(rest(before))
    assert not legacy.pop("quote_item_spec_review")
    for item, in legacy["quote_item"]:
        assert item.pop("spec")["name"]
    assert rest(snapshot(db)) == legacy and not {"tag", "mail_tag"} & snapshot(db).keys()
    migrate("0035")
    assert rest(snapshot(db)) == rest(before)
    migrate()
    app.check_database()
    assert shape(db) == new and shown(mails) == ([], {})
