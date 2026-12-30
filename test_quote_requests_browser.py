"""견적요청 화면. 메일에서 접수해 품목, 조합, 메모, 상태를 고치는 흐름과 다른 업무 화면에 보이는 요청."""
import pytest

import app
import identity

expect = pytest.importorskip("playwright.sync_api").expect

from conftest import handoff_data  # noqa: E402
from test_estimate import change  # noqa: E402
from test_late_reply import hold, settle  # noqa: E402
from test_order import model, new_order  # noqa: E402
from test_product_dialog import give_reason, page, review_items  # noqa: E402,F401
from test_spec_page import wait_for  # noqa: E402

pytestmark = pytest.mark.browser
both = pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)


@pytest.fixture
def desk(page, web):  # noqa: F811
    """물음에는 모두 확인하고, 뜬 글과 화면 오류를 모아 둔다."""
    page.asked, page.errors = [], []
    page.on("dialog", lambda dialog: (page.asked.append(dialog.message), dialog.accept()))
    page.on("pageerror", lambda error: page.errors.append(str(error)))
    page.set_default_timeout(8000)

    def visit(route):
        page.goto("about:blank")
        page.goto(f"{web}/#{route}")
        expect(page.locator("#app h1, .mailbar").first).to_be_visible()

    page.visit = visit
    yield page
    assert not page.errors


def said(page, text):  # noqa: F811
    expect(page.locator("#products [role=status]")).to_have_text(text)


def items(page):  # noqa: F811
    return page.locator("#products tbody tr")


@both
def test_from_mail_to_memo(desk, db):
    mid, = db.execute("INSERT INTO mail(sender,title,body) VALUES ('합성 담당','새 요청 <메일>','본문') RETURNING id").fetchone()
    desk.visit(f"mail/{mid}")
    desk.locator("#register").click()  # 고객사를 고르지 않으면 보내지 않는다.
    assert db.execute("SELECT count(*) FROM quote").fetchone() == (1,)
    desk.locator("#customer").select_option(label="테스트 전자")
    desk.locator("#register").click()
    link = desk.locator('.detail a[href="#quote/2"]')
    expect(desk.locator(".linkedWork")).to_contain_text("테스트 전자")
    expect(desk.locator("#count")).to_have_text("2")
    link.click()
    expect(desk.locator("#app h1")).to_have_text("제품 분석 상세")
    expect(items(desk)).to_contain_text("[제품 찾기]로 등록된 제품을 넣거나")
    expect(desk.locator("#issue")).to_have_count(0)
    # 등록된 제품을 넣고 닫으면 찾기 버튼으로 돌아온다.
    desk.locator("#products .findItem").click()
    desk.locator('#finder [data-add="1"]').click()
    expect(desk.locator("#finder [role=status]")).to_have_text("‘제어’ 제품을 요청에 넣었습니다.")
    expect(desk.locator("#finder .hit", has_text="제어")).to_contain_text("이미 들어 있음")
    desk.locator("#finder .productActions button").click()
    expect(desk.locator("#products .findItem")).to_be_focused()
    # 새 제품을 등록하고 복사한다.
    dialog = desk.locator("#productDialog")
    desk.locator("#products .newProduct").click()
    dialog.locator("[name=name]").fill("새 보드")
    dialog.locator("[type=submit]").click()
    said(desk, "제품을 등록하고 요청에 추가했습니다.")
    dialog.get_by_role("button", name="취소").click()
    items(desk).filter(has_text="새 보드").locator(".copy").click()
    dialog.locator("[name=name]").fill("복사한 보드")
    dialog.locator("[type=submit]").click()
    expect(items(desk)).to_have_count(3)
    dialog.get_by_role("button", name="취소").click()
    expect(items(desk).locator("td:nth-child(3)")).to_have_text(["반복", "신규", "신규"])
    # 둘을 조합해 크기를 적고, 하나를 빼면 조합이 풀린다. 그동안 적던 메모는 그대로다.
    desk.locator("#memoText").fill("급한 요청\n둘째 줄")
    combine = desk.locator("#products .combine")
    expect(combine).to_be_disabled()
    desk.locator("#products [data-pick]").nth(0).check()
    desk.locator("#products [data-pick]").nth(2).check()
    combine.click()
    said(desk, "제품을 조합했습니다. KIT 사이즈를 확인해 주세요.")
    expect(items(desk).locator("[data-open]")).to_have_text(["제어", "복사한 보드", "새 보드"])
    review_items(desk)
    desk.locator("#products [name=kit_width]").fill("120")
    desk.locator("#products [name=kit_height]").fill("90")
    desk.locator("#issue").click()
    assert desk.asked.pop() == "조합의 KIT 사이즈를 먼저 저장해 주세요."
    desk.locator("#products [name=kit_height]").press("Enter")
    said(desk, "조합의 KIT 사이즈를 저장했습니다.")
    assert db.execute("SELECT kit_width,kit_height FROM quote_combo").fetchone() == (120, 90)
    items(desk).filter(has_text="복사한 보드").locator(".remove").click()
    said(desk, "아이템을 삭제했습니다.")
    expect(desk.locator("#products [name=kit_width]")).to_have_count(0)
    review_items(desk)
    # 메모를 적은 채로는 견적서를 만들지 않는다.
    expect(desk.locator("#memoText")).to_have_value("급한 요청\n둘째 줄")
    desk.locator("#issue").click()
    assert desk.asked.pop() == "업무 메모를 먼저 저장해 주세요."
    desk.locator("#memo button").click()
    expect(desk.locator("#memo [role=status]")).to_have_text("업무 메모를 저장했습니다.")
    desk.reload()
    expect(items(desk).locator("[data-open]")).to_have_text(["제어", "새 보드"])
    expect(desk.locator("#memoText")).to_have_value("급한 요청\n둘째 줄")
    desk.locator('.detail > a[href="#quotes"]').click()
    row = desk.locator("#list tr", has_text="새 요청 <메일>")
    expect(row).to_contain_text("2개")
    expect(row.locator(".memoLine")).to_have_text("급한 요청")
    # 목록에서 상태를 바꾸면 초점이 그 단추로 돌아온다.
    row.locator("[data-state]").click()
    desk.get_by_role("menuitem", name="취소").click()
    give_reason(desk)
    expect(row.locator(".state em")).to_have_text("취소")
    expect(row.locator("[data-state]")).to_be_focused()
    desk.locator(".search input").fill("새 보드")
    expect(desk.locator("#list td a[href='#quote/2']")).to_have_count(2)
    expect(desk.locator("#list td a[href='#quote/1']")).to_have_count(0)


@pytest.mark.parametrize("answer", ["거절", "끊김"])
@pytest.mark.parametrize("act,url", [("품목 삭제", "quote-items"), ("조합", "quote-combos"), ("크기", "quote-combos"),
                                     ("상태", "quote-status"), ("메모", "quote-memo")])
def test_failure_keeps_input(desk, db, act, url, answer):
    """저장하지 못하면 까닭을 알리고 적던 크기, 고른 제품, 메모를 그대로 둔다. 이어서 다시 저장할 수 있다."""
    for name in ("셋째", "넷째"):
        app.update_item(db, {"action": "create", "quote": 1, "name": name})
    app.save_combo(db, {"action": "create", "quote": 1, "items": [1, 2]})
    desk.visit("quote/1")
    width, memo, picks = desk.locator("#products [name=kit_width]"), desk.locator("#memoText"), desk.locator("#products [data-pick]")
    width.fill("150")
    desk.locator("#products [name=kit_height]").fill("70")
    memo.fill("적던 메모")
    picks.nth(0).check()
    picks.nth(1).check()
    held = hold(desk, f"**/{url}")

    def send():
        if act == "품목 삭제":
            desk.locator('[data-remove="4"]').click()
        elif act == "조합":
            desk.locator("#products .combine").click()
        elif act == "크기":
            width.press("Enter")
        elif act == "상태":
            desk.locator("[data-state]").scroll_into_view_if_needed()
            settle(desk)  # 화면이 움직이면 메뉴가 닫히므로 다 움직인 뒤에 누른다.
            desk.locator("[data-state]").click()
            desk.get_by_role("menuitem", name="취소").click()
            give_reason(desk, "적던 사유")
        else:
            desk.locator("#memo button").click()

    send()
    wait_for(desk, held)
    desk.asked.clear()

    def fail():
        held[0].fulfill(status=409, json={"message": "먼저 바뀌었습니다."}) if answer == "거절" else held[0].abort()

    if act == "상태":
        # 취소는 사유를 적던 창에 까닭을 보여 준다.
        dialog = desk.locator("#cancelDialog")
        fail()
        expect(dialog.locator("[role=status]")).to_have_text(
            "먼저 바뀌었습니다." if answer == "거절" else "새로고침해 견적요청 상태를 확인해 주세요.")
        expect(dialog.locator("[name=reason]")).to_have_value("적던 사유")
        dialog.get_by_role("button", name="닫기").click()
        assert not desk.asked
    else:
        with desk.expect_event("dialog"):
            fail()
        assert len(desk.asked) == 1 and ("먼저 바뀌었습니다." == desk.asked[0]) == (answer == "거절")
    expect(width).to_have_value("150")
    expect(memo).to_have_value("적던 메모")
    expect(picks.nth(0)).to_be_checked()
    expect(picks.nth(1)).to_be_checked()
    expect(desk.locator("#products .combine")).to_be_enabled()
    send()
    if act == "상태":
        expect(desk.locator(".detail .state em").first).to_have_text("취소")
    elif act == "메모":
        expect(desk.locator("#memo [role=status]")).to_have_text("업무 메모를 저장했습니다.")
    else:
        expect(desk.locator("#products [role=status]")).not_to_be_empty()


@both
@pytest.mark.parametrize("why", ["취소한 요청", "조회 전용"])
def test_closed_request(desk, db, monkeypatch, why):
    """취소했거나 볼 수만 있으면 품목과 메모를 고칠 수 없다. 제품 창과 메일은 열어 볼 수 있다."""
    if why == "취소한 요청":
        app.set_canceled(db, {"quote": 1, "canceled": True, "reason": "중복"})
    else:
        monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(identity.DEFAULT_USER.actor_id, "독자", set()))
    desk.visit("quote/1")
    expect(items(desk)).to_have_count(2)
    for control in desk.locator("#products input, #products button:not([data-open])").all():
        expect(control).to_be_disabled()
    expect(desk.locator("#memoText")).to_have_attribute("readonly", "")
    expect(desk.locator("#memo button")).to_have_count(0)
    expect(desk.locator("#issue")).to_have_count(0)
    expect(desk.locator("[data-state]")).to_have_count(1 if why == "취소한 요청" else 0)
    expect(desk.locator("#memo [role=status]")).to_have_text(
        "취소한 견적요청이라 고칠 수 없습니다." if why == "취소한 요청" else "조회 전용입니다.")
    desk.locator('[data-open="1"]').click()
    expect(desk.locator("#productDialog")).to_be_visible()
    desk.keyboard.press("Escape")
    if why == "취소한 요청":
        desk.locator("[data-state]").click()
        desk.get_by_role("menuitem", name="재개").click()
        expect(desk.locator("#products .findItem")).to_be_enabled()
        expect(desk.locator("[data-state]")).to_be_focused()


@both
def test_review_saved_before_read_failure(desk, db):
    """저장 응답을 받은 뒤 읽기만 실패하면 같은 검토를 다시 보내지 않고 복구한다."""
    desk.visit("quote/1")
    sent = []
    desk.on("request", lambda req: sent.append(req) if req.url.endswith("/quote-review") else None)
    desk.route("**/products", lambda route: route.abort(), times=1)
    desk.locator('[data-review="1"]').select_option("완료")
    desk.locator('[data-save-review="1"]').click()
    expect(desk.locator("#products [role=status]")).to_contain_text("저장했습니다.")
    desk.locator("#products").get_by_role("button", name="다시 불러오기").click()
    expect(desk.locator('[data-review="1"] option[selected]')).to_have_attribute("value", "완료")
    expect(desk.locator('[data-save-review="1"]')).to_be_disabled()
    assert len(sent) == 1


@both
def test_canceled_draft_keeps_confirmed_items_locked(desk, db):
    app.save_combo(db, {"action": "create", "quote": 1, "items": [1, 2]})
    app.create_estimate(db, handoff_data(db, 1))
    change(db, "cancel")
    desk.visit("quote/1/analysis")
    expect(desk.locator('#issue, [data-review], [data-state]')).to_have_count(0)
    expect(desk.locator('footer a[href="#quote/1"]')).to_be_visible()
    for control in desk.locator('#products input, #products button:not([data-open])').all():
        expect(control).to_be_disabled()
    desk.locator('[data-open="1"]').click()
    expect(desk.locator('#productDialog [name=thickness]')).to_be_disabled()
    expect(desk.locator('#productDialog [type=submit]')).to_have_count(0)


@both
def test_requests_on_other_screens(desk, db):
    """고객사, 제품, KIT 상세에 이어진 요청이 같은 표로 보인다. 그 표에는 상태를 바꾸는 단추가 없다."""
    mid, = db.execute("INSERT INTO mail(sender,title,body) VALUES ('합성 담당','둘째 요청','본문') RETURNING id").fetchone()
    app.create_quote(db, mid, 1)
    app.update_item(db, {"action": "add", "quote": 2, "product": 1})
    app.save_memo(db, {"quote": 1, "memo": "첫 줄\n둘째 줄", "before": ""})
    db.execute("INSERT INTO kit(customer_id,name,cols,rows) VALUES (1,'테스트',1,1)")
    db.execute("INSERT INTO kit_product(customer_id,kit_id,product_id,quantity) VALUES (1,2,3,1)")
    app.create_estimate(db, handoff_data(db, 1))
    app.insert_line(db, 1, 2, 10)
    made, received = (n for n, in db.execute("SELECT number FROM quote ORDER BY id"))
    assert made is None and received is None
    made, received = "초안 #1", "초안 #2"
    heads = ["요청 번호", "고객사", "제목", "제품 종류", "업무 메모", "등록 일시", "상태"]
    for route, numbers in (("customers/1", [received, made]), ("products/1", [received, made]), ("kits/2", [made])):
        desk.visit(route)
        table = desk.locator("#app table", has_text="요청 번호")
        expect(table.locator("th")).to_have_text(heads)
        expect(table.locator("td:first-child")).to_have_text(numbers)
        shown = {made: ["2개", "첫 줄", "견적 대기"], received: ["1개", "", "분석 중"]}
        for number in numbers:
            cells = table.locator("tr", has_text=number).locator("td")
            expect(cells.nth(1)).to_have_text("테스트 전자")
            for at, text in zip((3, 4, 6), shown[number]):
                expect(cells.nth(at)).to_have_text(text)
        expect(table.locator("[data-state]")).to_have_count(0)
        expect(desk.locator("#count")).to_have_text("2")
        table.get_by_role("link", name=made).click()
        expect(desk.locator("#app h2").first).to_contain_text(made)
    # 이어진 요청이 없는 제품과 없는 번호
    desk.visit("products/2")
    expect(desk.locator("#app")).to_contain_text("연결된 견적요청이 없습니다.")
    desk.visit("quote/99")
    expect(desk.locator("#app h1")).to_have_text("제품 분석 목록")


@both
def test_item_permissions(desk, db, monkeypatch):
    """제품 변경 권한 없이 요청 사양을 저장하고, 제품만 고칠 수 있는 사람은 요청 사양을 읽는다."""
    actor = identity.DEFAULT_USER.actor_id
    monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(actor, "접수자", {"quotes"}))
    desk.visit("quote/1")
    desk.locator('[data-open="1"]').click()
    dialog = desk.locator("#productDialog")
    thickness = dialog.locator("[name=thickness]")
    thickness.fill("2")
    dialog.locator("[type=submit]").click()
    expect(dialog).to_be_hidden()
    assert db.execute("SELECT thickness FROM product WHERE id=1").fetchone() == (None,)
    monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(actor, "제품 담당", {"products"}))
    desk.visit("quote/1")
    desk.locator('[data-open="1"]').click()
    expect(thickness).to_have_value("2")
    expect(dialog.locator("[type=submit]")).to_have_count(0)


@both
def test_item_conflict(desk, db):
    """같은 품목을 연 두 탭에서 먼저 저장한 두께를 알리고 나중 입력도 확인할 수 있다."""
    other = desk.context.browser.new_page()
    other.goto(desk.url)
    for tab, value in ((desk, "2"), (other, "3")):
        tab.locator('[data-open="1"]').click()
        tab.locator("#productDialog [name=thickness]").fill(value)
    desk.locator("#productDialog [type=submit]").click()
    expect(desk.locator("#productDialog")).to_be_hidden()
    dialog = other.locator("#productDialog")
    with other.expect_response("**/quote-items") as response:
        dialog.locator("[type=submit]").click()
    assert response.value.status == 409
    expect(dialog.locator("[role=status]")).to_contain_text("두께")
    expect(dialog.locator("[name=thickness]")).to_have_value("3")
    other.reload()
    other.locator('[data-open="1"]').click()
    expect(dialog.locator("[name=thickness]")).to_have_value("2")
    other.close()


@both
def test_same_product_different_specs(desk, db):
    """같은 기본 사양은 거절하고, 두께만 바꿔 다시 넣으면 견적서에 두 줄로 옮긴다."""
    from test_estimate import sheet_of, values

    mid, = db.execute("INSERT INTO mail(sender,title,body) VALUES ('담당','추가 요청','본문') RETURNING id").fetchone()
    app.create_quote(db, mid, 1)
    db.execute("UPDATE product SET thickness=1.6 WHERE id=1")
    desk.visit("quote/2")
    add = desk.locator('#finder [data-add="1"]')
    desk.locator("#products .findItem").click()
    add.click()
    expect(add).to_have_text("다른 사양 추가")
    add.click()
    dialog = desk.locator("#productDialog")
    thickness = dialog.locator("[name=thickness]")
    save = dialog.locator("[type=submit]")
    expect(thickness).to_have_value("1.6")
    thickness.fill("1.60")
    save.click()
    expect(dialog.locator("[role=status]")).to_contain_text("같은 제품과 사양의 품목이 이미 있습니다.")
    expect(thickness).to_have_value("1.60")
    thickness.fill("2")
    save.click()
    expect(dialog).to_be_hidden()
    expect(items(desk)).to_have_count(2)
    review_items(desk, "불필요")
    desk.locator("#issue").click()
    expect(desk).to_have_url(desk.url.split("#")[0] + "#quote/2")
    expect(desk.locator("#estimateState")).to_contain_text("견적 대기")
    assert values(sheet_of(db, 2)["rows"], "model", "thickness") == [
        ("제어", "1.6"), ("제어", "2.0")
    ]


def test_field_pressed_while_saving(desk, db):
    """검토를 저장하고 표를 다시 그려도 KIT 칸의 초점과 커서, 골라 둔 글자, 적던 소수점이 남아 이어서 적은 값이 그대로 저장된다."""
    db.execute("INSERT INTO quote_combo(quote_id,kit_width,kit_height) VALUES (1,120,90)")
    db.execute("UPDATE quote_item SET combo_id=1")
    width, memo = desk.locator("#products [name=kit_width]"), desk.locator("#memoText")

    def redrawn(act, decision):
        """검토를 저장한 뒤 자료를 다시 읽는 답이 오기 전에 act를 한다."""
        desk.unroute_all()
        held = hold(desk, "**/overview", "GET")
        desk.locator('[data-review="1"]').select_option(decision)
        desk.locator('[data-save-review="1"]').click()
        wait_for(desk, held)
        act()
        held[0].continue_()
        said(desk, "검토 결과를 저장했습니다.")

    def press(*keys):
        width.click()
        for key in keys:
            desk.keyboard.press(key)

    cases = ((("End", "Shift+ArrowLeft"), "7", 127), (("End", "."), "7", 120.7), (("Home", "ArrowRight"), "5", 1520),
             (("End",), "5", 1205), (("Home", "Shift+End"), "7", 7))
    for number, (keys, typed, saved) in enumerate(cases):
        db.execute("UPDATE quote_combo SET kit_width=120")
        desk.visit("quote/1")
        redrawn(lambda: press(*keys), "분석" if number % 2 else "완료")
        expect(width).to_be_focused()
        desk.keyboard.type(typed)
        desk.keyboard.press("Enter")
        said(desk, "조합의 KIT 사이즈를 저장했습니다.")
        assert float(db.execute("SELECT kit_width FROM quote_combo").fetchone()[0]) == saved, keys

    # 다른 칸으로 옮겼으면 초점을 빼앗지 않는다.
    redrawn(lambda: (width.click(), memo.click()), "분석")
    expect(memo).to_be_focused()


def test_kit_size_text(desk, db):
    """KIT 칸은 숫자만 받는다. 틀린 글자는 저장을 보내지 않고, 앞뒤 빈칸은 빼며 비우면 미입력이 된다."""
    db.execute("INSERT INTO quote_combo(quote_id,kit_width,kit_height) VALUES (1,120,90)")
    db.execute("UPDATE quote_item SET combo_id=1")
    desk.visit("quote/1")
    size = "SELECT kit_width::float,kit_height::float FROM quote_combo"
    width, height = desk.locator("#products [name=kit_width]"), desk.locator("#products [name=kit_height]")
    sent = []
    desk.on("request", lambda request: sent.append(request.url) if request.method == "POST" else None)
    for wrong in ("12a", "1,200", "-5", "1e3", "1.2.3", ".", "1 2"):
        width.fill(wrong)
        width.press("Enter")
        assert width.evaluate("el => !el.validity.valid && el.title"), wrong
    settle(desk)
    assert not sent and db.execute(size).fetchone() == (120, 90)
    for texts, saved in (((" 130.5 ", ".5"), (130.5, .5)), ((" ", ""), (None, None))):
        width.fill(texts[0])
        height.fill(texts[1])
        height.press("Enter")
        said(desk, "조합의 KIT 사이즈를 저장했습니다.")
        assert db.execute(size).fetchone() == saved
        desk.visit("quote/1")


def test_finder_closed_late(desk, db):
    """제품 찾기 창이 닫혔다는 신호가 늦게 와도 옮긴 화면이나 그사이 누른 칸의 초점을 빼앗지 않는다. 창만 닫으면 [제품 찾기]로 돌아온다."""
    with db.transaction():
        app.create_order(db, new_order(model("제어", product=1)))

    def opened():
        desk.visit("quote/1")
        desk.evaluate("""()=>finder.addEventListener('close',event=>{
          if(!event.isTrusted)return
          event.stopImmediatePropagation()
          window.closeNow=()=>finder.dispatchEvent(new Event('close'))
        },true)""")
        desk.locator("#products .findItem").click()
        expect(desk.locator("#finder")).to_be_visible()

    memo, close = desk.locator("#memoText"), desk.locator("#finder .productActions button")
    for moved in (True, False):
        opened()
        if moved:
            desk.evaluate("location.hash='orders/1'")
            expect(desk.locator("#app h1")).to_have_text("발주 상세")
        else:
            close.click()
        expect(desk.locator("#finder")).to_be_hidden()
        memo.click()
        desk.keyboard.type("first ")
        desk.wait_for_function("()=>window.closeNow")
        desk.evaluate("closeNow()")
        desk.keyboard.type("later")
        expect(memo).to_have_value("first later")
        memo.fill("")
    opened()
    close.click()
    desk.wait_for_function("()=>window.closeNow")
    desk.evaluate("()=>{document.activeElement.blur();closeNow()}")
    expect(desk.locator("#products .findItem")).to_be_focused()
