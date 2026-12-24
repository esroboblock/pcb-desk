"""공정 탭 화면 검사. 이 기기의 공정을 고르고 작지번호를 찍는다."""

import re

import pytest

import app
import identity
from backend.processes import service as process

expect = pytest.importorskip("playwright.sync_api").expect

from browser_permissions import serve  # noqa: E402
from test_history import reject  # noqa: E402
from test_process import models, places, records, scan, send, sheets  # noqa: E402,F401
from test_product_dialog import page  # noqa: E402,F401
from test_spec_sheet import body  # noqa: E402

pytestmark = pytest.mark.browser


@pytest.fixture
def tab(page, web, sheets):  # noqa: F811
    page.goto("about:blank")
    page.goto(f"{web}/#process")
    expect(page.locator(".board section")).to_have_count(len(process.PROCESSES))
    return page


def choose(tab, code):
    tab.locator(".scanPanel select").select_option(code)


def type_in(tab, text):
    """스캐너처럼 글자를 치고 Enter를 누른다. 어디에 커서가 있는지는 고르지 않는다."""
    tab.keyboard.type(text)
    tab.keyboard.press("Enter")


def result(tab):
    return tab.locator(".scanResult>div")


def column(tab, code):
    return tab.locator(f'.board [data-process="{code}"]')


def test_scan(tab, db, sheets, web):  # noqa: F811
    box = tab.locator(".scanForm input")
    expect(box).to_be_focused()
    choose(tab, "P1")
    expect(tab.locator(".switched")).to_contain_text("고르지 않음 → 드릴")
    expect(box).to_be_focused()
    type_in(tab, sheets[0])
    expect(result(tab)).to_have_class("in")
    expect(result(tab)).to_contain_text("드릴에 들어왔습니다.")
    expect(result(tab).locator("td")).to_have_text(["고객", "가", "", "", "", "나", "", ""])
    expect(box).to_have_value("")
    expect(box).to_be_focused()
    expect(column(tab, "P1").locator("li.latest a")).to_have_text(sheets[0])
    # 커서가 칸을 떠났어도 찍히고, 한글로 찍혀도 같은 사양서다.
    tab.locator("h1").click()
    type_in(tab, sheets[0].lower())
    expect(result(tab)).to_have_class("same")
    type_in(tab, sheets[0].replace("W", "ㅈ"))
    expect(tab.locator(".scanResult li")).to_have_count(2)
    expect(result(tab)).to_have_class("same")
    expect(result(tab)).to_contain_text("이미 드릴에 있습니다.")
    choose(tab, "P3")
    expect(tab.locator(".switched")).to_contain_text("드릴 → 회로")
    type_in(tab, sheets[0])
    expect(result(tab)).to_have_class("move")
    expect(result(tab)).to_contain_text("드릴 → 회로")
    expect(column(tab, "P1").locator("li")).to_have_count(0)
    expect(column(tab, "P3")).to_have_class("own")
    # 기기가 공정을 기억하고, 새로 고침과 뒤로 가기는 기록을 늘리지 않는다.
    tab.reload()
    expect(tab.locator(".scanPanel select")).to_have_value("P3")
    column(tab, "P3").locator("a").click()
    expect(tab.locator("h1")).to_contain_text(sheets[0])
    tab.go_back()
    expect(box).to_be_focused()
    assert records(db) == [(1, None, "P1"), (1, "P1", "P3")]


def test_sheet_under_board(tab, db, models, sheets, web):  # noqa: F811
    """찍거나 찾은 사양서의 양식을 현황 아래에 지금 저장된 값으로 보인다. 찾지 못했거나 거절되면 지운다."""
    found = tab.locator(".foundSheet")
    paper, place = found.locator(".specPaper"), found.locator(".foundHead p")
    expect(found).to_be_hidden()
    choose(tab, "P1")
    type_in(tab, sheets[0])
    expect(paper.locator(".specModels tbody tr")).to_have_count(2)
    expect(paper.locator(".specHead .number")).to_have_text(sheets[0])
    expect(place).to_have_text(re.compile("^지금 공정 드릴 20"))
    expect(paper.locator("[contenteditable],select,button")).to_have_count(0)
    expect(found.get_by_role("link", name="사양서 열기")).to_have_attribute("href", "#specs/1")
    opened = found.get_by_role("link", name="사양서 보기 · PDF")
    with tab.expect_popup() as popup:
        opened.click()
    expect(popup.value.locator("#papers .specPaper")).to_be_visible()
    # 인쇄하는 양식과 같다.
    assert popup.value.locator("#papers .specPaper").inner_html() == paper.inner_html()
    popup.value.close()
    tops = tab.evaluate("['.scanForm','.scanResult','.board','.foundSheet'].map(name => document.querySelector(name).getBoundingClientRect().top)")
    assert tops == sorted(tops) and len(set(tops)) == 4
    # 다른 것을 찾으면 바뀌고, 찾지 못하면 지운다.
    tab.keyboard.type(sheets[1])
    tab.locator(".scanForm .quiet").click()
    expect(found.locator(".foundHead strong")).to_have_text(sheets[1])
    expect(paper.locator(".specModels tbody tr")).to_have_count(1)
    expect(place).to_have_text("지금 공정 없음")
    type_in(tab, "8801234567893")
    expect(result(tab)).to_have_class("no")
    expect(found).to_be_hidden()
    expect(paper).to_have_count(0)
    # 이미 있는 것도 보인다. 이 화면을 연 뒤에 다른 기기에서 고치거나 새로 저장한 값이다.
    with db.transaction():
        data = body(db, *models[:2], sheet=1, version=1)
        data["head"]["cells"]["special"] = "다른 기기에서 고침"
        app.save_spec(db, data)
    type_in(tab, sheets[0])
    expect(result(tab)).to_have_class("same")
    expect(paper).to_contain_text("다른 기기에서 고침")
    # 답이 거절이면 지운다.
    tab.route("**/process-scan", lambda route: route.abort(), times=1)
    type_in(tab, sheets[1])
    expect(result(tab)).to_have_class("no")
    expect(found).to_be_hidden()
    # 잇달아 찍으면 마지막에 찍은 것이 남는다.
    for number in sheets:
        type_in(tab, number)
    expect(result(tab).locator("strong")).to_have_text(sheets[2])
    expect(found.locator(".foundHead strong")).to_have_text(sheets[2])
    expect(place).to_contain_text("드릴")
    # 다른 사양서를 빼면 지우고, 보이는 사양서를 빼면 남기고 공정만 고친다.
    def take_out(number):
        column(tab, "P1").get_by_role("button", name=f"{number} 빼기").click()
        tab.locator("#deleteDialog .confirmDelete").click()
        expect(result(tab)).to_contain_text("드릴에서 뺐습니다.")
        expect(result(tab).locator("strong")).to_have_text(number)

    take_out(sheets[2])
    expect(place).to_have_text("지금 공정 없음")
    expect(paper.locator(".specHead .number")).to_have_text(sheets[2])
    take_out(sheets[1])
    expect(found).to_be_hidden()
    expect(column(tab, "P1").locator("li")).to_have_count(1)
    # 창을 닫는 바로 그때 찍은 글자도 잃지 않는다.
    column(tab, "P1").locator(".takeOut").click()
    tab.evaluate("""text => {
        document.querySelector('#deleteDialog button').click()
        for (const key of text) document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key, bubbles: true, cancelable: true})) && document.execCommand('insertText', false, key)
    }""", sheets[2])
    expect(tab.locator(".scanForm input")).to_have_value(sheets[2])


def test_sheet_stays(tab, db, sheets, web):  # noqa: F811
    """현황이 갱신돼도 양식을 다시 그리거나 스크롤을 옮기지 않고 지금 공정만 고친다."""
    choose(tab, "P1")
    type_in(tab, sheets[0])
    place = tab.locator(".foundHead p")
    expect(place).to_contain_text("드릴")
    expect(column(tab, "P1").locator("li")).to_have_count(1)
    tab.evaluate("""() => {
        window.redrawn = 0
        new MutationObserver(all => redrawn += all.length).observe(document.querySelector('.foundSheet .specArea'), {childList: true, subtree: true, attributes: true})
        scrollTo(0, 500)
    }""")
    at = tab.evaluate("scrollY")
    assert at > 300
    scan(web, sheets[1], "P1")
    expect(column(tab, "P1").locator("li")).to_have_count(2)
    scan(web, sheets[0], "P2")
    expect(place).to_contain_text("도금")
    expect(column(tab, "P2").locator("li")).to_have_count(1)
    assert tab.evaluate("[redrawn, scrollY]") == [0, at]
    # 답을 기다리는 동안은 앞의 양식을 흐리게 둔다.
    waiting = []
    tab.route("**/process-scan", lambda route: waiting.append(route), times=1)
    type_in(tab, sheets[1])
    expect(tab.locator(".foundSheet")).to_have_class("foundSheet waiting")
    tab.wait_for_timeout(50)
    waiting[0].continue_()
    expect(tab.locator(".foundSheet")).to_have_class("foundSheet")
    expect(tab.locator(".foundHead strong")).to_have_text(sheets[1])


def hold(tab, address):
    """그 주소로 보낸 요청을 서버까지 보내 답을 받아 두고, release()를 부르면 화면에 준다."""
    held = []
    tab.route(address, lambda route: held.append((route, route.fetch())), times=1)

    def release():
        route, answer = held.pop()
        route.fulfill(response=answer)
    return held, release


def wait_for(tab, held):
    while not held:
        tab.wait_for_timeout(10)


def unchanged(tab):
    """현황이 바뀌지 않았다는 답(204)이 올 때까지 기다린다."""
    with tab.expect_response(lambda answer: "/process-board/" in answer.url and answer.status == 204):
        pass


@pytest.mark.parametrize("way", ["찾기", "찍기"])
def test_late_answer(tab, db, sheets, web, way):  # noqa: F811
    """답이 늦게 오는 사이 다른 기기가 옮겼으면 현황의 새 자리를 옛 답이 덮지 않는다. 답이 더 새것이면 답을 따른다."""
    place, note = tab.locator(".foundHead p"), result(tab).locator("p")
    names = process.PROCESSES
    if way == "찾기":
        scan(web, sheets[0], "P1")
        expect(column(tab, "P1").locator("li")).to_have_count(1)
    else:
        choose(tab, "P1")
    held, release = hold(tab, "**/process-find/*" if way == "찾기" else "**/process-scan")
    type_in(tab, sheets[0])
    wait_for(tab, held)
    scan(web, sheets[0], "P2")
    expect(column(tab, "P2").locator("li")).to_have_count(1)
    release()
    said = f"지금 {names['P2']}에 있습니다." if way == "찾기" else f"{names['P1']}에 들어왔습니다."
    for _ in range(2):
        expect(result(tab).locator("b")).to_have_text(said)
        expect(place).to_contain_text(names["P2"])
        expect(column(tab, "P2").locator("li")).to_have_count(1)
        unchanged(tab)
    # 현황이 아직 옛것이면 답을 따른다. 답보다 먼저 떠난 현황이 늦게 와도 그대로다.
    held, release = hold(tab, "**/process-board/*")
    scan(web, sheets[1], "P1")
    wait_for(tab, held)
    if way == "찾기":
        scan(web, sheets[0], "P4")
    else:
        choose(tab, "P4")
    type_in(tab, sheets[0])
    expect(place).to_contain_text(names["P4"])
    expect(result(tab)).to_contain_text(names["P4"])
    expect(column(tab, "P2").locator("li")).to_have_count(1 if way == "찾기" else 0)
    release()
    expect(column(tab, "P1").locator("li")).to_have_count(1)
    expect(place).to_contain_text(names["P4"])
    expect(column(tab, "P4").locator("li")).to_have_count(1)
    unchanged(tab)
    expect(place).to_contain_text(names["P4"])
    # 찾은 뒤에 옮겨지거나 빠지면 찾기의 결과 글도 따라 바뀐다.
    if way == "찾기":
        scan(web, sheets[0], "P2")
        expect(result(tab).locator("b")).to_have_text(f"지금 {names['P2']}에 있습니다.")
        send(web + "/process-removal", {"scan": records(db, "id")[-1][0]})
        expect(result(tab).locator("b")).to_have_text("어느 공정에도 없습니다.")
        expect(note).to_have_text("찾기만 하고 기록하지 않았습니다. 기록하려면 이 기기의 공정을 골라 주세요.")
        expect(place).to_have_text("지금 공정 없음")


@pytest.mark.parametrize("ending", ["뺌", "거절", "답 없음"])
def test_scan_while_taking_out(tab, db, sheets, web, ending):  # noqa: F811
    """빼기를 보낸 뒤에 찍은 것은 기록하지 않고 다시 찍으라고만 한다. 뺐는지는 서버의 답대로 알린다."""
    dialog, earlier = tab.locator("#deleteDialog"), tab.locator(".scanResult li")
    choose(tab, "P1")
    type_in(tab, sheets[0])
    expect(column(tab, "P1").locator("li")).to_have_count(1)
    held = []
    tab.route("**/process-removal", lambda route: held.append(route), times=1)
    tab.locator(".takeOut").click()
    dialog.locator(".confirmDelete").click()
    wait_for(tab, held)
    # 답이 올 때까지 닫히지 않고, 뺐는지 아직 모르므로 그것은 말하지 않는다.
    for number in (sheets[2], sheets[1]):
        type_in(tab, number)
        expect(result(tab).locator("strong")).to_have_text(number)
        expect(result(tab).locator("p")).to_have_text("빼는 중이라 받지 못했습니다.")
        expect(dialog.locator(".missed")).to_contain_text(f"‘{number}’ 번호를 받지 못했습니다.")
        tab.keyboard.press("Escape")
    expect(dialog).to_be_visible()
    expect(dialog.locator("button")).to_have_text(["취소", "빼는 중…"])
    for button in dialog.locator("button").all():
        expect(button).to_be_disabled()
    if ending == "거절":
        scan(web, sheets[0], "P4")
    if ending == "답 없음":
        held[0].abort()
    else:
        held[0].continue_()
    expect(dialog).to_be_hidden()
    again, why = "기록하지 않았습니다. 다시 찍어 주세요.", "빼는 중이라 받지 못했습니다."
    if ending == "뺌":
        expect(result(tab)).to_contain_text(again)
        expect(result(tab).locator("strong")).to_have_text(sheets[1])
        expect(earlier).to_have_text([re.compile(why), re.compile(f"{sheets[0]}.*에서 뺐습니다"), re.compile("들어왔습니다")])
    else:
        expect(result(tab).locator("b")).to_have_text("빼지 않았습니다." if ending == "거절" else "뺐는지 알 수 없습니다.")
        expect(result(tab).locator("strong")).to_have_text(sheets[0])
        expect(earlier).to_have_text([re.compile(why), re.compile(why), re.compile("들어왔습니다")])
    expect(tab.locator(".scanResult")).not_to_contain_text("빼지도 않았습니다")
    assert places(db) == {"뺌": [], "거절": [(1, "P4")], "답 없음": [(1, "P1")]}[ending]
    assert not [row for row in records(db) if row[0] != 1]
    # 다시 찍으면 기록하고 못 받았다는 안내는 사라진다. 빼기 결과는 남는다.
    for number in (sheets[2], sheets[1]):
        type_in(tab, number)
        expect(result(tab)).to_have_class("in")
    expect(tab.locator(".scanResult")).not_to_contain_text(why)
    expect(earlier.nth(1)).to_contain_text(sheets[0])
    expect(earlier.nth(1)).to_contain_text({"뺌": "에서 뺐습니다", "거절": "빼지 않았습니다", "답 없음": "알 수 없습니다"}[ending])


def test_answer_without_reason(tab, db, sheets):  # noqa: F811
    """서버는 처리했는데 중간에서 까닭 없는 5xx를 주면 안 됐다고 하지 않는다. 까닭이 있는 거절은 그 까닭을 보인다."""
    def lost(route):
        route.fetch()
        route.fulfill(status=504, body="<html>")

    choose(tab, "P1")
    tab.route("**/process-scan", lost, times=1)
    type_in(tab, sheets[0])
    expect(result(tab).locator("b")).to_have_text("기록됐는지 알 수 없습니다. 다시 찍어 주세요.")
    assert places(db) == [(1, "P1")]
    # 실제로는 기록됐으므로 현황에 있고, 다시 찍어도 겹치지 않는다.
    expect(column(tab, "P1").locator("li")).to_have_count(1)
    type_in(tab, sheets[0])
    expect(result(tab)).to_have_class("same")
    assert len(records(db)) == 1
    tab.route("**/process-removal", lost, times=1)
    tab.locator(".takeOut").click()
    tab.locator(".confirmDelete").click()
    expect(result(tab).locator("b")).to_have_text("뺐는지 알 수 없습니다.")
    expect(column(tab, "P1").locator("li")).to_have_count(0)
    assert places(db) == []


def test_answer_while_scanning(tab, db, sheets, web):  # noqa: F811
    """빼기의 답이 글자를 치는 도중에 오면 남은 글자가 이어져 한 번 기록된다."""
    dialog, box, earlier = tab.locator("#deleteDialog"), tab.locator(".scanForm input"), tab.locator(".scanResult li")
    choose(tab, "P1")
    # 앞의 실패가 많이 쌓여 있어도 빼기 결과는 밀려나지 않는다.
    for wrong in ("X-1", "X-2", "X-3"):
        type_in(tab, wrong)
        expect(result(tab).locator("strong")).to_have_text(wrong)
        expect(result(tab)).to_have_class("no")
    for sheet, cut in ((0, 1), (1, 7), (2, len(sheets[2]))):
        scan(web, sheets[(sheet + 1) % 3], "P1")
        expect(column(tab, "P1").locator("li")).to_have_count(1)
        held, release = hold(tab, "**/process-removal")
        tab.locator(".takeOut").click()
        dialog.locator(".confirmDelete").click()
        wait_for(tab, held)
        before = len(records(db))
        tab.keyboard.type(sheets[sheet][:cut])
        release()
        expect(dialog).to_be_hidden()
        expect(box).to_have_value(sheets[sheet][:cut])
        expect(box).to_be_focused()
        type_in(tab, sheets[sheet][cut:])
        expect(result(tab)).to_have_class("in")
        expect(result(tab).locator("strong")).to_have_text(sheets[sheet])
        expect(earlier.first).to_contain_text("에서 뺐습니다")
        expect(tab.locator(".scanResult")).not_to_contain_text("받지 못했습니다")
        assert records(db)[before:] == [(sheet + 1, None, "P1")]
        # 다음 차례를 위해 비운다.
        send(web + "/process-removal", {"scan": records(db, "id")[-1][0]})
        expect(column(tab, "P1").locator("li")).to_have_count(0)


def test_failures_stay(tab, db, sheets):  # noqa: F811
    """기록하지 못한 찍기는 몇 장이든 남는다. 같은 번호를 기록하면 사라지고 쓸모없는 것은 사람이 지운다."""
    shown, numbers = tab.locator(".scanResult"), ["X-1", "X-2", "X-3", *sheets[:2], sheets[2].replace("W", "ㅈ")]
    choose(tab, "P1")
    tab.route("**/process-scan", lambda route: route.abort())
    for number in [*numbers, numbers[-1]]:
        type_in(tab, number)
    expect(result(tab).locator("strong")).to_have_text(numbers[-1])
    expect(result(tab)).to_have_class("no")
    expect(shown.locator("li")).to_have_count(4)
    expect(shown.locator(".packed")).to_contain_text("그 밖에 기록하지 못한 번호 2개")
    # 거듭 실패한 번호는 한 번만 보인다.
    assert [shown.inner_text().count(number) for number in numbers] == [1] * 6
    tab.unroute("**/process-scan")
    # 연결이 돌아온 뒤 성공이 이어져도 남은 실패는 그대로다. 한글로 찍힌 실패도 같은 번호를 기록하면 사라진다.
    for number in [*sheets, *sheets]:
        type_in(tab, number)
    expect(result(tab)).to_have_class("same")
    expect(result(tab).locator("strong")).to_have_text(sheets[2])
    expect(shown.locator("li.no")).to_have_count(3)
    expect(shown).not_to_contain_text("ㅈ")
    for number in numbers[:3]:
        shown.get_by_role("button", name=f"{number} 지우기").click()
        expect(shown).not_to_contain_text(number)
        expect(tab.locator(".scanForm input")).to_be_focused()
    expect(shown.locator(".no")).to_have_count(0)
    assert records(db) == [(1, None, "P1"), (2, None, "P1"), (3, None, "P1")]


@pytest.mark.parametrize("way", ["마우스", " ", "Alt+ArrowDown"])
def test_scan_while_picking(tab, db, sheets, way):  # noqa: F811
    """공정 목록을 펼친 동안에는 찍은 글자를 받지 못하므로 앞의 결과 대신 크게 알리고, 다음에 찍을 때까지 남긴다."""
    here = tab.locator(".scanPanel select")
    choose(tab, "P1")
    type_in(tab, sheets[0])
    expect(result(tab)).to_have_class("in")
    if way == "마우스":
        here.click()
    else:
        here.focus()
        tab.keyboard.press(way)
    notice = "공정을 고르는 동안 찍은 것은 받지 않습니다."
    expect(result(tab).locator("b")).to_have_text(notice)
    expect(tab.locator(".scanResult li")).to_have_text(re.compile(f"{sheets[0]}.*들어왔습니다"))
    assert tab.evaluate("document.querySelector('.scanPanel select').matches(':open')")
    type_in(tab, sheets[1])
    expect(here).to_have_value("P1")
    tab.wait_for_function("!document.querySelector('.scanPanel select').matches(':open')")
    expect(result(tab).locator("b")).to_have_text(notice)
    assert records(db) == [(1, None, "P1")]
    type_in(tab, sheets[1])
    expect(result(tab)).to_have_class("in")
    expect(tab.locator(".scanResult")).not_to_contain_text(notice)
    assert records(db) == [(1, None, "P1"), (2, None, "P1")]


def leave(tab):
    tab.evaluate("location.hash='#orders'")
    expect(tab.locator(".scanPanel")).to_have_count(0)


def come_back(tab):
    tab.evaluate("location.hash='#process'")
    expect(tab.locator(".scanForm input")).to_be_focused()


def test_leave_while_recording(tab, db, sheets):  # noqa: F811
    """기록하는 중에 다른 화면에 가 있는 동안 답이 와도 돌아오면 결과가 보인다."""
    held = []
    tab.route("**/process-scan", lambda route: held.append(route), times=2)
    choose(tab, "P1")
    for number, look in ((sheets[1], "no"), (sheets[0], "in")):
        type_in(tab, number)
        wait_for(tab, held)
        leave(tab)
        with tab.expect_event("requestfailed" if look == "no" else "requestfinished", lambda request: "process-scan" in request.url):
            route = held.pop()
            route.abort() if look == "no" else route.continue_()
        come_back(tab)
        expect(result(tab)).to_have_class(look)
        expect(result(tab).locator("strong")).to_have_text(number)
        # 그 뒤에 고쳤을 수 있는 모델과 양식은 다시 찍을 때 보인다.
        expect(result(tab).locator("table")).to_have_count(0)
        expect(tab.locator(".foundSheet")).to_be_hidden()
    expect(tab.locator(".scanResult li.no")).to_contain_text(sheets[1])
    assert records(db) == [(1, None, "P1")]


def test_one_queue(tab, db, sheets, web):  # noqa: F811
    """화면을 나갔다 와서 찍은 것은 앞의 답을 기다렸다 가므로 앞의 찍기가 되돌리지 않는다. 답은 돌아온 화면에 보인다."""
    held = []
    tab.route("**/process-scan", lambda route: held.append(route), times=1)
    choose(tab, "P1")
    type_in(tab, sheets[0])
    wait_for(tab, held)
    leave(tab)
    come_back(tab)
    choose(tab, "P2")
    type_in(tab, sheets[0])
    # 현황이 한 번 바뀔 만큼 지나도 보내지 않고 기다린다.
    scan(web, sheets[2], "P3")
    expect(column(tab, "P3").locator("li")).to_have_count(1)
    assert records(db) == [(3, None, "P3")]
    held.pop().continue_()
    expect(result(tab)).to_have_class("move")
    expect(tab.locator(".foundHead strong")).to_have_text(sheets[0])
    expect(column(tab, "P2").locator("li.latest")).to_have_count(1)
    assert records(db)[1:] == [(1, None, "P1"), (1, "P1", "P2")]


def test_ask_before_closing(tab, sheets):  # noqa: F811
    """찍은 것의 답을 모르는 동안에는 다른 화면에 있어도 새로고침하거나 닫을 때 묻는다."""
    held, asks = [], "!dispatchEvent(new Event('beforeunload',{cancelable:true}))"
    tab.route("**/process-scan", lambda route: held.append(route), times=1)
    choose(tab, "P1")
    assert not tab.evaluate(asks)
    type_in(tab, sheets[0])
    wait_for(tab, held)
    assert tab.evaluate(asks)
    leave(tab)
    assert tab.evaluate(asks)
    held[0].continue_()
    come_back(tab)
    expect(result(tab)).to_have_class("in")
    assert not tab.evaluate(asks)


def test_scan_without_board(tab, db, sheets):  # noqa: F811
    """현황의 답이 없어도 다음 찍기를 바로 보낸다."""
    choose(tab, "P1")
    held = []
    tab.route(re.compile("/process-board"), lambda route: held.append(route))
    for number in sheets:
        type_in(tab, number)
    expect(result(tab).locator("strong")).to_have_text(sheets[2])
    expect(result(tab)).to_have_class("in", timeout=3000)
    assert len(records(db)) == 3


def test_scan_held_too_long(tab, db, sheets, web):  # noqa: F811
    """앞의 답이 늦어 5초 넘게 밀린 찍기는 보내지 않아, 그사이 다른 기기가 옮긴 것을 되돌리지 않는다."""
    held = []
    choose(tab, "P1")
    tab.route("**/process-scan", lambda route: held.append(route), times=1)
    for number in sheets[:2]:
        type_in(tab, number)
    wait_for(tab, held)
    scan(web, sheets[1], "P2")
    tab.evaluate("{const now=Date.now;Date.now=()=>now()+5100}")
    held[0].continue_()
    expect(result(tab).locator("b")).to_have_text("기록하지 않았습니다. 다시 찍어 주세요.")
    expect(result(tab).locator("p")).to_contain_text("앞에 찍은 것의 답이 늦어")
    expect(tab.locator(".scanResult li")).to_have_text(re.compile(f"{sheets[0]}.*들어왔습니다"))
    assert places(db) == [(1, "P1"), (2, "P2")]
    type_in(tab, sheets[1])
    expect(result(tab)).to_have_class("move")


def test_many_processes(page, db, sheets, web, monkeypatch):  # noqa: F811
    """이름이 긴 공정이 열 개여도 현황은 순서대로 다섯씩 두 줄이고 양식의 이름은 잘리지 않는다. 모델 30개는 A4 한 장이다."""
    names = ["가나다라마 하나", "둘", "셋 WXYZ(ABCDEF)", "넷째로 하는 일이다", "다섯", "여섯(R-STU)", "일곱 가나다라마", "WXYZ-ABCDEF", "아홉", "열번째(마지막)"]
    monkeypatch.setattr(process, "PROCESSES", {f"P{i}": name for i, name in enumerate(names, 1)})
    db.execute("""UPDATE spec_sheet SET rows=(SELECT jsonb_agg(jsonb_build_object('model',1,'cells',jsonb_build_object('name','보드 '||n))) FROM generate_series(1,30) n)
                  WHERE id=1""")
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto("about:blank")
    page.goto(f"{web}/#process")
    columns = page.locator(".board section")
    expect(columns).to_have_count(10)
    assert [text.rsplit(" ", 1)[0] for text in columns.locator("h2").all_text_contents()] == names
    spots = columns.evaluate_all("all => all.map(one => [one.getBoundingClientRect().top, one.getBoundingClientRect().left])")
    assert spots == sorted(spots) and [len([1 for top, _ in spots if top == line]) for line in sorted({top for top, _ in spots})] == [5, 5]
    choose(page, "P10")
    type_in(page, sheets[0])
    expect(column(page, "P10").locator("li")).to_have_count(1)
    # 표의 칸은 넘친 글자를 scrollWidth로 알리지 않으므로 글자가 놓인 자리를 칸과 견준다.
    clipped = """() => [...document.querySelectorAll('.board h2, .specSteps th')].filter(cell => {
        const range = document.createRange()
        range.selectNodeContents(cell)
        const box = cell.getBoundingClientRect()
        return [...range.getClientRects()].some(text => text.left < box.left || text.right > box.right || text.top < box.top || text.bottom > box.bottom)
    }).map(cell => cell.textContent)"""
    steps = page.locator(".specSteps tr").nth(1).locator("th")
    expect(steps).to_have_text(["공정", *names])
    assert not page.evaluate(clipped)
    page.goto(f"{web}/#specs/1/print")
    expect(page.locator("#papers").locator(steps)).to_have_text(["공정", *names])
    assert not page.evaluate(clipped)
    assert len(re.findall(rb"/Type\s*/Page\b", page.pdf(prefer_css_page_size=True))) == 1
    # 이름이 한 줄 더 길어져도 들어갈 만큼 남는다.
    page.emulate_media(media="print")
    left = page.evaluate("""() => {
        const tables = [...document.querySelectorAll('#papers table')], edge = parseFloat(getComputedStyle(document.querySelector('#papers .specPaper')).paddingTop)
        return 297 * 96 / 25.4 - 2 * edge - (tables.at(-1).getBoundingClientRect().bottom - tables[0].getBoundingClientRect().top)
    }""")
    assert left > 15, left


def test_look_before_choosing(tab, db, sheets, web):  # noqa: F811
    expect(tab.locator(".scanForm .record")).to_be_hidden()
    type_in(tab, sheets[1])
    expect(result(tab)).to_have_class("find")
    expect(result(tab)).to_contain_text("어느 공정에도 없습니다.")
    expect(result(tab)).to_contain_text("이 기기의 공정을 골라 주세요")
    scan(web, sheets[1], "P2")
    choose(tab, "P1")
    tab.keyboard.type(sheets[1])
    tab.locator(".scanForm .quiet").click()
    expect(result(tab)).to_contain_text("지금 도금에 있습니다.")
    expect(result(tab)).to_contain_text("기록하지 않았습니다")
    assert records(db) == [(2, None, "P2")]
    # 목록에 없는 공정을 기억하던 기기는 다시 고르게 한다.
    tab.evaluate("localStorage.setItem('pcb-desk-process','P99')")
    tab.reload()
    expect(tab.locator(".scanPanel select")).to_have_value("")


def test_code_no_longer_listed(tab, db, sheets, web, monkeypatch):  # noqa: F811
    """목록에서 없앤 공정에 남은 사양서는 현황 끝에 부호로 보이고, 지금 있는 공정에서 찍으면 옮겨진다."""
    monkeypatch.setattr(process, "PROCESSES", {"P21": "옛 일", "P22": "그대로인 일"})
    scan(web, sheets[0], "P21")
    monkeypatch.setattr(process, "PROCESSES", {"P22": "그대로인 일", "P23": "새 일"})
    # 없앤 공정을 기억하던 기기는 다시 고르게 한다.
    tab.evaluate("localStorage.setItem('pcb-desk-process','P21')")
    tab.reload()
    names = tab.locator(".board h2")
    expect(names).to_have_text(["그대로인 일 0", "새 일 0", "P21 1"])
    expect(tab.locator(".scanPanel select")).to_have_value("")
    expect(tab.locator(".scanForm .record")).to_be_hidden()
    type_in(tab, sheets[0])
    expect(result(tab)).to_contain_text("지금 P21에 있습니다.")
    expect(tab.locator(".foundHead p")).to_contain_text("지금 공정 P21")
    choose(tab, "P23")
    type_in(tab, sheets[0])
    expect(result(tab)).to_contain_text("P21 → 새 일")
    expect(names).to_have_text(["그대로인 일 0", "새 일 1"])
    tab.locator(".takeOut").click()
    tab.locator("#deleteDialog .confirmDelete").click()
    expect(result(tab)).to_contain_text("새 일에서 뺐습니다.")
    expect(names).to_have_text(["그대로인 일 0", "새 일 0"])


def test_not_recorded(tab, db, sheets):  # noqa: F811
    choose(tab, "P1")
    type_in(tab, "8801234567893")
    expect(result(tab)).to_have_class("no")
    expect(result(tab)).to_contain_text("‘8801234567893’ 번호로 저장한 사양서가 없습니다.")
    # 빈 Enter는 앞의 결과를 가리지 않는다.
    tab.keyboard.press("Enter")
    expect(result(tab)).to_contain_text("8801234567893")
    # 한글을 조합하는 중의 Enter로는 보내지 않고 적던 글자가 남는다.
    box = tab.locator(".scanForm input")
    box.fill("ㅈ")
    box.dispatch_event("compositionstart")
    tab.evaluate("document.querySelector('.scanForm').requestSubmit()")
    expect(box).to_have_value("ㅈ")
    box.dispatch_event("compositionend")
    box.fill("")
    for answer in (lambda route: route.abort(), lambda route: route.fulfill(status=500, body="<html>")):
        tab.route("**/process-scan", answer, times=1)
        type_in(tab, sheets[0])
        expect(result(tab)).to_have_class("no")
        expect(result(tab)).to_contain_text("기록됐는지 알 수 없습니다. 다시 찍어 주세요.")
    assert records(db) == []
    # 잇달아 찍으면 차례대로 기록하고, 앞의 실패는 뒤의 성공에 밀려나지 않는다.
    tab.reload()
    expect(box).to_be_focused()
    earlier = tab.locator(".scanResult li")
    tab.route("**/process-scan", lambda route: route.abort(), times=1)
    for number in [*sheets, *sheets[1:], *sheets[1:]]:
        type_in(tab, number)
    expect(result(tab)).to_have_class("same")
    expect(result(tab)).to_contain_text(sheets[2])
    expect(earlier).to_have_class(["same", "same", "no"])
    expect(earlier.last).to_contain_text(sheets[0])
    assert records(db) == [(2, None, "P1"), (3, None, "P1")]
    # 다시 찍어 기록하면 지난 실패는 사라진다.
    type_in(tab, sheets[0])
    expect(result(tab)).to_have_class("in")
    expect(earlier).to_have_class(["same", "same"])


def test_take_out(tab, db, sheets, web):  # noqa: F811
    choose(tab, "P1")
    type_in(tab, sheets[0])
    expect(column(tab, "P1").locator("li")).to_have_count(1)
    scan(web, sheets[1], "P2")
    tab.reload()
    # 빼기는 이 기기의 공정 칸에만 있다.
    expect(column(tab, "P2").locator("li")).to_have_count(1)
    expect(tab.locator(".takeOut")).to_have_count(1)
    dialog, box = tab.locator("#deleteDialog"), tab.locator(".scanForm input")
    # 사람이 그냥 취소하면 아무 말도 하지 않는다.
    for key in ("Enter", "Escape"):
        tab.locator(".takeOut").click()
        tab.keyboard.press(key)
        expect(dialog).to_be_hidden()
        expect(box).to_be_focused()
    expect(result(tab)).to_have_count(0)
    # 묻는 중에 찍히면 초점이 [취소], [빼기], 창 밖 어디에 있어도 빼지도 기록하지도 않고 크게 알린다.
    for moves, focused in ((0, "취소"), (1, "빼기"), (2, "")):
        tab.locator(".takeOut").click()
        for _ in range(moves):
            tab.keyboard.press("Tab")
        assert tab.evaluate("document.activeElement === document.body ? '' : document.activeElement.textContent") == focused
        type_in(tab, sheets[1])
        expect(dialog).to_be_hidden()
        expect(box).to_be_focused()
        expect(box).to_have_value("")
        expect(result(tab)).to_have_class("no")
        expect(result(tab)).to_contain_text("기록하지 않았습니다. 다시 찍어 주세요.")
        expect(result(tab).locator("strong")).to_have_text(sheets[1])
    assert places(db) == [(1, "P1"), (2, "P2")] and len(records(db)) == 2
    # 묻는 사이 옮겨지면 빼지 않고 어디 있는지 알린다.
    tab.locator(".takeOut").click()
    scan(web, sheets[0], "P4")
    dialog.locator(".confirmDelete").click()
    expect(result(tab)).to_have_class("no")
    expect(result(tab)).to_contain_text(f"지금은 {process.PROCESSES['P4']}에 있습니다.")
    expect(column(tab, "P4").locator("li")).to_have_count(1)
    assert places(db) == [(1, "P4"), (2, "P2")]
    choose(tab, "P2")
    tab.locator(".takeOut").click()
    expect(dialog).to_contain_text(sheets[1])
    dialog.locator(".confirmDelete").click()
    expect(result(tab)).to_contain_text("도금에서 뺐습니다.")
    expect(column(tab, "P2").locator("li")).to_have_count(0)
    expect(box).to_be_focused()
    assert places(db) == [(1, "P4")]
    # 다른 기기가 다시 찍은 뒤에도 남는 글이므로 지금 어디에 있는지는 말하지 않는다.
    scan(web, sheets[1], "P5")
    expect(column(tab, "P5").locator("li")).to_have_count(1)
    expect(result(tab)).to_contain_text("도금에서 뺐습니다.")
    expect(result(tab)).not_to_contain_text("지금")


def test_permissions(tab, db, sheets, web):  # noqa: F811
    """조회만 하는 사용자는 찾기와 현황만 쓴다. 공정 권한만 있어도 찍고 뺀다."""
    note = tab.locator(".scanResult>div p")
    kept = lambda: (records(db), places(db), db.execute("SELECT count(*) FROM process_removal").fetchone(),  # noqa: E731
                    db.execute("SELECT count(*) FROM business_history").fetchone())
    rights = {"processes"}
    scan(web, sheets[0], "P1")
    with serve("/", "독자", identity.ALL_PERMISSIONS - {"processes"}) as reader, serve("/", "편집자", rights) as editor:
        tab.goto(reader + "#process")
        # 권한이 있을 때 골라 둔 공정이 남아 있어도 기록하지 않고, 지우지도 않는다.
        tab.evaluate("localStorage.setItem('pcb-desk-process','P1')")
        tab.reload()
        expect(tab.locator(".switched")).to_contain_text("조회 전용입니다.")
        expect(tab.locator(".scanPanel select")).to_be_disabled()
        expect(tab.locator(".scanForm .record")).to_be_hidden()
        expect(column(tab, "P1").locator("a")).to_have_text([sheets[0]])
        expect(tab.locator(".takeOut")).to_have_count(0)
        before = kept()
        type_in(tab, sheets[1])
        expect(result(tab)).to_have_class("find")
        expect(note).to_contain_text("기록할 권한이 없습니다.")
        expect(tab.locator(".foundSheet .specHead .number")).to_have_text(sheets[1])
        assert kept() == before
        assert tab.evaluate("localStorage.getItem('pcb-desk-process')") == "P1"
        scan(web, sheets[2], "P2")
        expect(column(tab, "P2").locator("a")).to_have_text([sheets[2]])

        tab.goto(editor + "#process")
        choose(tab, "P1")
        type_in(tab, sheets[1])
        expect(result(tab)).to_have_class("in")
        expect(tab.locator(".takeOut")).to_have_count(2)
        # 열어 둔 사이 권한이 없어지면 찍기도 빼기도 하지 않았다고 크게 알린다.
        before = kept()
        rights.clear()
        type_in(tab, sheets[2])
        expect(result(tab)).to_have_class("no")
        expect(result(tab).locator("b")).to_have_text("기록하지 않았습니다.")
        expect(note).to_contain_text("권한이 없습니다")
        tab.locator(".takeOut").first.click()
        tab.locator(".confirmDelete").click()
        expect(result(tab).locator("b")).to_have_text("빼지 않았습니다.")
        expect(note).to_contain_text("권한이 없습니다")
        assert kept() == before
        rights.add("processes")
        # 이력을 남기지 못해 취소된 찍기와 빼기도 같다.
        for action in ("move", "remove"):
            reject(db, action)
            if action == "move":
                type_in(tab, sheets[2])
            else:
                tab.locator(".takeOut").first.click()
                tab.locator(".confirmDelete").click()
            expect(result(tab).locator("b")).to_have_text("기록하지 않았습니다." if action == "move" else "빼지 않았습니다.")
            expect(note).to_have_text("업무 이력을 저장하지 못했습니다.")
            assert kept() == before
            db.execute("ALTER TABLE business_history DROP CONSTRAINT injected")
        type_in(tab, sheets[2])
        expect(result(tab)).to_have_class("move")
        tab.locator(".takeOut").first.click()
        tab.locator(".confirmDelete").click()
        expect(result(tab)).to_contain_text("드릴에서 뺐습니다.")
    assert places(db) == [(2, "P1"), (3, "P1")]


def test_other_device(tab, db, sheets, web):  # noqa: F811
    """다른 기기에서 찍은 것이 저절로 보이고, 적던 글자와 커서는 그대로다."""
    box, note = tab.locator(".scanForm input"), tab.locator(".boardNote")
    choose(tab, "P2")
    tab.keyboard.type("W-26")
    tab.keyboard.press("ArrowLeft")
    scan(web, sheets[0], "P2")
    expect(column(tab, "P2").locator("a")).to_have_text([sheets[0]])
    expect(column(tab, "P2").locator("span")).to_have_text("1")
    expect(box).to_have_value("W-26")
    tab.keyboard.type("1")
    expect(box).to_have_value("W-216")
    # 바뀐 것이 없으면 내용을 다시 받지 않는다.
    with tab.expect_response("**/process-board/*") as answer:
        pass
    assert answer.value.status == 204
    # 연결이 끊기면 알리고, 이어지면 스스로 지운다. 그사이의 결과도 보인다.
    tab.route("**/process-board/*", lambda route: route.abort())
    expect(note).to_contain_text("연결이 끊겨 멈춘 화면입니다")
    scan(web, sheets[0], "P5")
    expect(column(tab, "P2").locator("a")).to_have_count(1)
    tab.unroute("**/process-board/*")
    expect(column(tab, "P5").locator("a")).to_have_text([sheets[0]])
    expect(note).to_be_empty()
    # 서버가 거절한 까닭이 있으면 연결이 끊겼다고 하지 않고 그 까닭을 보인다.
    tab.route("**/process-board/*", lambda route: route.fulfill(status=401, json={"message": "인증이 필요합니다."}))
    expect(note).to_have_text("인증이 필요합니다. 현황은 멈춰 있습니다.")
    tab.unroute("**/process-board/*")
    expect(note).to_be_empty()
    # 빼기를 묻는 창도 갱신 때문에 닫히지 않는다.
    scan(web, sheets[1], "P2")
    tab.locator(".takeOut").click()
    scan(web, sheets[2], "P2")
    expect(column(tab, "P2").locator("a")).to_have_count(2)
    expect(tab.locator("#deleteDialog")).to_be_visible()
    tab.keyboard.press("Escape")
    # 보이지 않는 탭에서는 쉬고, 돌아오면 바로 묻는다.
    asked = []
    tab.on("request", lambda request: asked.append(request.url) if "process-board" in request.url else None)
    hide = "value=>{Object.defineProperty(document,'hidden',{value,configurable:true});document.dispatchEvent(new Event('visibilitychange'))}"
    tab.evaluate(hide, True)
    tab.wait_for_timeout(2500)
    asked.clear()
    tab.wait_for_timeout(2500)
    assert asked == []
    scan(web, sheets[2], "P1")
    tab.evaluate(hide, False)
    expect(column(tab, "P1").locator("a")).to_have_text([sheets[2]], timeout=1000)
    # 다른 탭으로 가면 더 묻지 않는다.
    tab.locator("#specNav").click()
    expect(tab.locator("h1")).to_contain_text("사양서")
    asked.clear()
    tab.wait_for_timeout(2500)
    assert asked == []


def test_other_screens(tab, db, sheets, web):  # noqa: F811
    place = tab.locator(".specPlace")
    tab.goto(f"{web}/#specs/1")
    expect(place).to_contain_text("아직 찍지 않았습니다")
    expect(tab.locator(".specModels .drop")).to_have_count(2)
    # 열어 둔 사이 공정에서 찍히면 모델을 뺀 저장은 막고 까닭을 알린다.
    scan(web, sheets[0], "P2")
    db.execute("UPDATE process_place SET entered='2026-12-31T15:05:00Z'")
    tab.once("dialog", lambda dialog: dialog.accept())
    tab.locator(".specModels .drop").first.click()
    tab.locator(".save").click()
    expect(tab.locator(".specTools [role=status]")).to_contain_text("모델을 더하거나 빼거나 수량을 바꿀 수 없습니다")
    tab.once("dialog", lambda dialog: dialog.accept())
    tab.reload()
    expect(place).to_contain_text("도금 2027-01-01 00:05")
    expect(tab.locator(".bring")).to_be_disabled()
    expect(tab.locator(".specModels .drop")).to_have_count(0)
    expect(tab.locator('.specModels [data-key="quantity"], .specModels [data-key="kit"]')).to_have_count(0)
    expect(tab.locator(".specNotes")).to_contain_text("모델과 수량은 바꿀 수 없습니다")
    # 나머지 칸은 고쳐 저장한다.
    tab.locator('.specModels [data-line="0"] [data-key="finish"]').fill("금도금")
    tab.locator(".save").click()
    expect(tab.locator(".specTools [role=status]")).to_have_text("저장했습니다.")
    expect(tab.locator(".bring")).to_be_disabled()
    # 삭제는 까닭을 알리고 막는다.
    tab.locator(".deleteRecord").click()
    expect(tab.locator("#deleteDialog")).to_contain_text("공정에서 찍은 기록이 있는 사양서는 삭제할 수 없습니다.")
    expect(tab.locator("#deleteDialog .confirmDelete")).to_have_count(0)
    tab.keyboard.press("Escape")
    # 수주 상세에도 보인다.
    tab.locator(".specOrders a").first.click()
    expect(tab.locator("#orderForm td.name").first).to_contain_text(f"사양서 {sheets[0]} ↗ 도금 2027-01-01 00:05")
    scan(web, sheets[0], "P2")
    tab.goto(f"{web}/#process")
    tab.reload()
    expect(column(tab, "P2").locator("small")).to_have_text("01-01 00:05")
    # 잘못 찍은 것을 빼면 모델을 다시 바꿀 수 있고 삭제는 그대로 막는다.
    choose(tab, "P2")
    tab.locator(".takeOut").click()
    tab.locator("#deleteDialog .confirmDelete").click()
    expect(result(tab)).to_contain_text("도금에서 뺐습니다.")
    tab.goto(f"{web}/#specs/1")
    expect(place).to_contain_text("공정에서 뺐습니다")
    expect(tab.locator(".bring")).to_be_enabled()
    expect(tab.locator(".specModels .drop")).to_have_count(2)
    tab.locator(".deleteRecord").click()
    expect(tab.locator("#deleteDialog")).to_contain_text("공정에서 찍은 기록이 있는 사양서는 삭제할 수 없습니다.")
