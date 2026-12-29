"""공정 이동: 찍은 글자 읽기, 들어옴과 옮김, 겹친 요청, 빼기, 삭제, 이전 버전으로 되돌리기."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote as encode
from urllib.request import Request, urlopen

import pytest
from alembic import command
from alembic.config import Config

import app
import database
import test_migrations as migrations
from backend.processes import service as process
from test_history import reject, stored
from test_permissions import client
from test_spec_sheet import body, models  # noqa: F401
from test_transactions import post

pytestmark = pytest.mark.integration


@pytest.fixture
def sheets(db, models):  # noqa: F811
    """모델 둘을 넣은 사양서 1과 모델 하나씩 넣은 사양서 2, 3."""
    for chosen in (models[:2], models[2:3], models[3:]):
        with db.transaction():
            app.save_spec(db, body(db, *chosen))
    return [row[0] for row in db.execute("SELECT number FROM spec_sheet ORDER BY id")]


def send(url, data=None):
    """상태 코드와 받은 내용."""
    try:
        with urlopen(Request(url, data=None if data is None else json.dumps(data).encode()), timeout=10) as response:
            return response.status, json.loads(response.read() or "null")
    except HTTPError as error:
        text = error.read()
        return error.code, json.loads(text) if error.headers["Content-Type"] == "application/json" else None


def scan(web, text, code):
    return send(web + "/process-scan", {"text": text, "process": code})


def places(db):
    return db.execute("SELECT sheet_id,process FROM process_place ORDER BY sheet_id").fetchall()


def records(db, columns="sheet_id,came_from,process"):
    return db.execute(f"SELECT {columns} FROM process_scan ORDER BY id").fetchall()


def version(db):
    return db.execute("SELECT version FROM process_board").fetchone()[0]


# 자판에서 같은 자리에 있는 글자. 홀로 쓴 낱자와 한 글자로 맺힌 것을 모두 읽는다.
@pytest.mark.parametrize("typed,read", [
    ("  w-2612230001\r\n", "W-2612230001"), ("ㅈ-2612230001", "W-2612230001"), ("ㅉ-2612230001", "W-2612230001"), ("Ｗ－２６１２２３０００１", "W-2612230001"),
    ("\u3000ㅈ－2612230001", "W-2612230001"), ("ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔㅁㄴㅇㄹㅎㅗㅓㅏㅣㅋㅌㅊㅍㅠㅜㅡ", "QWERTYUIOPASDFGHJKLZXCVBNM"),
    ("ㅃㅉㄸㄲㅆㅒㅖ", "QWERTOP"), ("ㅘㅙㅚㅝㅞㅟㅢ", "HKHOHLNJNPNLML"), ("ㄳㄵㄶㄺㄻㄼㄽㄾㄿㅀㅄ", "RTSWSGFRFAFQFTFXFVFGQT"),
    ("가나", "RKSK"), ("닭값", "EKFRRKQT"), ("쬐뼳", "WHLQPFG"), ("ㅁ가1", "ARK1"), ("한-1", "GKS-1"), (" \t", ""), ("", ""),
])
def test_read_number(typed, read):
    assert process.read_number(typed) == read


def test_move(db, sheets, web):
    code, first = scan(web, sheets[0], "P1")
    made = db.execute("SELECT made::text FROM spec_sheet WHERE id=1").fetchone()[0]
    assert code == 200 and {**first, "entered": ""} == {
        "sheet": 1, "number": sheets[0], "made": made, "board": 1, "result": "들어옴", "process": "P1", "came_from": None, "entered": "", "recalled": None,
        "head": {"cells": {"company": "고객"}, "manual": ["gap"]}, "rows": [{"model": 1, "cells": {"name": "가"}}, {"model": 2, "cells": {"name": "나"}}]}
    # 화면의 시각은 접속의 시간대와 관계없이 한국 시각이다.
    now, zone = db.execute("SELECT now() AT TIME ZONE 'Asia/Seoul',current_setting('timezone')").fetchone()
    assert abs((datetime.strptime(first["entered"], "%Y-%m-%d %H:%M") - now).total_seconds()) < 120, zone
    db.execute("UPDATE process_place SET entered='2026-12-22T15:30:00Z'")
    # 다시 찍으면 기록도 들어온 시각도 그대로다. 손으로 적은 것과 한글 입력 상태에서 찍힌 것도 같은 사양서다.
    before = version(db)
    for text in (sheets[0], sheets[0].lower() + "\n", sheets[0].replace("W", "ㅈ")):
        code, again = scan(web, text, "P1")
        assert (code, again["result"], again["entered"]) == (200, "이미 있음", "2026-12-23 00:30")
    assert records(db) == [(1, None, "P1")] and version(db) == before
    # 순서를 건너뛰거나 되돌아가도 옮긴다.
    for code, came in (("P4", "P1"), ("P2", "P4")):
        answer = scan(web, sheets[0], code)[1]
        assert (answer["result"], answer["came_from"], answer["process"]) == ("옮김", came, code)
    assert records(db) == [(1, None, "P1"), (1, "P1", "P4"), (1, "P4", "P2")] and places(db) == [(1, "P2")]
    assert version(db) == before + 2


def test_code_no_longer_listed(db, sheets, web, monkeypatch):
    """목록에서 없앤 공정의 기록은 다른 공정의 것으로 바뀌지 않는다. 찾기, 옮기기, 빼기는 되고 새로 찍지는 못한다."""
    monkeypatch.setattr(process, "PROCESSES", {"P21": "옛 일", "P22": "그대로인 일"})
    assert [scan(web, number, "P21")[0] for number in sheets[:2]] == [200, 200]
    monkeypatch.setattr(process, "PROCESSES", {"P22": "그대로인 일", "P23": "새 일"})
    assert [(p["sheet"], p["process"]) for p in send(web + "/process-board")[1]["places"]] == [(1, "P21"), (2, "P21")]
    assert send(web + "/process-find/" + sheets[0])[1]["process"] == "P21"
    listed = send(web + "/products")[1]
    assert [s["process"] for s in listed["specs"]] == [None, "P21", "P21"]
    assert [p["code"] for p in listed["processes"]] == ["P22", "P23"]
    status, answer = scan(web, sheets[2], "P21")
    assert status == 400 and "모르는 공정" in answer["message"]
    answer = scan(web, sheets[0], "P23")[1]
    assert (answer["result"], answer["came_from"], answer["process"]) == ("옮김", "P21", "P23")
    assert send(web + "/process-removal", {"scan": 2})[0] == 204
    assert places(db) == [(1, "P23")] and records(db) == [(1, None, "P21"), (2, None, "P21"), (1, "P21", "P23")]


def test_refused(db, sheets, web):
    for text, code, why in ((sheets[0] + "9", "P1", "저장한 사양서가 없습니다"), ("8801234567893", "P1", "8801234567893"), ("없는 글자" * 30, "P1", "…’ 번호"),
                            ("", "P1", "비어"), (" \n", "P1", "비어"), (sheets[0], "P9", "모르는 공정"), (sheets[0], "", "모르는 공정"), (sheets[0], None, "모르는 공정")):
        status, answer = scan(web, text, code)
        assert status == 400 and why in answer["message"], text
    for wrong in ({"text": 3, "process": "P1"}, {"text": None, "process": "P1"}, {"process": "P1"}, {"text": sheets[0]}, {"text": sheets[0], "process": ["P1"]},
                  {"text": "W\u0000", "process": "P1"}):
        assert send(web + "/process-scan", wrong)[0] == 400, wrong
    assert records(db) == [] and version(db) == 0


def test_only_scanning_records(db, sheets, web):
    find = lambda text: send(web + "/process-find/" + encode(text, safe=""))  # noqa: E731
    code, found = find(sheets[1].replace("W", "ㅈ"))
    assert (code, found["number"], found["process"], found["entered"]) == (200, sheets[1], None, None)
    scan(web, sheets[1], "P3")
    before = records(db), places(db), version(db)
    assert find(" " + sheets[1])[1]["process"] == "P3"
    # 답에는 그 자리를 읽은 때의 현황 번호가 있다.
    assert find(sheets[0])[1]["board"] == find(sheets[1])[1]["board"] == scan(web, sheets[1], "P3")[1]["board"] == version(db)
    assert find("없음")[0] == find("")[0] == 400
    board = send(web + "/process-board")[1]
    assert board["version"] == 1 and [(p["sheet"], p["number"], p["process"]) for p in board["places"]] == [(2, sheets[1], "P3")]
    assert send(web + "/products")[1]["processes"][0] == {"code": "P1", "name": process.PROCESSES["P1"]}
    assert (records(db), places(db), version(db)) == before


def test_sheet_as_saved_now(db, models, sheets, web):  # noqa: F811
    """찍기와 찾기는 사양서 목록과 같은 칸을 주고, 고쳐 저장하면 고친 값을 준다."""
    listed = lambda: next(s for s in send(web + "/products")[1]["specs"] if s["id"] == 1)  # noqa: E731
    for special in ("", "고친 특이사항\n둘째 줄"):
        data = body(db, *models[:2], sheet=1, version=listed()["version"])
        data["head"]["cells"]["special"] = special
        assert send(web + "/specs", data)[0] == 204
        for answer in (send(web + "/process-find/" + sheets[0])[1], scan(web, sheets[0], "P1")[1]):
            assert {key: answer[key] for key in ("number", "made", "head", "rows")} == {key: listed()[key] for key in ("number", "made", "head", "rows")}
            assert answer["head"]["cells"].get("special", "") == special


def test_qr(db, sheets, web):
    with urlopen(web + "/spec-qr/" + sheets[0]) as response:
        assert response.headers["Content-Type"].startswith("image/svg+xml")
        image = response.read().decode()
    # 가장 작은 QR(21칸)에 둘레 여백 네 칸씩을 더한 크기이고 다른 주소의 그림을 쓰지 않는다.
    assert 'viewBox="0 0 29 29"' in image and "href" not in image
    with urlopen(web + "/spec-qr/" + sheets[1]) as response:
        assert response.read().decode() != image
    for wrong in ("W-0", "", "1", "%00"):
        assert send(web + "/spec-qr/" + wrong)[0] == 404


def test_board_order(db, sheets, web):
    for text in (sheets[2], sheets[0], sheets[1]):
        scan(web, text, "P1")
    # 옮겼다가 돌아오면 뒤에 선다.
    scan(web, sheets[2], "P2")
    scan(web, sheets[2], "P1")
    assert [p["sheet"] for p in send(web + "/process-board")[1]["places"]] == [1, 2, 3]


def test_at_the_same_time(db, sheets, web):
    """여러 기기가 섞어 보내도 사양서마다 한 곳에만 있고 마지막 기록과 같다. 기록은 앞 공정에서 이어진다."""
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda n: scan(web, sheets[n % 3], f"P{n * 7 % 5 + 1}"), range(120)))
        assert {code for code, _ in answers} == {200}
        moved = sum(answer["result"] != "이미 있음" for _, answer in answers)
        # 같은 QR을 두 기기에서 함께 찍으면 한 번만 기록한다.
        db.execute("DELETE FROM process_place")
        twice = [answer["result"] for _, answer in pool.map(lambda _: scan(web, sheets[0], "P1"), range(8))]
    assert sorted(twice) == ["들어옴"] + ["이미 있음"] * 7
    rows = records(db)
    assert len(rows) == moved + 1 == version(db)
    # 이력도 찍은 기록과 하나씩 짝이 맞는다.
    assert db.execute("SELECT related_id FROM business_history WHERE target_kind='process_place' ORDER BY 1").fetchall() == db.execute(
        "SELECT id FROM process_scan ORDER BY 1").fetchall()
    for sheet in (1, 2, 3):
        steps = [(came, code) for sid, came, code in rows[:moved] if sid == sheet]
        assert steps[0][0] is None and all(came == before[1] for before, (came, _) in zip(steps, steps[1:]))
    # 기록의 번호와 시각의 순서가 같다.
    assert db.execute("SELECT bool_and(scanned>=before) FROM (SELECT scanned,lag(scanned) OVER (ORDER BY id) AS before FROM process_scan) s").fetchone() == (True,)
    assert db.execute("SELECT s.process=p.process AND s.scanned=p.entered FROM process_place p JOIN process_scan s ON s.id=p.scan_id").fetchall() == [(True,)]


def test_remove(db, sheets, web):
    url = web + "/process-removal"
    seen = lambda: send(web + "/process-board")[1]["places"][0]["scan"]  # noqa: E731
    scan(web, sheets[0], "P1")
    old = seen()
    scan(web, sheets[0], "P3")
    code, answer = send(url, {"scan": old})
    assert code == 409 and f"지금은 {process.PROCESSES['P3']}에 있습니다" in answer["message"]
    assert places(db) == [(1, "P3")]
    assert send(url, {"scan": seen()}) == (204, None)
    assert places(db) == [] and version(db) == 3
    assert db.execute("SELECT sheet_id,process,scan_id FROM process_removal").fetchall() == [(1, "P3", 2)]
    # 이미 뺀 것, 빼는 사이 같은 공정에 다시 들어온 것은 빼지 않는다.
    code, answer = send(url, {"scan": 2})
    assert code == 409 and "이미 뺀" in answer["message"]
    assert scan(web, sheets[0], "P3")[1]["result"] == "들어옴"
    code, answer = send(url, {"scan": 2})
    assert code == 409 and "다시 들어왔습니다" in answer["message"]
    for wrong in ({"scan": 99}, {"scan": "3"}, {}):
        assert send(url, wrong)[0] == 400
    assert places(db) == [(1, "P3")] and records(db) == [(1, None, "P1"), (1, "P1", "P3"), (1, None, "P3")] and version(db) == 4


def test_remove_while_moving(db, sheets, web):
    """빼기와 옮기기가 겹치면 하나씩 처리되어 옮긴 자리는 남는다."""
    with ThreadPoolExecutor(2) as pool:
        for turn in range(20):
            scan(web, sheets[0], "P1")
            seen = send(web + "/process-board")[1]["places"][0]["scan"]
            removed, moved = pool.submit(post, web + "/process-removal", {"scan": seen}), pool.submit(scan, web, sheets[0], "P2")
            result = moved.result()[1]["result"]
            assert (removed.result(), result) in ((204, "들어옴"), (409, "옮김"))
            assert places(db) == [(1, "P2")], turn


def test_delete(db, sheets, web):
    scan(web, sheets[0], "P1")
    send(web + "/process-removal", {"scan": 1})
    # 뺀 뒤에도 찍은 기록이 남아 있으므로 지우지 않는다.
    code, info = app.delete_record(db, "specs", 1, 0)
    assert code == 409 and "공정에서 찍은 기록" in info["blocked"]
    assert app.delete_record(db, "specs", 2, 0) == (200, {})
    assert send(web + "/process-find/" + sheets[1])[0] == 400


def test_board_version(db, sheets, web):
    """화면이 본 번호와 같으면 내용 없이 답한다."""
    assert send(web + "/process-board/0") == (204, None)
    scan(web, sheets[0], "P1")
    code, board = send(web + "/process-board/0")
    assert (code, board["version"], len(board["places"])) == (200, 1, 1)
    scan(web, sheets[0], "P1")
    assert send(web + "/process-board/1") == (204, None)
    # 초기화해 번호가 달라졌으면 작아졌어도 다시 받는다.
    assert send(web + "/process-board/9")[0] == 200
    assert send(web + "/process-board/x")[0] == 404


def test_other_screens(db, sheets, web):
    read = lambda: {s["id"]: (s["process"], s["entered"], s["recorded"], s["locked"]) for s in send(web + "/products")[1]["specs"]}  # noqa: E731
    scan(web, sheets[0], "P2")
    scan(web, sheets[1], "P1")
    send(web + "/process-removal", {"scan": 2})
    db.execute("UPDATE process_place SET entered='2026-12-31T15:05:00Z'")
    assert read() == {1: ("P2", "2027-01-01 00:05", True, True), 2: (None, None, True, False), 3: (None, None, False, False)}


def test_locked_sheet_keeps_models(db, models, sheets, web):  # noqa: F811
    """공정에 들어간 뒤에는 모델과 수량을 바꾸지 못하고 다른 칸은 고친다."""
    url, spare = web + "/specs", models[3]
    app.delete_record(db, "specs", 3, 0)
    scan(web, sheets[0], "P1")
    db.execute("UPDATE spec_sheet SET rows=jsonb_set(rows,'{0,cells,quantity}','\"100\"') WHERE id=1")

    def save(*chosen, version=1, **cells):
        data = body(db, *chosen, sheet=1, version=version)
        data["rows"][0]["cells"].update(cells)
        return send(url, data)

    first, second = models[:2]
    for code, answer in (save(first, quantity="100"), save(first, second, spare, quantity="100"), save(first, second, quantity="99"), save(first, second),
                         save(first, second, quantity="100", kit="17")):
        assert code == 409 and "모델을 더하거나 빼거나 수량을 바꿀 수 없습니다" in answer["message"]
    assert db.execute("SELECT version FROM spec_sheet WHERE id=1").fetchone() == (1,)
    assert save(first, second, quantity="100", finish="금도금")[0] == 204
    assert db.execute("SELECT rows->0->'cells'->>'finish',version FROM spec_sheet WHERE id=1").fetchone() == ("금도금", 2)
    # 한 공정이라도 지나갔으면 마지막에 빼도 잠긴 채다. 찍지 않은 사양서는 바꿀 수 있다.
    scan(web, sheets[0], "P2")
    assert send(web + "/process-removal", {"scan": 2})[0] == 204
    assert places(db) == [] and save(first, version=2)[0] == 409
    assert send(url, body(db, spare, sheet=2, version=1))[0] == 204


def test_mistaken_scan_unlocks(db, models, sheets, web):  # noqa: F811
    """잘못 찍은 것을 모두 빼면 모델을 바꿀 수 있고, 삭제는 그대로 막는다. 다시 들어가면 다시 잠긴다."""
    save = lambda version, *chosen: send(web + "/specs", body(db, *chosen, sheet=1, version=version))[0]  # noqa: E731
    for turn in (1, 2):
        scan(web, sheets[0], "P1")
        assert save(1, models[0]) == 409
        send(web + "/process-removal", {"scan": turn})
    assert save(1, models[0]) == 204
    assert "공정에서 찍은 기록" in app.deletion_info(db, "specs", 1)["blocked"]
    scan(web, sheets[0], "P1")
    assert save(2, models[0], models[1]) == 409


def test_scan_and_save_together(db, models, sheets, web):  # noqa: F811
    """모델을 빼는 저장과 처음 찍기가 겹치면 하나씩 처리한다. 찍힌 뒤에는 모델이 빠지지 않는다."""
    with ThreadPoolExecutor(2) as pool:
        saved, scanned = pool.submit(send, web + "/specs", body(db, models[0], sheet=1, version=1)), pool.submit(scan, web, sheets[0], "P1")
        assert scanned.result()[0] == 200
        left = 1 if saved.result()[0] == 204 else 2
    assert len(scanned.result()[1]["rows"]) == left
    assert db.execute("SELECT count(*) FROM order_model WHERE sheet_id=1").fetchone() == (left,)


def test_scan_remove_and_save_together(db, models, sheets, web):  # noqa: F811
    """찍기, 빼기, 저장이 뒤섞여도 멈추지 않고, 빼지 않은 기록이 있으면 찍을 때의 모델이 그대로다."""
    def save(*chosen):
        version = send(web + "/products")[1]["specs"][-1]["version"]
        return send(web + "/specs", body(db, *chosen, sheet=1, version=version))[0]

    def take_out():
        seen = send(web + "/process-board")[1]["places"]
        return send(web + "/process-removal", {"scan": seen[0]["scan"]})[0] if seen else 204

    kept = freed = 0
    with ThreadPoolExecutor(6) as pool:
        for turn in range(20):
            inside = db.execute("SELECT count(*) FROM order_model WHERE sheet_id=1").fetchone()[0]
            other = models[:1] if inside == 2 else models[:2]
            jobs = [pool.submit(save, *other), pool.submit(scan, web, sheets[0], "P1"), *[pool.submit(take_out)] * (turn % 2)]
            saved, scanned, *_ = [job.result() for job in jobs]
            assert scanned[0] == 200 and saved in (204, 409)
            # 들어 있는 모델은 늘 사양서의 줄과 같다.
            rows = db.execute("SELECT jsonb_path_query_array(rows,'$[*].model') FROM spec_sheet WHERE id=1").fetchone()[0]
            assert rows == [row[0] for row in db.execute("SELECT id FROM order_model WHERE sheet_id=1 ORDER BY id")]
            if places(db):
                kept += 1
                assert len(scanned[1]["rows"]) == len(rows)
                assert save(*(models[:1] if len(rows) == 2 else models[:2])) == 409
                assert take_out() == 204
            else:
                freed += 1
            assert save(*(models[:1] if len(rows) == 2 else models[:2])) == 204
    assert kept and kept + freed == 20


def recall(web, sheet, version, moves=0):
    return send(web + "/spec-recall", {"sheet": sheet, "version": version, "moves": moves, "reason": "고객이 취소"})[0]


def moves(web, sheet):
    return next(s["moves"] for s in send(web + "/products")[1]["specs"] if s["id"] == sheet)


def test_recall(db, sheets, web):
    """공정에 든 사양서를 회수하면 자리에서 빠지고 멈춘 공정이 남는다. 그 종이를 찍으면 알리고 기록하지 않는다."""
    status = lambda: [s["status"] for s in reversed(send(web + "/products")[1]["specs"])]  # noqa: E731
    scan(web, sheets[0], "P1")
    scan(web, sheets[0], "P2")
    scan(web, sheets[1], "P1")
    assert send(web + "/process-removal", {"scan": 3})[0] == 204
    # 잘못 찍어 모두 뺀 사양서는 등록으로 돌아간다.
    assert status() == ["진행", "등록", "등록"]
    seen, count = version(db), len(records(db))
    assert [moves(web, sheet) for sheet in (1, 2, 3)] == [2, 2, 0]
    assert recall(web, 1, 1, 2) == 204 and places(db) == [] and status() == ["회수", "등록", "등록"]
    assert db.execute("SELECT recalled_from FROM spec_sheet WHERE id=1").fetchone() == ("P2",)
    assert db.execute("SELECT process FROM process_removal WHERE sheet_id=1").fetchall() == [("P2",)] and version(db) == seen + 1
    code, answer = scan(web, sheets[0], "P3")
    assert code == 400 and answer["message"].startswith("회수한 사양서입니다. 공정에 넣지 마세요. (회수한 시각 ")
    assert (len(records(db)), version(db)) == (count, seen + 1)
    code, found = send(web + "/process-find/" + encode(sheets[0]))
    assert code == 200 and found["recalled"] and found["process"] is None
    assert send(web + "/process-removal", {"scan": 2}) == (409, {"message": "다른 화면에서 이미 뺀 사양서입니다."})


def test_recall_from_an_old_screen(db, models, sheets, web):  # noqa: F811
    """화면을 연 뒤에 공정이 바뀌었으면 회수하지 않는다. 겹치면 먼저 한 쪽만 된다."""
    # 찍기가 먼저 시작했으면 끝나기를 기다렸다가 거절한다.
    with ThreadPoolExecutor(1) as pool, database.connect() as first:
        process.scan(first, {"text": sheets[0], "process": "P1"}, record=app.record)
        waiting = pool.submit(send, web + "/spec-recall", {"sheet": 1, "version": 1, "moves": 0, "reason": "중단"})
        while not db.execute("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid)))", (first.info.backend_pid,)).fetchone()[0]:
            assert not waiting.done()
        first.commit()
        assert waiting.result() == (409, {"message": f"그사이 공정이 바뀌었습니다. 지금 {process.PROCESSES['P1']}에 있습니다. 새로고침해 확인한 뒤 다시 회수해 주세요."})
    assert places(db) == [(1, "P1")] and db.execute("SELECT status,sheet_id FROM order_model WHERE id=%s", (models[0],)).fetchone() == ("투입", 1)
    # 찍었다가 뺀 것도 바뀐 것이다. 같은 공정에서 다시 찍은 것은 아니다.
    assert send(web + "/process-removal", {"scan": 1})[0] == 204
    code, answer = send(web + "/spec-recall", {"sheet": 1, "version": 1, "moves": 0, "reason": "중단"})
    assert code == 409 and "지금 어느 공정에도 없습니다." in answer["message"]
    scan(web, sheets[1], "P2")
    scan(web, sheets[1], "P2")
    # 회수가 먼저면 찍기를 거절한다.
    assert recall(web, 2, 1, 1) == 204 and scan(web, sheets[1], "P3")[0] == 400
    assert places(db) == [] and records(db) == [(1, None, "P1"), (2, None, "P2")]


def test_recall_while_scanning(db, models, sheets, web):  # noqa: F811
    """찍기, 저장, 회수가 겹쳐도 서로 기다리다 멈추지 않는다. 회수한 사양서는 공정에 남지 않는다."""
    with ThreadPoolExecutor(4) as pool:
        for turn in range(12):
            sheet, number = db.execute("SELECT max(id),max(number) FROM spec_sheet WHERE recalled IS NULL AND rows @> jsonb_build_array(jsonb_build_object('model',%s::bigint))",
                                       (models[0],)).fetchone()
            jobs = [pool.submit(scan, web, number, "P1"), pool.submit(recall, web, sheet, 1), pool.submit(scan, web, number, "P2"),
                    pool.submit(post, web + "/specs", body(db, models[0], sheet=sheet, version=1))]
            first, recalled, second, saved = [job.result() for job in jobs]
            assert {first[0], second[0]} <= {200, 400} and saved in (204, 409) and recalled in (204, 409)
            if recalled == 409:
                # 먼저 저장했거나 먼저 찍은 것이다. 다시 읽은 화면에서는 회수된다.
                assert recall(web, sheet, 1 + (saved == 204), moves(web, sheet)) == 204
            assert places(db) == [] and db.execute("SELECT count(*) FROM order_model WHERE sheet_id=%s", (sheet,)).fetchone() == (0,)
            assert post(web + "/specs", body(db, models[0])) == 201


def test_history(db, sheets):
    """들어옴, 옮김, 빼기만 찍은 기록의 번호와 함께 남긴다. 공정 권한만 있으면 된다."""
    user = client("processes")
    put = lambda text, code: user.post("/process-scan", json={"text": text, "process": code}).status_code  # noqa: E731
    out = lambda scan: user.post("/process-removal", json={"scan": scan}).status_code  # noqa: E731
    assert [put(sheets[0], "P1"), put(sheets[0], "P1"), put(sheets[1], "P1"), put(sheets[0], "P3")] == [200] * 4
    assert [put("없음", "P1"), put(sheets[0], "P9"), out(1), out(99), out(3), out(3)] == [400, 400, 409, 400, 204, 409]
    assert user.get("/process-find/" + sheets[0]).status_code == user.get("/process-board").status_code == 200
    assert put(sheets[0], "P1") == 200
    assert db.execute("SELECT area,target_kind,target_id,action,related_id,actor_id FROM business_history ORDER BY id").fetchall() == [
        ("processes", "process_place", sheet, action, scan, "tester")
        for sheet, action, scan in (("1", "enter", 1), ("2", "enter", 2), ("1", "move", 3), ("1", "remove", 3), ("1", "enter", 4))]


@pytest.mark.parametrize("action", ["enter", "move", "remove"])
def test_rejected_history(db, sheets, action):
    """이력을 남기지 못하면 찍기와 빼기도 없던 일이 된다."""
    user = client("processes")
    if action != "enter":
        assert user.post("/process-scan", json={"text": sheets[0], "process": "P1"}).status_code == 200
    reject(db, action)
    before = stored()
    answer = user.post("/process-removal", json={"scan": 1}) if action == "remove" else user.post("/process-scan", json={"text": sheets[0], "process": "P2"})
    assert (answer.status_code, answer.json) == (500, {"message": "업무 이력을 저장하지 못했습니다."})
    assert stored() == before


def test_migration(db, sheets, migrate):
    config = Config(str(Path(__file__).with_name("alembic.ini")))
    names = [row[0] for row in db.execute("SELECT tablename FROM pg_tables WHERE schemaname=current_schema() AND tablename NOT LIKE 'process%' AND tablename NOT IN ('alembic_version','order_model_hold','spec_number','customer_contact','tag','mail_tag','saved_filter','quote_unsend','quote_send','quote_revision','quote_mail','legacy_estimate_map','quote_item_spec_review','quote_price','quote_price_review','quote_price_conversion','order_price_review','quote_revision_price')")]
    read = lambda: migrations.read(db, names)  # noqa: E731
    command.downgrade(config, "0035")
    before = read()
    command.downgrade(config, "0017")
    assert db.execute("SELECT to_regclass('process_scan')").fetchone() == (None,) and read() == migrations.without_0022(before)
    migrate("0035")
    for row in before["quote"]:
        row["review_version"] = 1
    # 0022를 내리면 분석을 마친 기록은 사라진다.
    for row in before["order_model"]:
        row["analysis"] = ""
    assert read() == before and version(db) == 0
    migrate()
    before = read()
    with db.transaction():
        process.scan(db, {"text": sheets[0], "process": "P1"}, record=app.record)
    with pytest.raises(RuntimeError, match="1건"):
        command.downgrade(config, "0017")
    assert places(db) == [(1, "P1")] and read() == before
