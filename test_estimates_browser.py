"""견적서 화면. 표를 저장하고 제품과 수주 모델을 불러와 완료하고 새 리비전을 쓰는 흐름과 다른 곳에서 먼저 바꾼 때."""
import re

import pytest

import app
import identity
from conftest import desk_value, finish_analysis, handoff_data

expect = pytest.importorskip("playwright.sync_api").expect

from test_estimate import change, finish_reanalysis, row, save, sheet_of, status  # noqa: E402
from test_late_reply import grid_cell, hold, settle, type_cell  # noqa: E402
from test_mail_sync import CHANNEL, external, sent_letter, submit  # noqa: E402,F401
from test_order import model, order_from, quote_models  # noqa: E402
from test_product_dialog import page  # noqa: E402,F401
from test_spec_page import wait_for  # noqa: E402

pytestmark = pytest.mark.browser
both = pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)


@pytest.fixture
def desk(page, web, db):  # noqa: F811
    """견적서 1은 견적요청 1로 만들었고 제품 1과 3이 두 줄에 있다. 물음에는 page.agree대로 답하고, 뜬 글과 화면 오류를 모아 둔다."""
    app.create_estimate(db, handoff_data(db, 1))
    change(db, "start")
    page.agree, page.asked, page.errors = True, [], []

    def answer(dialog):
        page.asked.append(dialog.message)
        dialog.accept() if page.agree else dialog.dismiss()

    page.on("dialog", answer)
    page.on("pageerror", lambda error: page.errors.append(str(error)))
    page.set_default_timeout(8000)

    def visit(route):
        page.goto("about:blank")
        page.goto(f"{web}/#{route}")
        expect(page.locator("#app h1, .mailbar").first).to_be_visible()

    page.visit = visit
    yield page
    assert not page.errors


def said(page):  # noqa: F811
    return page.locator("#sheetForm footer [role=status]")


def state(page):  # noqa: F811
    return page.locator("#estimateState em")


def choose(page, name):  # noqa: F811
    """상태 단추의 메뉴에서 고른다. 화면이 움직이면 메뉴가 닫히므로 다 움직인 뒤에 누른다."""
    page.locator("#estimateState [data-estimate]").scroll_into_view_if_needed()
    settle(page)
    page.locator("#estimateState [data-estimate]").click()
    expect(page.get_by_role("menuitem")).to_have_text([name])
    page.get_by_role("menuitem").click()


@both
def test_saved_somewhere_else_first(desk, db):
    """다른 곳에서 먼저 저장했으면 적은 값을 두고 최신 내용을 보는 길 둘을 보인다. 버리겠다고 해야 최신 내용을 연다."""
    desk.visit("quote/1")
    save(db, [row(model="먼저 저장한 보드")])
    type_cell(desk, "적던 보드")
    desk.locator("#sheetForm [name=notice]").fill("적던 안내")
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_contain_text("입력한 값은 이 화면에 남아 있습니다.")
    link = said(desk).get_by_role("link", name="최신 내용 확인 (새 탭)")
    expect(link).to_have_attribute("href", "#quote/1")
    expect(link).to_have_attribute("target", "_blank")
    reopen = said(desk).get_by_role("link", name="최신 내용으로 다시 열기")
    desk.agree = False
    reopen.click()
    assert desk.asked == ["이 화면에 입력한 값을 버리고 최신 내용을 열까요?"]
    expect(grid_cell(desk)).to_have_text("적던 보드")
    expect(desk.locator("#sheetForm [name=notice]")).to_have_value("적던 안내")
    assert desk_value(desk, "desk=>desk.unsaved()") and sheet_of(db)["rows"][0]["cells"]["model"] == "먼저 저장한 보드"
    desk.agree = True
    reopen.click()
    expect(grid_cell(desk)).to_have_text("먼저 저장한 보드")
    expect(desk.locator("#sheetForm [name=notice]")).to_have_value("")
    type_cell(desk, "다시 적은 보드")
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_have_text("저장했습니다.")


@both
def test_saving_keeps_the_sheet(desk, db):
    """저장하면 표를 다시 그리지 않고 상태만 바꾼다. 고른 칸과 되돌리기가 남고 이어서 저장할 수 있다."""
    desk.visit("quote/1")
    expect(state(desk)).to_have_text("작성 중")
    type_cell(desk, "첫 이름")
    grid_cell(desk, "note").click()
    desk.locator(".gridArea").evaluate("area=>{area.dataset.same='그대로'}")
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_have_text("저장했습니다.")
    expect(state(desk)).to_have_text("작성 중")
    expect(desk.locator(".gridArea")).to_have_attribute("data-same", "그대로")
    expect(desk.locator(".gridArea textarea")).to_have_attribute("aria-label", "1번 줄 특이사항")
    expect(desk.locator("#sheetProducts .chips button").first).to_contain_text("첫 이름")
    assert not desk_value(desk, "desk=>desk.unsaved()")
    desk.locator(".gridTools [data-act=undo]").click()
    expect(grid_cell(desk)).to_have_text("제어")
    assert desk_value(desk, "desk=>desk.unsaved()") is True
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_have_text("저장했습니다.")
    assert sheet_of(db)["rows"][0]["cells"]["model"] == "제어"


@both
@pytest.mark.parametrize("find,hit", [(".findRow", '[data-product="3"]'), (".findOrder", "[data-order-model]")])
def test_line_added_while_saving(desk, db, find, hit):
    button = "저장"
    """저장하는 동안 찾기 창으로 넣은 줄은 남고, 아직 저장하지 않았다고 알린다. 다시 저장하면 함께 저장된다."""
    order_from(db, None, model("전원", quantity=40))
    finish_analysis(db)
    desk.visit("quote/1")
    type_cell(desk, "적은 보드")
    held = hold(desk, "**/estimate-sheet")
    desk.locator("#sheetForm footer").get_by_role("button", name=button, exact=True).click()
    wait_for(desk, held)
    desk.locator(find).click()
    desk.locator(f"#finder {hit}").click()
    expect(desk.locator("#finder [role=status]")).to_contain_text("3번 줄에 넣었습니다.")
    desk.locator("#finder .productActions button").click()
    held[0].continue_()
    expect(said(desk)).to_have_text("저장했습니다. 저장하는 동안 바뀐 내용은 아직 저장하지 않았습니다. 다시 저장해 주세요.")
    expect(state(desk)).to_have_text("작성 중")
    models = desk.locator(".grid [data-key=model]")
    expect(models.nth(2)).to_have_text("전원")
    assert desk_value(desk, "desk=>desk.unsaved()") is True and [line["cells"]["model"] for line in sheet_of(db)["rows"]] == ["적은 보드", "전원"]
    desk.agree = False
    desk.evaluate("location.hash='estimates'")
    expect(desk).to_have_url(desk.url.split("#")[0] + "#quote/1")
    assert desk.asked == ["저장하지 않은 내용이 있습니다. 저장하지 않고 나갈까요?"]
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_have_text("저장했습니다.")
    expect(models.nth(2)).to_have_text("전원")
    assert not desk_value(desk, "desk=>desk.unsaved()") and [line["cells"]["model"] for line in sheet_of(db)["rows"]] == ["적은 보드", "전원", "전원"]


def test_draft_print_rejected(desk, db):
    desk.visit("quote/1")
    type_cell(desk, "인쇄할 보드")
    expect(desk.locator("#openPrint")).to_have_count(0)
    assert desk.request.get(desk.url.split("#")[0]+"documents/estimate/1/1/print").status == 409
    expect(grid_cell(desk)).to_have_text("인쇄할 보드")


def test_finder_goes_to_the_last_line(desk, db):
    """제품과 수주 모델 찾기는 넣은 뒤에도 열려 있고, 닫으면 마지막에 넣은 줄로 간다. 넣지 않고 닫으면 그 자리에 있다."""
    order_from(db, None, model("발주한 보드", quantity=40))
    finish_analysis(db)
    desk.visit("quote/1")
    finder, at = desk.locator("#finder"), desk.locator(".gridArea textarea")
    grid_cell(desk, "note").click()
    desk.locator(".findRow").click()
    finder.locator(".productActions button").click()
    expect(finder).to_be_hidden()
    expect(at).to_have_attribute("aria-label", "1번 줄 특이사항")
    desk.locator(".findRow").click()
    for product, line in (("3", 3), ("1", 4)):
        finder.locator(f'[data-product="{product}"]').click()
        expect(finder.locator("[role=status]")).to_contain_text(f"사양을 {line}번 줄에 넣었습니다.")
    expect(finder).to_be_visible()
    finder.locator(".productActions button").click()
    expect(at).to_have_attribute("aria-label", "4번 줄 PCS")
    expect(desk.locator('.grid [data-r="3"][data-key=model]')).to_have_text("제어")
    desk.locator(".findOrder").click()
    finder.locator("[data-order-model]").click()
    expect(finder.locator("em")).to_have_text("이미 들어 있음")
    finder.locator(".productActions button").click()
    expect(at).to_have_attribute("aria-label", "5번 줄 단가")
    expect(desk.locator("#sheetProducts .chips button")).to_have_count(5)
    desk.locator("#sheetForm [type=submit]").click()
    expect(desk.locator("#orderLinks a[href='#orders/1']")).to_be_visible()


def test_full_sheet(desk, db):
    save(db, [row(model=f"보드 {n}") for n in range(300)])
    desk.visit("quote/1")
    desk.locator(".findRow").click()
    desk.locator('#finder [data-product="1"]').click()
    expect(desk.locator("#finder [role=status]")).to_have_text("견적서는 300줄까지 쓸 수 있습니다.")
    desk.locator("#finder .productActions button").click()
    assert not desk_value(desk, "desk=>desk.unsaved()")


@both
def test_orders_follow_the_saved_sheet(desk, db):
    """불러온 줄을 지우고 저장하면 아래의 수주도 새로 그려 연결이 끊긴 것을 보인다."""
    order_from(db, None, model("발주한 보드"), model("다른 보드"))
    finish_analysis(db)
    eid = quote_models(db, 1, 2)
    desk.visit(f"quote/{eid}")
    linked = desk.locator("#orderLinks")
    expect(linked.locator("em")).to_have_text("대기 2")
    grid_cell(desk).click()
    desk.locator(".gridTools [data-act=remove]").click()
    expect(linked.locator("em")).to_have_text("대기 2")
    desk.locator("#sheetForm [type=submit]").click()
    expect(linked.locator("em")).to_have_text("대기 1")
    desk.locator(".gridTools [data-act=remove]").click()
    desk.locator("#sheetForm [type=submit]").click()
    expect(linked).to_be_empty()


def posts(page):  # noqa: F811
    """이제부터 서버로 보낸 요청의 이름을 모은다."""
    sent = []
    page.on("request", lambda request: sent.append(request.url.split("/")[-1]) if request.method == "POST" else None)
    return sent


FULL = dict(layers="4", pcs=100, kit=10, price=1000)


@both
def test_save_and_complete(desk, db):
    """고친 것을 한 번에 저장하고 발행하면 마지막으로 고친 단가가 리비전에 남는다. 빠진 값이 있으면 까닭을 보이고 누를 수 없다."""
    save(db, [row(model="보드", **{**FULL, "price": ""})])
    desk.visit("quote/1")
    complete = desk.locator("[data-act=complete]")
    expect(complete).to_have_text("저장하고 발행")
    expect(complete).to_be_disabled()
    expect(desk.locator("#completeNote")).to_contain_text("빠진 값을 입력해 주세요")
    save(db, [row(model="보드", **FULL)])
    finish_reanalysis(db)
    desk.visit("quote/1")
    type_cell(desk, "2500", "price")
    sent, held = posts(desk), hold(desk, "**/estimate-sheet")
    complete.click()
    wait_for(desk, held)
    # 저장하는 동안 다시 눌러도 요청은 하나씩이다.
    complete.evaluate("button=>button.click()")
    held[0].continue_()
    expect(state(desk)).to_have_text("발행 완료")
    assert desk.asked == ["발행하면 이 내용이 R1로 남고 고칠 수 없습니다. 발행할까요?"]
    assert sent == ["estimate-sheet", "estimate-status"]
    assert db.execute("SELECT revision,sheet->'rows'->0->'cells'->>'price' FROM quote_revision").fetchall() == [(1, "2500")]
    for _ in range(2):
        with desk.expect_popup() as opened:
            desk.locator(".printLink").first.click()
        paper = opened.value
        expect(paper.locator("#papers")).to_be_visible()
        expect(paper.locator(".printBar button").first).to_be_enabled()
        assert paper.pdf().startswith(b"%PDF")
        paper.close()



@pytest.mark.parametrize("why", ["먼저 저장함", "줄이 더해짐", "떠남", "완료 실패"])
def test_saved_but_not_completed(desk, db, why):
    """저장하지 못했거나 그사이 더 바뀌었거나 떠났으면 완료를 보내지 않는다. 저장만 되었으면 그렇게 알린다."""
    save(db, [row(model="보드", **FULL)])
    finish_reanalysis(db)
    desk.visit("quote/1")
    number = db.execute("SELECT number FROM estimate").fetchone()[0]
    number = number or "초안 #1"
    if why == "먼저 저장함":
        save(db, [row(model="먼저 저장한 보드", **FULL)])
    type_cell(desk, "1500", "price")
    sent, held = posts(desk), hold(desk, "**/estimate-sheet")
    if why == "완료 실패":
        desk.route("**/estimate-status", lambda route: route.fulfill(status=409, json={"message": "완료할 수 없습니다."}))
    desk.locator("[data-act=complete]").click()
    wait_for(desk, held)
    if why == "줄이 더해짐":
        desk.locator(".findRow").click()
        desk.locator('#finder [data-product="3"]').click()
        desk.locator("#finder .productActions button").click()
    if why == "떠남":
        desk.evaluate("location.hash='estimates'")
        expect(desk.locator("#app h1")).to_contain_text("견적서 목록")
    if why in ("떠남", "완료 실패"):
        with desk.expect_event("dialog"):
            held[0].continue_()
    else:
        held[0].continue_()
    if why == "먼저 저장함":
        expect(said(desk)).to_contain_text("입력한 값은 이 화면에 남아 있습니다.")
        expect(grid_cell(desk, "price")).to_have_text("1,500")
    elif why == "줄이 더해짐":
        expect(said(desk)).to_have_text("저장했습니다. 저장하는 동안 바뀐 내용은 아직 저장하지 않았습니다. 다시 저장해 주세요.")
    else:
        assert desk.asked[-1] == (f"{number} 견적서를 저장했지만 완료하지 않았습니다." if why == "떠남" else "저장했지만 완료하지 못했습니다. 완료할 수 없습니다.")
    settle(desk)
    assert sent == ["estimate-sheet"] + ["estimate-status"] * (why == "완료 실패") and status(db) == "작성 중"
    assert sheet_of(db)["rows"][0]["cells"]["model" if why == "먼저 저장함" else "price"] == ("먼저 저장한 보드" if why == "먼저 저장함" else "1500")
    if why != "떠남":
        expect(state(desk)).to_have_text("작성 중")
        expect(desk.locator("[data-act=copy]")).to_be_enabled()


@both
def test_from_complete_to_next_revision(desk, db):
    """완료하고 발신한 뒤 새 리비전을 쓴다. 쓰던 리비전은 물어보고 버리며, 앞 리비전은 그대로 볼 수 있다."""
    save(db, [row(model="보드", layers="4", pcs=100, kit=10, price=1000, memo="쓰는 사람만 보는 글")])
    finish_reanalysis(db)
    desk.visit("quote/1")
    act = desk.locator("#estimateActions [data-act]")
    desk.agree = False
    desk.locator("[data-act=complete]").click()
    assert desk.asked.pop() == "발행하면 이 내용이 R1로 남고 고칠 수 없습니다. 발행할까요?" and status(db) == "작성 중"
    desk.agree = True
    desk.locator("[data-act=complete]").click()
    expect(state(desk)).to_have_text("발행 완료")
    expect(desk.locator("#estimateState button")).to_have_count(0)
    expect(desk.locator("#sheetForm")).to_have_count(0)
    expect(desk.locator(".detail")).to_contain_text("쓰는 사람만 보는 글")
    expect(act).to_have_text(["개정 시작", "새 견적으로 복사"])
    desk.locator('[data-send-revision="1/1"]').click()
    expect(state(desk)).to_have_text("발송 완료")
    expect(act).to_have_text(["개정 시작", "새 견적으로 복사"])
    act.filter(has_text="개정 시작").click()
    expect(state(desk)).to_have_text("작성 중")
    expect(desk.locator(".detail footer b").first).to_have_text("R1 개정 중")
    type_cell(desk, "버릴 보드")
    desk.asked.clear()
    desk.agree = False
    choose(desk, "개정 폐기")
    assert desk.asked == ["저장하지 않은 내용은 사라집니다. 작성하던 새 리비전을 버리고 앞 리비전으로 돌아갈까요?"]
    expect(grid_cell(desk)).to_have_text("버릴 보드")
    desk.agree = True
    choose(desk, "개정 폐기")
    expect(state(desk)).to_have_text("발송 완료")
    expect(desk.locator('.sheetItems [data-line="0"] [data-key=model]')).to_have_text("보드")
    desk.locator('#revisions a[href="#quote/1/1"]').click()
    expect(desk.locator("#app h1")).to_have_text("견적서 R1")
    expect(desk.locator("#app h2")).to_contain_text("발송 완료")
    expect(desk.locator(".printLink")).to_have_attribute("href", "#quote-print/1/1")


def undo_send(page, revision, why):  # noqa: F811
    """리비전 표의 [되돌리기]를 눌러 사유를 적고 보낸다."""
    page.locator(f'[data-unsend*="/{revision}/"]').click()
    page.locator("#cancelDialog textarea").fill(why)
    page.locator("#cancelDialog button").last.click()


@both
def test_undo_send(desk, db):
    """잘못 누른 발신 기록을 사유를 적고 되돌린다. 다시 보내고 또 되돌려도 사유가 모두 보이고, 다른 화면에서 먼저 바꿨으면 알린다."""
    save(db, [row(model="보드", pcs=100, kit=10, price=1000)])
    finish_reanalysis(db)
    change(db, "complete")
    desk.visit("quote/1")
    dialog, submit = desk.locator("#cancelDialog"), desk.locator("#cancelDialog button").last
    revisions, undone = desk.locator("#revisions"), desk.get_by_role("button", name="R1 정정 사유 보기")
    expect(revisions.locator("[data-unsend]")).to_have_count(0)
    desk.locator('[data-send-revision="1/1"]').click()
    assert desk.asked.pop().startswith("R1을 고객에게")
    expect(state(desk)).to_have_text("발송 완료")
    # 사유를 적지 않으면 보내지 않고, 닫으면 그대로다.
    desk.get_by_role("button", name="R1 발송 #1 정정").click()
    expect(dialog.locator("h2")).to_have_text("발송 기록 정정")
    expect(dialog.locator("label span")).to_have_text("정정 사유")
    expect(dialog.locator("b")).to_contain_text("R1 · ")
    expect(dialog.locator(".warning")).to_be_empty()
    submit.click()
    expect(dialog).to_be_visible()
    dialog.locator("button").first.click()
    assert status(db) == "발송 완료"
    undo_send(desk, 1, "<b>잘못</b> 누름")
    expect(dialog).to_be_hidden()
    expect(state(desk)).to_have_text("발행 완료")
    expect(revisions.locator("tr").nth(1)).to_contain_text("정정 이력")
    expect(undone).to_be_focused()
    expect(desk.locator("#estimateActions [data-act]")).to_have_text(["개정 시작", "새 견적으로 복사"])
    desk.locator('[data-send-revision="1/1"]').click()
    expect(state(desk)).to_have_text("발송 완료")
    # 창을 연 사이 다른 화면이 되돌리고 다시 보냈다.
    desk.locator("[data-unsend]").click()
    change(db, "unsend", revision=1, send_id=2, orders=[], reason="다른 화면")
    change(db, "send")
    db.execute("UPDATE estimate_revision SET sent='2026-01-02 03:04:05'")
    dialog.locator("textarea").fill("옛 화면")
    submit.click()
    expect(dialog.locator("small")).to_contain_text("먼저 바꿨습니다")
    assert db.execute("SELECT count(*) FROM quote_unsend").fetchone() == (2,) and status(db) == "발송 완료"
    desk.visit("quote/1/1")
    undo_send(desk, 1, "두 번째")
    expect(desk.locator("#app h2")).to_contain_text("발행 완료")
    undone.click()
    expect(dialog.locator("h2")).to_have_text("정정 사유")
    shown = dialog.locator("p").inner_text().split("\n\n")
    assert [text.split("\n")[-1] for text in shown] == ["<b>잘못</b> 누름", "다른 화면", "두 번째"] and "발송 #3" in shown[2]


def test_undo_send_with_new_order(desk, db):
    """창을 연 뒤 다른 화면이 같은 리비전으로 발주를 올렸으면 되돌리지 않고 새 번호를 보여 준다. 사유는 남고, 확인하고 다시 누르면 되돌린다."""
    save(db, [row(model="보드", pcs=100, price=1000)])
    finish_reanalysis(db)
    for action in ("complete", "send"):
        change(db, action)
    dialog, submit = desk.locator("#cancelDialog"), desk.locator("#cancelDialog button").last
    desk.visit("quote/1")
    desk.locator("[data-unsend]").click()
    expect(dialog.locator(".warning")).to_be_empty()
    line, = app.estimate_models(db, 1)["models"]
    for _ in range(2):
        order_from(db, 1, {**line, "product": line["product_id"], "initial": line["spec"], "due_date": None})
    numbers = ", ".join(number for number, in db.execute("SELECT number FROM sales_order ORDER BY id DESC"))
    dialog.locator("textarea").fill("잘못 누름")
    submit.click()
    expect(dialog.locator("small")).to_have_text(f"이 리비전으로 올린 발주가 더 있어 되돌리지 않았습니다: {numbers}. 발주 번호를 확인하고 다시 눌러 주세요.")
    expect(dialog.locator(".warning")).to_have_text(f"이 리비전으로 올린 발주가 있습니다: {numbers}. 발주는 바뀌지 않습니다.")
    expect(dialog.locator("textarea")).to_have_value("잘못 누름")
    assert status(db) == "발송 완료" and not db.execute("SELECT 1 FROM quote_unsend").fetchone()
    # 답을 기다리는 사이 창을 닫고 다른 창을 열었으면 까닭만 알리고 그 창의 글은 바꾸지 않는다.
    dialog.locator("button").first.click()
    held = hold(desk, "**/estimate-status")
    undo_send(desk, 1, "닫은 창")
    wait_for(desk, held)
    dialog.locator("button").first.click()
    desk.locator("[data-unsend]").click()
    held[0].continue_()
    desk.wait_for_function("() => !document.querySelector('#cancelDialog button:last-child').disabled")
    assert "발주가 더 있어" in desk.asked[-1]
    expect(dialog.locator(".warning")).to_be_empty()
    dialog.locator("textarea").fill("확인하고 되돌림")
    submit.click()
    expect(dialog.locator(".warning")).to_contain_text(numbers)
    submit.click()
    expect(dialog).to_be_hidden()
    expect(state(desk)).to_have_text("발행 완료")
    expect(desk.locator(".linkedOrders a[href='#orders/1']")).to_be_visible()
    assert db.execute("SELECT reason FROM quote_unsend").fetchall() == [("확인하고 되돌림",)]


def test_undo_send_while_writing(desk, db):
    """새 리비전을 적는 중에도 앞 리비전의 기록을 되돌린다. 저장하지 않은 것이 있으면 먼저 저장하라고 알리고, 답을 기다리는 동안 적은 값도 남는다."""
    order_from(db, None, model("보드"))
    finish_analysis(db)
    eid = quote_models(db, 1)
    save(db, [{**line, "cells": {**line["cells"], "price": "1000"}} for line in sheet_of(db, eid)["rows"]], eid)
    change(db, "complete", eid=eid)
    change(db, "send", eid=eid)
    order_from(db, eid, {**(line := app.estimate_models(db, eid)["models"][0]), "product": line["product_id"], "initial": line["spec"], "due_date": None})
    change(db, "revise", eid=eid)
    desk.visit(f"quote/{eid}")
    type_cell(desk, "저장 전")
    desk.locator("[data-unsend]").click()
    assert desk.asked == ["저장하지 않은 내용이 있습니다. 먼저 저장해 주세요."]
    expect(desk.locator("#cancelDialog")).to_be_hidden()
    expect(grid_cell(desk)).to_have_text("저장 전")
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_have_text("저장했습니다.")
    held = hold(desk, "**/estimate-status")
    undo_send(desk, 1, "잘못 누름")
    expect(desk.locator("#cancelDialog .warning")).to_have_text(re.compile(r"^이 리비전으로 올린 발주가 있습니다: SO-\d{6}0002\. 발주는 바뀌지 않습니다\.$"))
    wait_for(desk, held)
    desk.keyboard.press("Escape")
    type_cell(desk, "기다리며 적음")
    held.pop().continue_()
    expect(desk.locator("#revisions .why")).to_have_text("정정 이력")
    expect(desk.locator("[data-unsend]")).to_have_count(0)
    expect(grid_cell(desk)).to_have_text("기다리며 적음")
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_have_text("저장했습니다.")
    assert status(db, eid) == "작성 중" and db.execute("SELECT sheet#>>'{rows,0,cells,model}' FROM estimate WHERE id=%s", (eid,)).fetchone() == ("기다리며 적음",)
    assert db.execute("SELECT estimate_id,revision FROM order_model WHERE order_id=2").fetchall() == [(eid, 1)]
    # 발주를 올리지 않은 리비전 2를 되돌릴 때는 리비전 1의 발주를 알리지 않는다.
    finish_reanalysis(db, eid)
    change(db, "complete", eid=eid)
    change(db, "send", eid=eid)
    desk.reload()
    desk.locator('[data-unsend*="/2/"]').click()
    expect(desk.locator("#cancelDialog b")).to_contain_text("R2 · ")
    expect(desk.locator("#cancelDialog .warning")).to_be_empty()


def test_revision_to_order_after_undo(desk, db, monkeypatch):
    """리비전 1의 발신을 되돌리면 발주로 불러올 때 리비전 2가 먼저 골라진다. 견적서 권한이 없으면 사유만 볼 수 있다."""
    save(db, [row(model="첫 번째", pcs=100, price=1000)])
    finish_reanalysis(db)
    for action in ("complete", "send", "revise"):
        change(db, action)
    save(db, [row(model="두 번째", pcs=100, price=1000)])
    finish_reanalysis(db)
    change(db, "complete")

    def first_choice():
        desk.visit("orders/new?customer=1")
        desk.locator("#findEstimate").click()
        labels = desk.locator("#finder .hit option").all_inner_texts()
        return desk.locator("#finder .hit select").input_value(), labels

    assert first_choice() == ("1", ["R2 (보내지 않음)", "R1"])
    desk.visit("quote/1")
    undo_send(desk, 1, "잘못 누름")
    expect(desk.locator("#revisions .why")).to_have_text("정정 이력")
    assert first_choice() == ("2", ["R2 (보내지 않음)", "R1 (보내지 않음)"])
    change(db, "send")
    monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(identity.DEFAULT_USER.actor_id, "독자", set()))
    desk.visit("quote/1")
    expect(state(desk)).to_have_text("발송 완료")
    expect(desk.locator("[data-unsend]")).to_have_count(0)
    desk.locator("#revisions .why").click()
    expect(desk.locator("#cancelDialog p")).to_contain_text("잘못 누름")


@both
def test_cancel_and_resume(desk, db):
    """영업이 쓰던 견적을 사유와 함께 취소하고 같은 번호로 재개한다."""
    desk.visit("quote/1")
    type_cell(desk, "적던 보드")
    desk.agree = False
    choose(desk, "취소")
    expect(grid_cell(desk)).to_have_text("적던 보드")
    desk.agree = True
    choose(desk, "취소")
    dialog = desk.locator("#cancelDialog")
    dialog.locator("textarea").fill("중복")
    dialog.locator("button").last.click()
    expect(state(desk)).to_have_text("취소")
    desk.locator("#estimateState .why").click()
    expect(dialog.locator("p")).to_have_text("중복")
    dialog.locator("button").first.click()
    choose(desk, "재개")
    expect(state(desk)).to_have_text("작성 중")
    expect(grid_cell(desk)).to_have_text("제어")


@both
@pytest.mark.parametrize("why", ["완료", "조회 전용"])
def test_reading_only(desk, db, monkeypatch, why):
    """고칠 수 없는 견적서에서도 제품 사양을 펴 보고 그 줄로 간다. 연결된 메일과 제품을 넣는 단추는 없다."""
    if why == "완료":
        save(db, [row(model="제어", product=1, pcs=10, kit=10, price=1000), row(model="적기만 한 보드", pcs=5, kit=5, price=10)])
        finish_reanalysis(db)
        change(db, "complete")
    else:
        monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(identity.DEFAULT_USER.actor_id, "독자", set()))
    desk.visit("quote/1")
    expect(desk.locator("#sheetForm, .findRow, .findOrder")).to_have_count(0)
    expect(desk.locator("#estimateActions [data-act]")).to_have_count(2 if why == "완료" else 0)
    expect(desk.locator("#estimateActions small")).to_contain_text("발행한 견적서는 고칠 수 없습니다." if why == "완료" else "조회 전용입니다.")
    chips, bubble = desk.locator("#sheetProducts .chips button"), desk.locator("#specBubble")
    expect(chips).to_have_count(2)
    chips.nth(0).click()
    expect(bubble).to_contain_text("CTRL · 견적서에 저장된 품목 사양")
    expect(bubble).to_contain_text("FR-4")
    desk.keyboard.press("Escape")
    expect(bubble).to_be_hidden()
    chips.nth(1).click()
    expect(bubble).to_contain_text("견적서에 저장된 품목 사양" if why == "완료" else "PWR")
    bubble.get_by_role("button", name="2번 줄로").click()
    expect(bubble).to_be_hidden()
    expect(desk.locator(".sheetItems .spotted")).to_have_attribute("data-line", "1")


@both
def test_old_kit_estimate(page, web, db, kit_estimate):  # noqa: F811
    """이전에 만든 키트 견적서는 단가와 수량을 고치고, 뺀 키트를 다시 넣으면 적었던 값이 돌아온다."""
    desk = page
    change(db, "start", eid=kit_estimate)
    desk.goto("about:blank")
    desk.goto(f"{web}/#quote/{kit_estimate}")
    rows, total = desk.locator("#pricing tbody tr"), desk.locator("#pricing .sum")
    expect(total).to_have_text("입력분 소계　0원")
    desk.get_by_label("1행 단가").fill("1500")
    desk.get_by_label("2행 단가").fill("100")
    expect(total).to_have_text("합계　183,000원")
    rows.nth(1).locator("[data-index]").click()
    expect(rows).to_have_count(1)
    desk.locator("#addKit").click()
    expect(desk.get_by_label("2행 키트 수량")).to_have_value("30")
    desk.get_by_label("2행 단가").fill("200")
    desk.locator("#pricing [type=submit]").click()
    expect(desk.locator("#pricing [role=status]")).to_have_text("저장했습니다.")
    expect(total).to_have_text("합계　186,000원")
    choose(desk, "취소")
    desk.locator("#cancelDialog textarea").fill("키트 중복")
    desk.locator("#cancelDialog button").last.click()
    expect(desk.locator("#pricing [role=status]")).to_have_text("취소한 견적서입니다. 재개하면 이어서 고칠 수 있습니다.")
    expect(desk.get_by_label("1행 단가")).to_be_disabled()
    desk.goto(f"{web}/#estimates")
    line = desk.locator("#list tr", has=desk.locator(f'a[href="#quote/{kit_estimate}"]'))
    expect(line).to_contain_text("186,000원")
    expect(line.locator(".state em")).to_have_text("취소")


@both
def test_new_estimate_from_the_list(desk, db):
    """목록에서 고객사만 골라 빈 견적서를 만든다. 이미 의뢰한 요청에서는 연결된 견적서를 연다."""
    desk.visit("estimates")
    expect(desk.locator("#app h1")).to_have_text("견적서 목록 1")
    desk.locator("#newEstimate").click()
    desk.locator('#finder [data-customer="2"]').click()
    expect(desk.locator("#app h2")).to_contain_text("다른 고객")
    expect(desk.locator(".detail")).to_contain_text("원본 메일 없이 작성한 견적서")
    desk.visit("quote/1/analysis")
    expect(desk.locator("#issue")).to_have_count(0)
    desk.locator('.detail footer a[href="#quote/1"]').click()
    expect(grid_cell(desk)).to_have_text("제어")
    expect(desk).to_have_url(desk.url.split("#")[0] + "#quote/1")
    assert db.execute("SELECT customer_id,quote_id FROM estimate ORDER BY id").fetchall() == [(None, 1), (2, None)]
    desk.visit("estimates")
    expect(desk.locator("#app h1")).to_have_text("견적서 목록 2")
    desk.locator(".search input").fill("다른 고객")
    expect(desk.locator('#list td a[href="#quote/2"]')).to_be_visible()
    expect(desk.locator('#list td a[href="#quote/1"]')).to_have_count(0)


@both
def test_estimates_on_other_screens(desk, db):
    """메일과 발주 화면에도 견적서가 이어진다. 발주에는 같은 고객사의 완료한 견적서만 불러올 수 있다."""
    save(db, [row(model="보드", pcs=100, kit=10, price=1000), row(model="다른 보드", pcs=5, kit=5, price=10)])
    finish_reanalysis(db)
    change(db, "complete")
    app.create_estimate(db, {"customer": 1})
    number, = db.execute("SELECT number FROM estimate WHERE id=1").fetchone()
    assert number is not None
    desk.visit("mail/1")
    linked = desk.locator(".linkedWork footer", has_text="최초 접수 메일")
    expect(linked.locator("a")).to_have_text(f"{number} ↗")
    expect(linked).to_contain_text("테스트 전자")
    expect(linked.locator("em")).to_have_text("발행 완료")
    finder, lines = desk.locator("#finder"), desk.locator("#orderForm [name=quantity]")
    desk.visit("orders/new?customer=1")
    desk.locator("#findEstimate").click()
    expect(finder.locator(".hit")).to_have_count(1)
    expect(finder.locator(".hit")).to_contain_text(number)
    expect(finder.locator(".hit")).to_contain_text("보드 외 1건")
    expect(finder.locator(".hit")).to_contain_text("2종")
    finder.locator("[data-estimate-id]").click()
    expect(lines).to_have_count(2)
    desk.visit("quote/1")
    desk.locator('.linkedOrders a[href="#orders/new?quote=1"]').click()
    expect(lines).to_have_count(2)


def test_external_mail_of_an_estimate(external, desk, db, web):  # noqa: F811
    """외부 메일을 쓸 때 관련 업무로 견적서를 고를 수 있고, 보낸 메일에는 그 견적서로 가는 길이 보인다."""
    import mail_sync

    number, = db.execute("SELECT number FROM estimate").fetchone()
    number = number or "초안 #1"
    desk.goto(f"{web}/#write")
    expect(desk.locator('.draft [name=work] option[value="quote_id/1"]')).to_contain_text(number)
    expect(desk.locator('.draft [name=work] option[value="estimate_id/1"]')).to_have_count(0)
    key = submit(web, quote_id=1)
    with mail_sync.claim(*CHANNEL) as job:
        mail_sync.finish(key, 1, "success")
    desk.visit(f"sent/{mail_sync.register(db, **sent_letter(job))}")
    for place in (".dispatch", ".detail"):
        expect(desk.locator(f'{place} a[href="#quote/1"]')).to_have_text(f"견적요청 {number}")


def test_estimate_extension_only(desk, db, monkeypatch):
    from backend.common.publication import Extension, Registry
    from browser_permissions import serve

    def edit(document, own, button):
        return {"value": {"points": [1] if button == "원복" else [4, 8]}}

    module = Extension(version=2, editor=edit, buttons=("위치", "원복"), validate=lambda *args: None)
    config = Registry(modules={"drawing": module})
    original = app.create_app
    monkeypatch.setattr(app, "create_app", lambda *args, **kw: original(*args, **kw, documents={"estimate": config}))
    with serve("/", "담당", identity.ALL_PERMISSIONS) as address:
        save(db, [row(model="보드", **FULL)])
        desk.goto(address+"#quote/1")
        button = desk.locator("#sheetForm fieldset").get_by_text("위치", exact=True)
        button.click()
        expect(said(desk)).to_contain_text("저장되지 않은 변경")
        assert db.execute("SELECT extensions FROM quote WHERE id=1").fetchone() == ({},)
        desk.locator("#sheetForm [type=submit]").click()
        expect(said(desk)).to_have_text("저장했습니다.")
        with desk.expect_response("**/editor/drawing"):
            button.click()
        expect(said(desk)).to_have_text("")
        desk.reload()
        button.click()
        expect(said(desk)).to_have_text("")
        assert db.execute("SELECT extensions FROM quote WHERE id=1").fetchone() == (
            {"drawing": {"version": 2, "value": {"points": [4, 8]}}},)

        # DB 기준 1 → 적용 2 → 원복 응답 대기 → 저장 시작 → 응답 1 → 저장 성공.
        db.execute("""UPDATE quote SET extensions='{"drawing":{"version":2,"value":{"points":[1]}}}' WHERE id=1""")
        desk.reload()
        button.click()
        expect(said(desk)).to_contain_text("저장되지 않은 변경")
        editor = hold(desk, "**/editor/drawing")
        submit = hold(desk, "**/estimate-sheet")
        desk.get_by_text("원복", exact=True).click()
        wait_for(desk, editor)
        send = desk.locator("#sheetForm [type=submit]")
        send.click()
        wait_for(desk, submit)
        assert submit[0].request.post_data_json["extensions"]["drawing"]["points"] == [4, 8]
        with desk.expect_response("**/editor/drawing"):
            editor[0].continue_()
        settle(desk)
        submit[0].continue_()
        expect(said(desk)).to_have_text("저장했습니다.")
        desk.get_by_text("원복", exact=True).click()
        expect(said(desk)).to_contain_text("저장되지 않은 변경")
        with desk.expect_request("**/estimate-sheet") as resent:
            send.click()
        assert resent.value.post_data_json["extensions"] == {"drawing": {"points": [1]}}
        expect(said(desk)).to_have_text("저장했습니다.")
        assert db.execute("SELECT extensions#>'{drawing,value,points}' FROM quote WHERE id=1").fetchone() == ([1],)
