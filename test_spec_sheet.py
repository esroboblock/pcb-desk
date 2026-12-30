"""사양서 저장: 번호, 투입과 대기, 겹친 요청, 삭제, 이전 버전으로 되돌리기."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

import pytest
from alembic import command
from alembic.config import Config

import app
from conftest import finish_analysis
from test_history import reject, stored
from test_permissions import client
from test_transactions import post, simultaneous

pytestmark = pytest.mark.integration

SPEC = {"name": "제어 보드", "material": "FR-4", "layers": 4, "thickness": 1.6, "cu_inner": "1", "cu_outer": "1", "array_cols": 3, "array_rows": 2}


@pytest.fixture
def models(db, quote):
    """고객사 1의 발주에 모델 셋, 고객사 2의 발주에 모델 하나가 대기 중이다."""
    with db.transaction():
        for customer, names in ((1, "가나다"), (2, "라")):
            app.create_order(db, {"customer": customer, "memo": "", "mails": [], "models": [
                {"id": None, "product": None, "type": "신규", "spec": {**SPEC, "name": name}, "quantity": 100, "due_date": "2027-01-20", "changed": False}
                for name in names]})
        finish_analysis(db)
    return [row[0] for row in db.execute("SELECT id FROM order_model ORDER BY id")]


def row(db, model, **cells):
    spec, quantity, due = db.execute("SELECT spec,quantity,due_date FROM order_model WHERE id=%s", (model,)).fetchone()
    return {"model": model, "cells": {"name": spec["name"], **cells},
            "seen": {"spec": spec, "quantity": quantity, "due_date": due and due.isoformat()}}


def body(db, *models, **more):
    return {"head": {"cells": {"company": " 고객 ", "gap": ""}, "manual": ["gap"]}, "rows": [row(db, model) for model in models], **more}


def states(db):
    return db.execute("SELECT status,sheet_id FROM order_model ORDER BY id").fetchall()


def versions(db):
    return [row[0] for row in db.execute("SELECT version FROM sales_order ORDER BY id")]


def issue(sid, version=1):
    return dict(sheet=sid, version=version, action="issue")


def test_save_and_edit(db, models, web):
    before = versions(db)
    url = web + "/specs"
    assert post(url, body(db, models[3], models[0])) == 201
    number, today, head, rows = db.execute("""SELECT number,made=(now() AT TIME ZONE 'Asia/Seoul')::date,head,rows FROM spec_sheet""").fetchone()
    assert number is None and today
    assert head == {"cells": {"company": "고객"}, "manual": ["gap"]}
    assert rows == [{"model": models[3], "cells": {"name": "라"}}, {"model": models[0], "cells": {"name": "가"}}]
    assert states(db) == [("대기", None)] * 4
    assert versions(db) == [n + 1 for n in before]
    assert post(url, body(db, models[1], models[3], sheet=1, version=1)) == 204
    assert post(url, body(db, models[0], sheet=1, version=1)) == 409
    assert post(url, body(db, models[0], sheet=9, version=1)) == 409
    assert post(url, body(db, models[0])) == 201
    assert post(url, issue(1, 2)) == 204
    assert states(db) == [("대기", None), ("투입", 1), ("대기", None), ("투입", 1)]
    assert re.fullmatch(r"W-\d{6}0001", db.execute("SELECT number FROM spec_sheet WHERE id=1").fetchone()[0])


def test_refused(db, models, web):
    url, fresh = web + "/specs", body(db, *models[:3])
    order = versions(db)[0]
    app.change_model(db, {"model": models[0], "status": "취소", "reason": "중복", "version": order})
    db.execute("UPDATE order_model SET quantity=5 WHERE id=%s", (models[1],))
    app.change_model(db, {"model": models[2], "status": "투입", "version": order + 1})
    with pytest.raises(app.Conflict) as error, db.transaction():
        app.save_spec(db, fresh)
    assert str(error.value).split("\n")[:3] == ["‘가’ 모델은 이미 취소 상태입니다.", "‘나’ 모델은 불러온 뒤에 수주의 내용이 바뀌었습니다.", "‘다’ 모델은 이미 투입 상태입니다."]
    db.execute("UPDATE order_model SET quantity=NULL WHERE id=%s", (models[1],))
    with pytest.raises(app.Conflict, match="수량이 없습니다"), db.transaction():
        app.save_spec(db, body(db, models[1]))
    gone = body(db, models[3])
    db.execute("DELETE FROM order_model WHERE id=%s", (models[3],))
    with pytest.raises(app.Conflict, match="삭제했습니다"), db.transaction():
        app.save_spec(db, gone)
    db.execute("UPDATE order_model SET quantity=5 WHERE id=%s", (models[1],))
    good = body(db, models[1])
    for wrong in ({"rows": []}, {"rows": good["rows"] * 2}, {"rows": [{**good["rows"][0], "cells": {"other": "가"}}]},
                  {"rows": [{**good["rows"][0], "cells": {"name": 3}}]}, {"rows": [{"model": models[1], "cells": {}}]},
                  {"head": {"cells": {"other": ""}, "manual": []}}, {"head": {"cells": {}, "manual": ["other"]}},
                  {"head": {"cells": {"special": "가" * 20_001}, "manual": []}}, {"head": {"cells": {"company": "가" * 301}, "manual": []}}, {"sheet": "1", "version": 1}):
        assert post(url, {**good, **wrong}) == 400, wrong
    # 너무 긴 칸은 그 칸의 앞 글자로 알린다. 특이사항에는 넣은 모델의 것을 모두 이어 적으므로 더 길게 받는다.
    for limit, long in ((20000, {"head": {"cells": {"company": "고객", "special": "모서리 \n둥글게 " + "가" * 20000}, "manual": []}}),
                        (300, {"rows": [{**good["rows"][0], "cells": {"name": "짧은 이름", "finish": "모서리 둥글게 " + "가" * 300}}]})):
        answer = client("specifications").post("/specs", json={**good, **long})
        assert (answer.status_code, answer.json["message"]) == (400, "사양서의 ‘모서리 둥글게 가가가가가가가가가가가가…’ 칸은 %d자까지 적을 수 있습니다." % limit)
    assert db.execute("SELECT count(*),(SELECT count(*) FROM spec_counter) FROM spec_sheet").fetchone() == (0, 0)


def test_at_the_same_time(db, models, web):
    """같은 모델은 한 장에만 들어가고, 다른 모델의 사양서는 번호가 겹치지 않는다. 수주 화면과 겹쳐도 멈추지 않는다."""
    url = web + "/specs"
    assert sorted(simultaneous(url, body(db, models[0], models[3]), body(db, models[3], models[0]))) == [201, 409]
    assert simultaneous(url, body(db, models[1]), body(db, models[2])) == [201, 201]
    assert db.execute("SELECT count(number) FROM spec_sheet").fetchone() == (0,)
    # 같은 사양서를 두 화면에서 고치면 하나만 저장한다.
    held = db.execute("SELECT id FROM spec_sheet WHERE rows @> jsonb_build_array(jsonb_build_object('model',%s::bigint))", (models[0],)).fetchone()[0]
    change = body(db, models[3], sheet=held, version=1)
    assert sorted(simultaneous(url, change, change)) == [204, 409]
    assert states(db)[0] == ("대기", None)


def made_up(day, turn):
    """검사에만 쓰는 지어낸 형식."""
    return f"SAMPLE-{turn}-{day:%j}"


def test_given_format(db, models, monkeypatch):
    """앱을 띄우는 쪽이 넘긴 형식으로 번호가 붙고 그 번호로 찍고 QR을 만든다. 전에 저장한 사양서도 원래 번호로 찍힌다."""
    old = app.create_app().test_client()
    assert old.post("/specs", json=body(db, models[0])).status_code == 201
    desk = app.create_app(spec_number=made_up).test_client()
    assert desk.post("/specs", json=body(db, models[1], number="  ")).status_code == 201
    assert old.post("/specs", json=issue(1)).status_code == 204
    assert desk.post("/specs", json=issue(2)).status_code == 204
    before, now = [row[0] for row in db.execute("SELECT number FROM spec_sheet ORDER BY id")]
    assert re.fullmatch(r"W-\d{6}0001", before) and re.fullmatch(r"SAMPLE-2-\d{3}", now)
    for number, sid in ((before, 1), (now, 2)):
        assert desk.post("/process-scan", json={"text": number.lower(), "process": "P1"}).json["sheet"] == sid
        assert desk.get(f"/spec-qr/{number}").status_code == 200
    assert {spec["number"] for spec in desk.get("/products").json["specs"]} == {before, now}


def test_typed_number(db, models, web):
    """직접 적은 번호는 찍은 글자처럼 읽어 저장한다. 이미 있으면 그 사양서를 알리고, 저절로 붙일 때는 건너뛴다."""
    desk = app.create_app(spec_number=made_up).test_client()
    day = db.execute("SELECT (now() AT TIME ZONE 'Asia/Seoul')::date").fetchone()[0]
    # 한글 입력 상태와 전각으로 적은 SAMPLE-1-…
    assert desk.post("/specs", json=body(db, models[0], number=f" ㄴㅁㅡㅔㅣㄷ－１-{day:%j}")).status_code == 201
    assert desk.post("/specs", json=issue(1)).status_code == 204
    assert db.execute("SELECT number FROM spec_sheet").fetchone() == (made_up(day, 1),)
    answer = desk.post("/specs", json=body(db, models[1], number=f"sample-1-{day:%j}"))
    assert answer.status_code == 201
    answer = desk.post("/specs", json=issue(2))
    assert (answer.status_code, answer.json["sheet"]) == (409, 1) and "이미 있습니다" in answer.json["message"]
    for wrong in ("-1", "A 1", "A/1", "A_1", "가.1", "A" * 41, "\0"):
        answer = desk.post("/specs", json=body(db, models[1], number=wrong))
        assert answer.status_code == 400 and "작지번호" in answer.json["message"], wrong
    assert states(db)[1] == ("대기", None)
    assert app.delete_record(db, "specs", 2, 0) == (200, {})
    assert desk.post("/specs", json=body(db, models[1])).status_code == 201
    assert desk.post("/specs", json=issue(3)).status_code == 204
    assert desk.post("/specs", json=body(db, models[1], sheet=3, version=2, number="A-1")).status_code == 409
    assert db.execute("SELECT number FROM spec_sheet ORDER BY id").fetchall() == [(made_up(day, 1),), (made_up(day, 2),)]
    url, typed = web + "/specs", app.specifications.spec_number(day, 3)
    for mid in models[2:]:
        assert post(url, body(db, mid, number=typed)) == 201
    assert simultaneous(url, issue(4), issue(5)) == [204, 409]
    free, = db.execute("SELECT model_id FROM spec_claim").fetchone()
    sid, = db.execute("SELECT sheet_id FROM spec_claim").fetchone()
    assert app.delete_record(db, "specs", sid, 0) == (200, {})
    assert post(url, body(db, free)) == 201
    assert post(url, issue(6)) == 204
    assert db.execute("SELECT count(*),count(DISTINCT number) FROM spec_sheet").fetchone() == (4, 4)
    assert db.execute("SELECT number FROM spec_sheet ORDER BY id DESC LIMIT 1").fetchone() == (app.specifications.spec_number(day, 4),)


def test_deleted_number(db, models, web):
    """사양서를 지워도 쓴 번호는 남는다. 저절로 붙일 때는 건너뛰고, 직접 적으면 저장하지 않고 알리며, 옛 종이를 찍어도 기록하지 않는다."""
    desk = app.create_app().test_client()
    day = db.execute("SELECT (now() AT TIME ZONE 'Asia/Seoul')::date").fetchone()[0]
    used = app.specifications.spec_number(day, 1)
    assert desk.post("/specs", json=body(db, models[0], number=used)).status_code == 201
    assert desk.post("/specs", json=issue(1)).status_code == 204
    assert app.delete_record(db, "specs", 1, 0)[0] == 409
    # 과거 삭제 기록도 예약을 유지한다.
    db.execute("INSERT INTO spec_number VALUES ('OLD-1')")
    assert desk.post("/specs", json=body(db, models[1], number="old-1")).status_code == 201
    answer = desk.post("/specs", json=issue(2))
    assert answer.status_code == 409 and answer.json["sheet"] is None
    used = "OLD-1"
    answer = desk.post("/process-scan", json={"text": used, "process": "P1"})
    assert answer.status_code == 400 and "저장한 사양서가 없습니다" in answer.json["message"]
    assert db.execute("SELECT count(*) FROM process_scan").fetchone() == (0,)


@pytest.mark.parametrize("broken", [lambda day, turn: "한글 1", lambda day, turn: None, lambda day, turn: 1 / 0, lambda day, turn: "SAME"])
def test_broken_format(db, models, broken):
    """함수가 쓸 수 없는 번호를 주거나 늘 같은 번호를 주면 저장하지 않고 알린다. 번호를 직접 적으면 저장된다."""
    desk = app.create_app(spec_number=broken).test_client()
    assert desk.post("/specs", json=body(db, models[1], number="SAME")).status_code == 201
    assert desk.post("/specs", json=issue(1)).status_code == 204
    assert desk.post("/specs", json=body(db, models[0])).status_code == 201
    answer = desk.post("/specs", json=issue(2))
    assert answer.status_code == 409 and "작지번호를 붙이지 못해" in answer.json["message"]
    assert states(db)[0] == ("대기", None) and db.execute("SELECT count(*) FROM spec_counter").fetchone() == (0,)
    with pytest.raises(app.StartupError, match="작지번호"):
        app.create_app(spec_number="{day}")


def test_order_side_and_delete(db, models):
    with db.transaction():
        assert app.save_spec(db, body(db, models[0], models[3])) == 1
    with pytest.raises(app.Conflict, match="초안"), db.transaction():
        app.change_model(db, {"model": models[0], "status": "취소", "reason": "중복", "version": versions(db)[0]})
    assert app.delete_record(db, "orders", 1, 3)[0] == 409
    assert app.delete_record(db, "specs", 1, 0) == (200, {})
    with db.transaction():
        sid = app.save_spec(db, body(db, models[0]))
        app.save_spec(db, issue(sid))
    assert db.execute("SELECT number FROM spec_sheet").fetchone()[0][-4:] == "0001"
    assert app.delete_record(db, "specs", sid, 0)[0] == 409


def recall(sheet, version, reason="고객이 취소"):
    return client("specifications").post("/spec-recall", json={"sheet": sheet, "version": version, "moves": 0, "reason": reason})


def test_recall(db, models, web):
    """회수하면 모델은 모두 대기로 돌아가 새 사양서에 들어가고, 회수한 것은 양식과 사유를 둔 채 고치거나 지우지 못한다."""
    assert post(web + "/specs", body(db, models[0], models[3])) == 201
    read = lambda: json.load(urlopen(web + "/products"))["specs"][-1]  # noqa: E731
    assert post(web + "/specs", issue(1)) == 204
    before, sheet = versions(db), read()
    assert (sheet["status"], sheet["recalled"]) == ("등록", None)
    for wrong in ({"reason": " "}, {"reason": "가" * 301}, {"reason": None}, {"sheet": "1"}, {"version": "1"}, {"moves": "0"}, {"moves": None}):
        assert client("specifications").post("/spec-recall", json={"sheet": 1, "version": 1, "moves": 0, "reason": "중단", **wrong}).status_code == 400, wrong
    assert [recall(1, 9).status_code, recall(9, 1).status_code] == [409, 409] and states(db)[0] == ("투입", 1)
    late = body(db, models[0], models[1], sheet=1, version=1)
    assert recall(1, 2).status_code == 204
    assert states(db) == [("대기", None)] * 4 and versions(db) == [n + 1 for n in before]
    # 분석을 마친 모델은 다시 분석하지 않는다.
    assert db.execute("SELECT analysis FROM order_model WHERE id=%s", (models[0],)).fetchone() == ("완료",)
    now = read()
    assert (now["status"], now["recall_reason"], now["recalled_from"], now["rows"]) == ("회수", "고객이 취소", None, sheet["rows"]) and now["recalled"]
    # 먼저 적은 사유를 덮지 않는다.
    for answer in (recall(1, 2, "다른 사유"), recall(1, 1), client("specifications").post("/specs", json=late),
                   client("specifications").post("/specs", json={**late, "version": 2})):
        assert answer.status_code == 409 and "이미 회수한 사양서" in answer.json["message"]
    code, info = app.delete_record(db, "specs", 1, 0)
    assert code == 409 and "회수한 사양서" in info["blocked"] and read() == now
    # 돌아온 모델은 새 사양서에 넣고, 수주에서 지울 수도 있다.
    assert post(web + "/specs", body(db, models[0])) == 201 and post(web + "/specs", issue(2)) == 204 and states(db)[0] == ("투입", 2)
    assert app.delete_record(db, "orders", 2, 1) == (200, {}) and read() == now
    assert db.execute("SELECT action,related_id FROM business_history WHERE target_kind='spec_sheet' AND target_id='1'").fetchall() == [("create", None), ("issue", None), ("recall", None)]


def test_recall_and_save_together(db, models, web):
    """저장과 회수가 겹치면 한쪽만 된다."""
    for sheet in range(1, 9):
        assert post(web + "/specs", body(db, models[0])) == 201
        assert post(web + "/specs", issue(sheet)) == 204
        with ThreadPoolExecutor(2) as pool:
            saved = pool.submit(post, web + "/specs", body(db, models[0], models[1], sheet=sheet, version=2))
            recalled = pool.submit(post, web + "/spec-recall", {"sheet": sheet, "version": 2, "moves": 0, "reason": "중단"})
        assert sorted((saved.result(), recalled.result())) == [204, 409]
        if recalled.result() == 409:
            assert states(db)[:2] == [("투입", sheet)] * 2 and post(web + "/spec-recall", {"sheet": sheet, "version": 2, "moves": 0, "reason": "중단"}) == 204
        assert states(db) == [("대기", None)] * 4


def test_history(db, models):
    """사양서의 만들기, 고치기, 삭제와 그 때문에 투입이나 대기로 바뀐 모델을 남긴다. 사양서 권한만 있으면 된다."""
    user = client("specifications")
    save = lambda data: user.post("/specs", json=data).status_code  # noqa: E731
    first = body(db, models[3], models[0])
    assert save(first) == 201
    same, other = body(db, models[3], models[0], sheet=1, version=1), body(db, models[1], models[3], sheet=1, version=2)
    # 내용이 같은 저장과 거절된 저장, 삭제해도 되는지 묻는 것은 남기지 않는다.
    assert [save(same), save(same), save(first), save({**first, "rows": []}), save(other)] == [204, 409, 409, 400, 204]
    path = "/records/specs/1"
    assert user.get(path).status_code == 200
    assert [user.delete(path, headers={"X-Item-Count": count}).status_code for count in ("1", "0", "0")] == [409, 200, 404]
    a, b, _, d = models
    sheet = lambda action: ("specifications", "spec_sheet", "1", action, None, "tester")  # noqa: E731
    assert db.execute("SELECT area,target_kind,target_id,action,related_id,actor_id FROM business_history ORDER BY id").fetchall() == [
        sheet("create"), sheet("edit"), sheet("edit"), sheet("delete")]


@pytest.mark.parametrize("action", ["create", "model_release", "edit", "model_resume", "delete", "recall"])
def test_rejected_history(db, models, action):
    """이력을 남기지 못하면 저장과 삭제, 모델의 상태와 번호도 그대로다."""
    user, new = client("specifications"), action in ("create", "model_release")
    if not new:
        assert user.post("/specs", json=body(db, models[0], models[3])).status_code == 201
    if action in ("recall", "model_resume"):
        assert user.post("/specs", json=issue(1)).status_code == 204
    if action == "model_release":
        assert user.post("/specs", json=body(db, models[0])).status_code == 201
    reject(db, action)
    before = stored()
    answer = (user.delete("/records/specs/1", headers={"X-Item-Count": "0"}) if action == "delete" else
              user.post("/specs", json=issue(1)) if action == "model_release" else
              user.post("/spec-recall", json={"sheet": 1, "version": 2, "moves": 0, "reason": "중단"}) if action in ("recall", "model_resume") else
              user.post("/specs", json=body(db, models[3], **{} if new else {"sheet": 1, "version": 1})))
    assert (answer.status_code, answer.json) == (500, {"message": "업무 이력을 저장하지 못했습니다."})
    assert stored() == before


def test_migration(db, models, migrate):
    config = Config(str(Path(__file__).with_name("alembic.ini")))
    columns = "id,order_id,product_id,type,spec,quantity,due_date,status,cancel_reason,created"
    read = lambda: db.execute(f"SELECT {columns} FROM order_model ORDER BY id").fetchall()  # noqa: E731
    before = read()
    with db.transaction():
        app.save_spec(db, body(db, models[0]))
    with pytest.raises(Exception, match="백업"):
        command.downgrade(config, "0016")
    assert db.execute("SELECT count(*) FROM spec_sheet").fetchone() == (1,)
    app.delete_record(db, "specs", 1, 0)
    command.downgrade(config, "0016")
    # 0021을 내리면 지운 SILK 방식의 빈 칸이 사양에 다시 생긴다.
    assert read() == [(*line[:4], {**line[4], "silk_method": None}, *line[5:]) for line in before]
    migrate()
    assert read() == before and states(db) == [("대기", None)] * 4
