"""공정 탭 화면 검사. 이 기기의 공정을 고르고 작지번호를 찍는다."""

import pytest

import process

expect = pytest.importorskip("playwright.sync_api").expect

from test_process import models, places, records, scan, sheets  # noqa: E402,F401
from test_product_dialog import page  # noqa: E402,F401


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
    tab.locator(".takeOut").click()
    # 묻는 중에 찍히면 창만 닫히고 빠지지 않는다.
    type_in(tab, sheets[0])
    expect(dialog).to_be_hidden()
    expect(box).to_be_focused()
    assert places(db) == [(1, "P1"), (2, "P2")]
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
