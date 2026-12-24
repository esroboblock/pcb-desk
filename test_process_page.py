"""공정 탭 화면 검사. 이 기기의 공정을 고르고 작지번호를 찍는다."""

import pytest

import identity
from backend.processes import service as process

expect = pytest.importorskip("playwright.sync_api").expect

from browser_permissions import serve  # noqa: E402
from test_history import reject  # noqa: E402
from test_process import models, places, records, scan, sheets  # noqa: E402,F401
from test_product_dialog import page  # noqa: E402,F401

pytestmark = pytest.mark.browser


@pytest.fixture
def tab(page, web, sheets):  # noqa: F811
    page.goto("about:blank")
    page.goto(f"{web}/#process")
    expect(page.locator(".board section")).to_have_count(5)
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
        expect(result(tab)).to_contain_text("기록하지 못했습니다. 다시 찍어 주세요.")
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
