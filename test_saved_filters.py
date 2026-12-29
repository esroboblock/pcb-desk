"""개인 저장 필터의 저장 규칙과 소유권: 이름, 조건의 확인, 남의 필터, 먼저 저장한 것 지키기, 업무 자료와 이력이 그대로인지."""
import json
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from urllib.parse import parse_qsl

import pytest
from alembic import command

import app
import identity
from backend.mail import tags
from backend.mail.search import from_address, read_conditions
from backend.saved_filters.service import change_filter
from database import connect
from test_migrations import CONFIG, legacy_quote_snapshot, shape
from test_permissions import snapshot
from test_virtual_mail import draft

pytestmark = pytest.mark.module
RECEIVED = {"direction": "received", "registered": False}
SENT = {"direction": "sent", "period": {"kind": "report"}}
MISSING = {"message": "없는 저장 필터입니다. 이미 삭제했을 수 있습니다.", "missing": True}
STALE = {"message": "다른 화면에서 먼저 바꾼 필터입니다. 최신 필터를 다시 열어 주세요.", "stale": True}
TAKEN = {"message": "같은 이름의 필터가 이미 있습니다. 다른 이름을 적어 주세요."}


def person(actor_id, *areas):
    """표시 이름이 같은 사용자의 (보내기, 목록 읽기). 권한을 적지 않으면 조회만 된다."""
    web = app.create_app(user_provider=lambda: identity.Actor(actor_id, "같은 이름", set(areas))).test_client()

    def send(action, **data):
        answer = web.post("/saved-filters", json={"action": action, **data})
        return answer.status_code, answer.json if answer.data else answer.headers.get("Saved-Filter")
    return send, lambda: web.get("/saved-filters/mail").json


@pytest.fixture
def mine(db):
    return person("a")


add = partial(dict, target="mail")


def test_names(db, mine):
    """이름은 30자까지고, 대소문자와 띄어쓰기 개수만 다르면 받은 메일과 보낸 메일 사이에서도 같은 이름이다. 다른 사람과는 겹쳐도 된다."""
    send, shown = mine
    assert send("add", **add(name=unicodedata.normalize("NFD", " 긴급  Quote "), conditions=RECEIVED)) == (204, "1-1")
    assert shown() == [{"id": 1, "name": "긴급 Quote", "version": 1, "conditions": RECEIVED, "address": "mail?state=%EB%AF%B8%EB%93%B1%EB%A1%9D"}]
    for same in ("긴급 quote", "긴급\u3000 QUOTE"):
        assert send("add", **add(name=same, conditions=SENT)) == (409, TAKEN)
    for name, why in ((" ", "필터 이름을 적어 주세요."), ("가" * 31, "필터 이름은 30자까지 적을 수 있습니다."),
                      ("긴\u200b급", "필터 이름에 보이지 않는 글자가 있습니다. 지우고 다시 적어 주세요.")):
        assert send("add", **add(name=name, conditions=SENT)) == (400, {"message": why})
        assert send("rename", filter=1, version=1, name=name) == (400, {"message": why})
    second = send("add", **add(name="가" * 30, conditions=SENT))[1].split("-")[0]
    assert send("rename", filter=int(second), version=1, name="긴급 QUOTE") == (409, TAKEN)
    assert send("rename", filter=1, version=1, name="긴급 QUOTE") == (204, "1-2")
    # 값이 같으면 버전도 그대로다.
    assert send("rename", filter=1, version=2, name=" 긴급 QUOTE") == send("update", filter=1, version=2, conditions=RECEIVED) == (204, "1-2")
    # 이름순이다.
    assert [(saved["name"], saved["version"]) for saved in shown()] == [("가" * 30, 1), ("긴급 QUOTE", 2)]
    other, others = person("b")
    before = shown()
    assert others() == [] and other("add", **add(name="긴급 QUOTE", conditions=SENT))[0] == 204 and [saved["conditions"] for saved in others()] == [SENT]
    assert shown() == before


def test_conditions(db, mine):
    """조건을 종류마다 저장했다 읽으면 차례까지 같다. 태그의 이름을 바꾸거나 사용하지 않게 해도 같은 번호다."""
    send, shown = mine
    a, b, c = (tags.add_tag(db, {"name": name, "description": ""}) for name in ("견적요청", "긴급", "옛 분류"))
    kinds = [{"words": "도면? #1 & 50% + 주문 "}, {"registered": True}, {"registered": False}, {"receipt": "direct"}, {"receipt": "cc"}, {"replied": True}, {"replied": False},
             {"tags": {"all": [b, a]}}, {"tags": {"any": [a, b], "exclude": [c]}}, {"tags": {"exclude": [c]}}, {"tags": {"none": True}},
             {"period": {"kind": "today"}}, {"period": {"kind": "report"}}, {"period": {"day": "2026-12-28", "kind": "report"}}, {"period": {"to": "2026-12-28", "from": "2026-12-01"}}]
    # 쉬는 날의 보고일은 저장할 때 막지 않는다. 조회할 때 알린다.
    kinds += [{"period": {"kind": "report", "day": "2026-12-25"}},
              {"replied": False, "receipt": "cc", "period": {"kind": "report"}, "tags": {"exclude": [c], "all": [a]}, "registered": False, "words": "견적"}]
    for n, kind in enumerate(kinds):
        assert send("add", **add(name=f"필터 {n:02}", conditions={**kind, "direction": "received"}))[0] == 204
    tags.change_tag(db, dict(action="edit", tag=a, version=1, name="단가", description=""))
    tags.change_tag(db, dict(action="deactivate", tag=c, version=1))
    assert [json.dumps(saved["conditions"]) for saved in shown()] == [json.dumps(read_conditions({"direction": "received", **kind})) for kind in kinds]
    # 돌려준 주소를 다시 읽으면 같은 조건이다.
    for saved in shown():
        box, query = saved["address"].split("?")
        assert read_conditions(from_address([("box", box), *parse_qsl(query)])) == saved["conditions"]
    # 읽을 수 없는 조건, 없는 태그, 메일함뿐인 조건은 추가할 때도 바꿀 때도 거절한다.
    before = snapshot(db)
    for wrong, why in (({**RECEIVED, "color": 1}, "알 수 없는 조회 조건입니다: color"), ({"direction": "received", "tags": {"all": [99]}}, "없는 태그가 들어 있습니다."),
                       ({**SENT, "receipt": "cc"}, "받은 메일에서만 고를 수 있는 조건입니다: 수신 구분"), ({"registered": True}, "메일함 조건을 읽을 수 없습니다."),
                       ({"direction": "sent"}, "조건을 하나 이상 골라 주세요."), ({"direction": "sent", "words": " "}, "조건을 하나 이상 골라 주세요."), ([], "조회 조건을 읽을 수 없습니다.")):
        assert send("add", **add(name="새 필터", conditions=wrong)) == send("update", filter=1, version=1, conditions=wrong) == (400, {"message": why})
    for action, data in (("add", dict(target="orders", name="새 필터", conditions=RECEIVED)), ("add", dict(target=["mail"], name="새 필터", conditions=RECEIVED)),
                         ("add", add(name="새 필터")), ("add", add(name=1, conditions=RECEIVED)), ("copy", dict(filter=1, version=1)), ("update", dict(filter=1, version=1)),
                         ("delete", dict(filter="1", version=1)), ("delete", dict(filter=1)), ("rename", dict(filter=True, version=1, name="이름"))):
        assert send(action, **data)[0] == 400
    assert {**snapshot(db), "sequences": 0} == {**before, "sequences": 0}


def test_unreadable(db, mine):
    """조건을 읽을 수 없게 된 필터는 까닭과 함께 보이고 나머지는 그대로 쓴다. 조건을 다시 저장하거나 삭제할 수 있다."""
    send, shown = mine
    for name in ("가", "나", "다"):
        assert send("add", **add(name=name, conditions=RECEIVED))[0] == 204
    # 1은 파이썬에서 True와 같지만 저장된 조건으로는 읽을 수 없다.
    db.execute("""UPDATE saved_filter SET conditions='{"direction":"received","registered":1}' WHERE id=1""")
    db.execute("""UPDATE saved_filter SET conditions='{"direction":"received","tags":{"all":[99]}}' WHERE id=2""")
    assert shown() == [{"id": 1, "name": "가", "version": 1, "problem": "등록 여부 조건을 읽을 수 없습니다: 1"}, {"id": 2, "name": "나", "version": 1, "problem": "없는 태그가 들어 있습니다."},
                       {"id": 3, "name": "다", "version": 1, "conditions": RECEIVED, "address": "mail?state=%EB%AF%B8%EB%93%B1%EB%A1%9D"}]
    fixed = {"direction": "received", "registered": True}
    assert send("rename", filter=1, version=1, name="라") == (204, "1-2") and send("update", filter=1, version=2, conditions=fixed) == (204, "1-3")
    assert send("delete", filter=2, version=1) == (204, None)
    assert [saved.get("conditions") for saved in shown()] == [RECEIVED, fixed]


def test_no_condition(db, mine):
    """메일함뿐이거나 찾는 말이 빈칸뿐인 조건이 저장되어 있으면 전체 메일을 뜻하는 필터로 보이지 않고 까닭을 싣는다. 같은 목록의 나머지는 그대로 쓴다."""
    send, shown = mine
    for name in ("가", "나", "다"):
        assert send("add", **add(name=name, conditions=RECEIVED))[0] == 204
    db.execute("""UPDATE saved_filter SET conditions='{"direction":"received"}' WHERE id=1""")
    db.execute("""UPDATE saved_filter SET conditions='{"direction":"sent","words":"   "}' WHERE id=2""")
    why = "조건을 하나 이상 골라 주세요."
    assert [(saved["name"], saved.get("problem"), saved.get("conditions")) for saved in shown()] == [("가", why, None), ("나", why, None), ("다", None, RECEIVED)]
    assert send("update", filter=1, version=1, conditions=RECEIVED) == (204, "1-2") and send("delete", filter=2, version=1) == (204, None)
    assert send("update", filter=3, version=1, conditions=SENT) == (204, "3-2")
    assert [(saved.get("problem"), saved.get("conditions")) for saved in shown()] == [(None, RECEIVED), (None, SENT)]


def test_owner(db, mine):
    """남의 필터는 읽을 수도 바꿀 수도 없고, 응답이 없는 필터와 글자까지 같다. 모든 업무 권한이 있어도, 요청에 소유자를 적어도 같다."""
    send, shown = mine
    assert send("add", **add(name="비밀 이름", conditions=RECEIVED, owner="b", owner_id="b")) == (204, "1-1")
    other = app.create_app(user_provider=lambda: identity.Actor("b", "같은 이름", identity.ALL_PERMISSIONS)).test_client()
    before = snapshot(db)
    for action in (dict(action="rename", name="바꿈"), dict(action="rename", name="비밀 이름"), dict(action="update", conditions=SENT), dict(action="update", conditions={}), dict(action="delete")):
        for version in (1, 2):
            theirs, none = (other.post("/saved-filters", json={**action, "filter": number, "version": version, "owner_id": "a"}) for number in (1, 99))
            assert (theirs.status_code, theirs.data, [*theirs.headers]) == (none.status_code, none.data, [*none.headers]) and (none.status_code, none.json) == (409, MISSING)
    assert other.get("/saved-filters/mail?owner=a").json == [] and snapshot(db) == before
    assert send("delete", filter=1, version=1) == (204, None) and shown() == []
    assert send("delete", filter=1, version=1) == (409, MISSING)
    # 로그인하지 않으면 거부하고, 다른 조회 대상과 가상 고객의 주소는 없다.
    stranger = app.create_app(user_provider=lambda: None).test_client()
    assert (stranger.get("/saved-filters/mail").status_code, stranger.post("/saved-filters", json={}).status_code) == (401, 401)
    for path in ("/saved-filters", "/saved-filters/orders", "/messages/a@example.test/saved-filters"):
        assert other.get(path).status_code == 404


def test_first_saved_wins(db, mine):
    """함께 저장하면 먼저 저장한 것만 남는다. 기다린 쪽은 까닭을 받는다."""
    send, shown = mine
    with ThreadPoolExecutor(2) as pool:
        both = [*pool.map(lambda conditions: send("add", **add(name="필터", conditions=conditions)), (RECEIVED, SENT))]
    assert sorted(both, key=lambda answer: answer[0])[1] == (409, TAKEN) and len(shown()) == 1
    number = shown()[0]["id"]
    change = partial(dict, filter=number, version=1)
    for first, second, expected in ((dict(action="add", target="mail", name="둘", conditions=SENT), dict(action="add", target="mail", name="둘", conditions=RECEIVED), TAKEN),
                                    (change(action="update", conditions={"direction": "sent", "words": "먼저"}), change(action="update", conditions=RECEIVED), STALE),
                                    (change(action="rename", version=2, name="먼저"), change(action="delete", version=2), STALE),
                                    (change(action="delete", version=3), change(action="update", version=3, conditions=RECEIVED), MISSING)):
        with connect() as holder, ThreadPoolExecutor(1) as pool:
            change_filter(holder, first, owner="a")
            waiting = pool.submit(lambda: send(second.pop("action"), **second))
            while not db.execute("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid)))", (holder.info.backend_pid,)).fetchone()[0]:
                assert not waiting.done()
            holder.commit()
            assert waiting.result() == (409, expected)
    assert [(saved["name"], saved["conditions"]) for saved in shown()] == [("둘", SENT)]


def test_nothing_else_changes(db, quote, monkeypatch, migrate):
    """필터를 추가하고 고치고 삭제해도 메일과 태그, 업무 자료, 이력이 그대로다. 0032를 내리면 필터만 지워지고 다시 올리면 빈 표가 생긴다."""
    monkeypatch.setenv("MAIL_DEMO", "1")
    user = app.create_app().test_client()
    assert user.post("/messages/a@example.test", json=draft()).status_code == 200
    app.estimates.draft_from_items(db, 1)
    tag = tags.add_tag(db, {"name": "긴급", "description": ""})
    tags.change_mail_tag(db, dict(action="add", mail=1, tag=tag))
    rest = lambda: {name: rows for name, rows in snapshot(db).items() if name not in ("saved_filter", "estimate_unsend", "alembic_version", "sequences")}  # noqa: E731
    # 기존 초안의 분석 근거를 이관한 상태에서 비교한다.
    command.downgrade(CONFIG, "0034")
    migrate()
    before, new = rest(), shape(db)
    for data in (add(action="add", name="긴급", conditions={"direction": "received", "tags": {"all": [tag]}}), dict(action="rename", filter=1, version=1, name="급함"),
                 dict(action="update", filter=1, version=2, conditions=SENT), dict(action="delete", filter=1, version=3), add(action="add", name="남김", conditions=SENT)):
        assert user.post("/saved-filters", json=data).status_code == 204
        assert rest() == before
    # 독립 실행은 모두 같은 기본 사용자다.
    assert db.execute("SELECT owner_id,name FROM saved_filter").fetchall() == [(identity.DEFAULT_USER.actor_id, "남김")]
    command.downgrade(CONFIG, "0035")
    legacy = legacy_quote_snapshot(rest())
    command.downgrade(CONFIG, "0031")
    assert not legacy.pop("quote_item_spec_review")
    for item, in legacy["quote_item"]:
        assert item.pop("spec")["name"]
    assert "saved_filter" not in snapshot(db) and rest() == legacy
    migrate()
    app.check_database()
    assert (shape(db), rest(), user.get("/saved-filters/mail").json) == (new, before, [])
