"""수주 화면. 목록에서 모델을 찾아 견적서를 만들고, 발주를 올리고 고치고, 상태를 바꾸는 흐름과 다른 곳에서 먼저 바꾼 때."""
import pytest

import app
from conftest import handoff_data
import identity
from conftest import desk_value, finish_analysis

expect = pytest.importorskip("playwright.sync_api").expect

from test_estimate import change as change_estimate, finish_reanalysis, row, save as save_sheet, sheet_of  # noqa: E402
from test_late_reply import hold, settle  # noqa: E402
from test_order import analysis, change, model, new_order, save  # noqa: E402
from test_product_dialog import give_reason, page  # noqa: E402,F401
from test_spec_page import wait_for  # noqa: E402
from test_spec_sheet import body  # noqa: E402

pytestmark = pytest.mark.browser
both = pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)


def legacy_revision(db, eid):
    """0038 때 발행한 R1이다. 미등록·무명 모델에 분석 근거가 없어 발주에서 따로 확인해야 한다."""
    db.execute("""INSERT INTO quote_revision(quote_id,revision,sheet,specs)
                  SELECT id,1,sheet,coalesce((SELECT jsonb_object_agg(product_id,spec)
                                             FROM quote_item WHERE quote_id=q.id AND NOT sales_removed
                                             AND product_id IS NOT NULL),'{}')
                  FROM quote q WHERE id=%s""", (eid,))
    db.execute("""UPDATE quote SET drafting=false,stage='발행 완료',version=version+1,reanalysis='[]'
                  WHERE id=%s""", (eid,))


@pytest.fixture
def desk(page, web, db):  # noqa: F811
    """견적서 1은 고객사 1의 완료한 리비전 1이고 메일은 셋이다. 발주는 셋이다.

    발주 1은 고객사 1의 것으로 메일 2를 이었고 대기인 제어(견적서 1)와 전원, 취소한 보드가 있다. 발주 2는 고객사 2의
    사양서에 든 모델 하나, 발주 3은 모델을 적지 않은 이전 발주다. 물음에는 page.agree대로 답하고 뜬 글과 화면 오류를 모아 둔다.
    """
    db.execute("INSERT INTO mail(sender,sender_company_id,title) VALUES ('담당자',1,'발주서'), ('다른 사람',NULL,'추가 발주')")
    app.create_estimate(db, handoff_data(db, 1))
    save_sheet(db, [row(model="제어", product=1, pcs=10, kit=10, price=1000), row(model="새 센서", pcs=20, kit=20, price=500, layers=2)])
    legacy_revision(db, 1)
    first = [model("제어", 1, 10, due_date="2027-01-20", estimate=1, revision=1, material="FR-4", layers=4), model("전원", 3, 1200),
             model("뺄 보드", quantity=5)]
    for data in (new_order(*first, memo="급한 발주", mails=[2]), new_order(model("타사 보드", 2, 7), customer=2)):
        with db.transaction():
            app.create_order(db, data)
    change(db, 3, "취소", "규격 변경")
    with db.transaction():
        assert app.save_spec(db, body(db, 4)) == 1
        app.save_spec(db, dict(sheet=1, version=1, action="issue"))
    db.execute("INSERT INTO sales_order(customer_id) VALUES (1)")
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


def number_of(db, table="sales_order", rid=1):
    if table=="estimate" and not db.execute("SELECT number FROM quote WHERE id=%s", (rid,)).fetchone()[0]:
        return f"초안 #{rid}"
    return db.execute(f"SELECT number FROM {table} WHERE id=%s", (rid,)).fetchone()[0]


def lines_of(db, order=1):
    """모델마다 이름, 수량, 납기, 상태."""
    return [(name, quantity, due and str(due), status) for name, quantity, due, status in db.execute(
        "SELECT spec->>'name',quantity,due_date,status FROM order_model WHERE order_id=%s ORDER BY id", (order,))]


def history(db):
    return [action for action, in db.execute("SELECT action FROM business_history WHERE target_kind='sales_order' ORDER BY id")]


def permit(monkeypatch, *permissions):
    monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(identity.DEFAULT_USER.actor_id, "사용자", set(permissions)))


def said(page):  # noqa: F811
    return page.locator("#orderForm footer [role=status]")


def submit(page):  # noqa: F811
    return page.locator("#orderForm footer button")


def line(page, n):  # noqa: F811
    return page.locator(f'#orderForm [data-line="{n}"]')


def names(page):  # noqa: F811
    return page.locator("#orderForm [data-act=open]")


def choose(page, mid, *items, pick):  # noqa: F811
    """모델의 상태 메뉴에 이것들만 있는지 보고 하나를 고른다. 화면이 움직이면 메뉴가 닫히므로 다 움직인 뒤에 누른다."""
    page.locator(f'[data-model="{mid}"]').scroll_into_view_if_needed()
    settle(page)
    page.locator(f'[data-model="{mid}"]').click()
    expect(page.get_by_role("menuitem")).to_have_text(list(items))
    page.get_by_role("menuitem", name=pick, exact=True).click()


def add_product(page, pid):  # noqa: F811
    page.locator("#orderForm .findItem").click()
    page.locator(f'#finder [data-add="{pid}"]').click()
    expect(page.locator("#finder [role=status]")).to_contain_text("제품을 발주에 넣었습니다.")
    page.locator("#finder .productActions button").click()


@both
def test_list(desk, db):
    """상태와 낱말로 거르고, 사양을 펼치면 발주와 이어진 문서가 보인다. 모델을 적지 않은 이전 발주는 따로 알린다."""
    desk.visit("orders")
    rows, filters = desk.locator("#list tr[data-id]"), desk.locator("#list .filter")
    expect(desk.locator("h1")).to_have_text("수주 목록 4")
    expect(rows.locator(".name > a")).to_have_text(["타사 보드", "제어", "전원", "뺄 보드"])
    expect(rows.locator(".name small")).to_have_text(["다른 고객", *["테스트 전자"] * 3])
    expect(rows.locator("em")).to_have_text(["투입", "대기", "대기", "취소"])
    expect(rows.nth(2).locator("td").nth(4)).to_have_text("1,200")
    expect(filters).to_have_text(["분석 0", "대기 2", "투입 1", "취소 1"])
    old = desk.locator(".note a")
    expect(desk.locator(".note")).to_contain_text("모델을 적지 않은 이전 발주가 1건 있습니다.")
    expect(old).to_have_text("번호 없음 · 테스트 전자")
    expect(old).to_have_attribute("href", "#orders/3")

    filters.filter(has_text="취소").click()
    expect(rows.locator(".name > a")).to_have_text(["뺄 보드"])
    rows.locator(".specToggle").click()
    detail = desk.locator("#list .specRow")
    expect(detail).to_contain_text("규격 변경")
    desk.locator("#list .all").click()
    expect(rows).to_have_count(4)
    words = desk.locator("#list [type=search]")
    for text, found in ((number_of(db), 3), ("발주서", 3), ("급한 발주", 3), ("다른 고객", 1), (number_of(db, "spec_sheet"), 1), ("FR-4 4층", 1)):
        words.fill(text)
        expect(rows).to_have_count(found)
    words.fill("없는 보드")
    expect(desk.locator("#list .empty")).to_have_text("'없는 보드'가 든 모델이 없습니다.")
    desk.locator("#list .all").click()

    toggle = rows.nth(1).locator(".specToggle")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    for text in (f"발주 번호{number_of(db)}", "납기2027-01-20", f"견적서견적서 {number_of(db, 'estimate')}"):
        expect(detail).to_contain_text(text)
    expect(detail.locator('a[href="#quote/1/1"]')).to_have_count(1)
    toggle.click()
    expect(detail).to_have_count(0)
    rows.nth(0).locator(".specToggle").click()
    expect(detail.locator('a[href="#specs/1"]')).to_contain_text(number_of(db, "spec_sheet"))
    expect(detail).to_contain_text("납기미정")
    expect(detail).to_contain_text("견적서없음")


@both
def test_estimate_from_chosen_models(desk, db):
    """거르기를 바꿔도 고른 모델은 그대로다. 이미 견적서가 있는 모델이면 묻고, 고른 모델로 견적서 하나를 만든다."""
    desk.visit("orders")
    button, every = desk.locator("#quoteModels"), desk.get_by_label("보이는 모델 모두 고르기")
    expect(button).to_be_disabled()
    desk.get_by_label("전원 고르기").check()
    expect(button).to_have_text("견적서 작성 (1)")
    expect(every).not_to_be_checked()
    desk.locator("#list [type=search]").fill("전원")
    expect(every).to_be_checked()
    desk.locator("#list [type=search]").fill("제어")
    expect(every).not_to_be_checked()
    every.check()
    expect(button).to_have_text("견적서 작성 (2)")
    # 취소한 모델도 함께 골랐으면 빠진다고 먼저 알리고, 그만두면 만들지 않는다.
    desk.locator("#list [type=search]").fill("")
    desk.get_by_label("뺄 보드 고르기").check()
    desk.agree = False
    button.click()
    assert desk.asked.pop() == "모델 2개로 견적서를 만듭니다.\n빠지는 모델: 취소 1개\n\n만들까요?" and not desk.asked
    desk.get_by_label("뺄 보드 고르기").uncheck()
    button.click()
    assert desk.asked == [f"이미 견적서가 있는 모델이 있습니다.\n제어 · {number_of(db, 'estimate')}\n\n견적서를 새로 만들까요?"]
    expect(button).to_be_enabled()
    assert db.execute("SELECT count(*) FROM estimate").fetchone() == (1,)
    desk.agree = True
    button.click()
    expect(desk).to_have_url(desk.url.split("#")[0] + "#quote/2")
    expect(desk.locator("#orderLinks a:not([data-order-line])")).to_have_text([f"{number_of(db)} ↗"])
    expect(desk.locator("#orderLinks [data-order-line]")).to_have_count(2)
    assert [(line["cells"]["model"], line["order_model"]) for line in sheet_of(db, 2)["rows"]] == [("제어", 1), ("전원", 2)]


@both
def test_estimate_from_an_order(desk, db):
    """발주 상세의 견적서 칸에는 이어진 견적서와 상태가 보인다. 누르면 취소하거나 분석 중인 모델을 뺀 나머지로 견적서 하나를 만든다."""
    save(db, 1, model("제어", 1, 10, id=1, estimate=1, revision=1, material="FR-4", layers=4), model("전원", 3, 1200, id=2), model("새 보드", quantity=3))
    source, base = number_of(db, "estimate"), desk.url.split("#")[0]
    asking = ["모델 2개로 견적서를 만듭니다.\n빠지는 모델: 분석 중 1개, 취소 1개\n\n만들까요?", f"이미 견적서가 있는 모델이 있습니다.\n제어 · {source}\n\n견적서를 새로 만들까요?"]
    desk.visit("orders/1")
    panel, button = desk.locator(".orderEstimates"), desk.locator("#quoteOrder")
    expect(panel.locator("b span")).to_have_text("1")
    expect(panel.locator("a")).to_have_text([f"{source} →"])
    expect(panel.locator("em")).to_have_text(["발행 완료"])
    # 저장하지 않은 모델이나 메모가 있으면 먼저 저장하라고 한다.
    line(desk, 0).locator("[name=quantity]").fill("12")
    button.click()
    assert desk.asked.pop() == "저장하지 않은 발주 모델이 있습니다. 먼저 저장해 주세요."
    submit(desk).click()
    expect(said(desk)).to_have_text("저장했습니다.")
    desk.locator("#memoText").fill("적던 메모")
    button.click()
    assert desk.asked.pop() == "업무 메모를 먼저 저장해 주세요."
    desk.locator("#memo button").click()
    expect(desk.locator("#memo [role=status]")).to_have_text("업무 메모를 저장했습니다.")
    # 빠지는 모델이나 이미 있는 견적서를 묻고, 그만두면 만들지 않는다.
    desk.agree = False
    button.click()
    assert desk.asked == asking[:1] and db.execute("SELECT count(*) FROM estimate").fetchone() == (1,)
    desk.agree = True
    button.click()
    expect(desk).to_have_url(base + "#quote/2")
    assert desk.asked == asking[:1] + asking
    assert [(cell["cells"]["model"], cell["cells"]["pcs"], cell["order_model"]) for cell in sheet_of(db, 2)["rows"]] == [("제어", "12", 1), ("전원", "1200", 2)]
    assert db.execute("SELECT mid FROM estimate_mail WHERE estimate_id=2").fetchall() == [(2,)]
    assert db.execute("SELECT status,analysis FROM order_model WHERE order_id=1 ORDER BY id").fetchall() == [
        ("대기", ""), ("대기", ""), ("취소", "분석"), ("대기", "분석")]
    desk.visit("orders/1")
    expect(panel.locator("a")).to_have_text([f"{source} →", f"{number_of(db, 'estimate', 2)} →"])
    expect(panel.locator("em")).to_have_text(["발행 완료", "작성 중"])


@both
def test_no_estimate_from_an_order(desk, db, monkeypatch):
    """모두 분석 중이거나 취소했으면 견적서를 만들 수 없고 까닭을 보인다. 견적서 권한이 없으면 이어진 견적서만 보인다."""
    with db.transaction():
        app.create_order(db, new_order(model("새 보드", quantity=3)))
    desk.visit("orders/4")
    panel, button = desk.locator(".orderEstimates"), desk.locator("#quoteOrder")
    expect(panel.locator("small")).to_have_text("제품 분석을 마치면 견적서를 만들 수 있습니다.")
    expect(button).to_be_disabled()
    change(db, 5, "취소", "중복")
    for route in ("orders/4", "orders/3"):  # 발주 3은 모델을 적지 않은 이전 발주다.
        desk.visit(route)
        expect(panel.locator("small")).to_have_text("견적서에 넣을 모델이 없습니다.")
        expect(button).to_be_disabled()
    desk.visit("orders/new?customer=1")
    expect(panel).to_have_count(0)
    # 목록에서 그런 모델만 고르면 요청하지 않고 알린다. 고른 것은 그대로 남는다.
    change(db, 5, "대기")
    desk.visit("orders")
    sent = []
    desk.on("request", lambda request: sent.append(request.method))
    for picked, left in ((["새 보드"], "분석 중 1개"), (["뺄 보드"], "취소 1개"), (["새 보드", "뺄 보드"], "분석 중 1개, 취소 1개")):
        for name in ("새 보드", "뺄 보드"):
            desk.get_by_label(f"{name} 고르기").set_checked(name in picked)
        desk.locator("#quoteModels").click()
        assert desk.asked.pop() == f"견적서에 넣을 모델이 없습니다. ({left})" and not desk.asked
        expect(desk.locator("#quoteModels")).to_have_text(f"견적서 작성 ({len(picked)})")
        expect(desk.locator("tbody .pick input:checked")).to_have_count(len(picked))
    assert "POST" not in sent
    permit(monkeypatch, "orders", "products", "quotes")
    for route in ("orders/1", "orders/4"):
        desk.visit(route)
        expect(panel.locator("b")).to_contain_text("견적서")
        expect(panel.locator("a")).to_have_count(int(route == "orders/1"))
        expect(panel.locator("small, button")).to_have_count(0)


@both
def test_choose_the_customer(desk, db):
    """고객사는 하나만 남았을 때 Enter로 고른다. 한글을 이어 치는 중의 Enter는 고르지 않는다. 바꾸면 적은 모델을 비운다."""
    db.execute("INSERT INTO customer(name) VALUES ('테스트 상사')")
    desk.visit("orders/new")
    owner, table = desk.locator("#orderOwner"), desk.locator("#orderForm tbody")
    search = owner.locator("input")
    expect(table).to_have_text("고객사를 고르면 모델을 추가할 수 있습니다.")
    expect(desk.locator("#orderForm .tableActions button:enabled")).to_have_count(0)
    search.fill("테스트")
    expect(owner.locator(".hit b")).to_have_count(2)
    search.press("Enter")
    expect(owner.locator(".hit b")).to_have_count(2)
    search.fill("없는 곳")
    expect(owner.locator(".found")).to_have_text("'없는 곳'이 든 고객사가 없습니다.")
    search.fill("상사")
    search.evaluate("el=>el.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true,cancelable:true}))")
    expect(owner.locator(".hit b")).to_have_text(["테스트 상사"])
    search.press("Enter")
    expect(owner.locator("b")).to_have_text("고객사　테스트 상사")
    expect(desk.locator("#orderForm .findItem")).to_be_focused()
    # 적은 모델이 없으면 묻지 않는다.
    owner.get_by_role("button", name="바꾸기").click()
    expect(search).to_be_focused()
    assert desk.asked == []
    search.fill("테스트")
    owner.locator('[data-customer="1"]').click()
    expect(table).to_have_text("[제품 찾기]로 등록된 제품을 넣거나 새 제품을 등록해 주세요.")
    expect(submit(desk)).to_be_disabled()
    add_product(desk, 3)
    expect(names(desk)).to_have_text(["전원"])
    desk.agree = False
    owner.get_by_role("button", name="바꾸기").click()
    expect(names(desk)).to_have_text(["전원"])
    desk.agree = True
    owner.get_by_role("button", name="바꾸기").click()
    assert desk.asked == ["고객사를 바꾸면 적은 모델을 모두 비웁니다. 바꿀까요?"] * 2
    expect(names(desk)).to_have_count(0)
    expect(submit(desk)).to_be_disabled()


@both
def test_new_order_from_a_mail(desk, db):
    """메일에서 오면 고객사가 정해지고 그 메일이 펼쳐진다. 업무 메모와 메일의 메모를 모델과 함께 저장한다."""
    desk.visit("mail/3")
    desk.locator("#customer").select_option("1")
    desk.locator("#receive").click()
    expect(desk.locator("h1")).to_have_text("발주 모델 추가")
    expect(desk.locator("#orderOwner b")).to_have_text("고객사　테스트 전자")
    expect(desk.locator("#linkedMails details")).to_have_attribute("open", "")
    expect(desk.locator("#linkedMails .letter")).to_contain_text("메일에서 보기")
    desk.locator("#memoText").fill("오전 납품")
    desk.locator("#linkedMails .mailNote input").fill("첫 발주")
    add_product(desk, 1)
    quantity = line(desk, 0).locator("[name=quantity]")
    expect(quantity).to_be_focused()
    quantity.fill("30")
    line(desk, 0).locator("[name=due_date]").fill("2027-02-01")
    submit(desk).click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    expect(desk).to_have_url(desk.url.split("#")[0] + "#orders/4")
    assert desk.asked == [] and lines_of(db, 4) == [("제어", 30, "2027-02-01", "대기")]
    assert db.execute("SELECT memo,mid,note FROM sales_order JOIN order_mail ON order_id=id WHERE id=4").fetchall() == [("오전 납품", 3, "첫 발주")]
    expect(desk.locator("#memoText")).to_have_value("오전 납품")
    expect(desk.locator("#linkedMails .mailNote input")).to_have_value("첫 발주")
    desk.visit("mail/3")
    expect(desk.locator('.linkedWork a[href="#orders/4"]')).to_contain_text(number_of(db, rid=4))
    expect(desk.locator("#receive")).to_be_hidden()


@both
def test_mail_already_ordered(desk, db):
    """이미 올린 발주가 있는 메일이면 그 발주를 보인다. 그대로 올리면 거절하고, 메일을 빼면 적은 값 그대로 올라간다."""
    desk.visit("orders/new?mail=2&customer=1")
    received = desk.locator(".detail > .note")
    expect(received).to_contain_text("이 메일로 이미 올린 발주가 있습니다.")
    expect(received.locator('a[href="#orders/1"]')).to_contain_text(number_of(db))
    expect(received.locator("em")).to_have_text(["대기 2", "취소 1"])
    add_product(desk, 3)
    line(desk, 0).locator("[name=quantity]").fill("8")
    submit(desk).click()
    expect(said(desk)).to_contain_text(f"이어 둔 메일로 이미 올린 발주({number_of(db)})가 있습니다.")
    expect(line(desk, 0).locator("[name=quantity]")).to_have_value("8")
    desk.locator("#linkedMails .remove").click()
    submit(desk).click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    assert desk.asked == ["이 수주에서 메일을 뺄까요? 메일은 지워지지 않습니다."]
    assert lines_of(db, 4) == [("전원", 8, None, "대기")] and db.execute("SELECT order_id FROM order_mail").fetchall() == [(1,)]


@both
def test_order_from_an_estimate(desk, db):
    """완료한 견적서의 사양과 수량을 불러온다. 적은 것이 없으면 묻지 않고 나가고, 저장한 뒤에도 그 리비전으로 이어진다."""
    number, base = number_of(db, "estimate"), desk.url.split("#")[0]
    desk.visit("quote/1")
    # 이미 발주에 이어진 견적서라 묻는다. 그만두면 그대로 있는다.
    add, asked = desk.locator('.linkedOrders a[href="#orders/new?quote=1"]'), [f"이 견적서는 이미 {number_of(db)}에 이어져 있습니다. 발주를 새로 올릴까요?"]
    desk.agree = False
    add.click()
    assert desk.asked == asked
    expect(desk).to_have_url(base + "#quote/1")
    desk.agree = True
    add.click()
    assert desk.asked == asked * 2
    desk.asked.clear()
    source = desk.locator("#orderForm .name a")

    def brought():
        expect(names(desk)).to_have_text(["제어", "새 센서"])
        expect(source).to_have_text([f"견적서 {number} R1 ↗"] * 2)
        for link in source.all():
            expect(link).to_have_attribute("href", "#quote/1/1")
        expect(desk.locator("#orderForm .specToggle").nth(1)).to_contain_text("2층")
        expect(desk.locator("#orderForm [name=quantity]").nth(0)).to_have_value("10")
        expect(desk.locator("#orderForm [name=quantity]").nth(1)).to_have_value("20")

    brought()
    expect(desk.locator("#orderOwner b")).to_have_text("고객사　테스트 전자")
    desk.evaluate("location.hash='orders'")
    expect(desk.locator("h1")).to_contain_text("수주 목록")
    assert desk.asked == []
    # 새 리비전을 쓰기 시작해도 불러온 리비전으로 이어진다.
    desk.visit("orders/new?quote=1")
    brought()
    change_estimate(db, "revise")
    submit(desk).click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    # 올린 뒤에는 신규 모델이 제품 분석을 기다린다고 알리고 그리로 가는 길을 보인다.
    note = desk.locator("#products > .note")
    expect(note).to_contain_text("분석 중인 모델 1개는 제품 분석을 마치면 대기가 됩니다.")
    expect(note.locator("a")).to_have_attribute("href", "#quotes/o4")
    expect(desk.locator("#orderForm .state em")).to_have_text(["대기", "분석"])
    brought()
    assert db.execute("SELECT product_id,estimate_id,revision,type FROM order_model WHERE order_id=4 ORDER BY id").fetchall() == [
        (1, 1, 1, "반복"), (db.execute("SELECT max(id) FROM product").fetchone()[0], 1, 1, "신규")]
    source.first.click()
    expect(desk).to_have_url(base + "#quote/1/1")


def waiting_mail(db, title, company=1, address=None):
    return db.execute("INSERT INTO mail(sender,sender_company_id,sender_address,title) VALUES ('발주 담당',%s,%s,%s) RETURNING id", (company, address, title)).fetchone()[0]


def new_board(desk, route="orders/new?customer=1", brought=False):  # noqa: F811
    """전원 8개를 적은 새 발주. 견적서에서 불러왔으면(brought) 그대로 둔다. 올리는 요청은 desk.posts에 모인다."""
    desk.posts = []
    desk.on("request", lambda request: request.method == "POST" and desk.posts.append(request.url.rsplit("/", 1)[1]))
    desk.visit(route)
    if brought:
        return expect(names(desk)).to_have_count(2)
    add_product(desk, 3)
    line(desk, 0).locator("[name=quantity]").fill("8")


def unread(desk, on):  # noqa: F811
    """메일을 새로 읽지 못하게 하거나 푼다."""
    desk.route("**/overview", lambda route: route.fulfill(status=503)) if on else desk.unroute("**/overview")


def linked(db):
    return db.execute("SELECT order_id,mid,note FROM order_mail WHERE order_id>1 ORDER BY 1,2").fetchall()


@both
def test_choose_order_mails(desk, db):
    """이은 메일이 없으면 이 고객사에서 온 미등록 메일을 알린다. 저절로 고르지 않고, 고른 것을 모두 이어 올린다."""
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,'김담당','buyer@first.test')")
    by_company, by_address = waiting_mail(db, "회사로 아는 발주서"), waiting_mail(db, "주소로 아는 발주서", None, " Buyer@First.test ")
    for title, company, address in (("다른 고객사", 2, None), ("도메인만 같음", None, "other@first.test"), ("모르는 메일", None, None)):
        waiting_mail(db, title, company, address)
    desk.visit("orders/new?quote=1")
    expect(names(desk)).to_have_count(2)
    submit(desk).click()
    finder, hits = desk.locator("#finder"), desk.locator("#finder .hit")
    send = finder.get_by_role("button", name="연결하고 올리기")
    expect(finder.locator("h2")).to_have_text("연결할 발주 메일")
    expect(finder).to_contain_text("이 고객사에서 온 미등록 메일이 2통 있습니다. 이 발주의 메일이면 골라 주세요.")
    expect(hits.locator("b")).to_have_text(["주소로 아는 발주서", "회사로 아는 발주서"])
    expect(finder.locator(":checked")).to_have_count(0)
    expect(send).to_be_disabled()
    # 찾는 말을 바꿔도 고른 메일은 남는다.
    finder.get_by_role("searchbox").fill("회사로")
    expect(hits).to_have_count(1)
    hits.locator("input").check()
    finder.get_by_role("searchbox").fill("주소로")
    expect(hits.locator("b")).to_have_text(["회사로 아는 발주서", "주소로 아는 발주서"])
    expect(finder.locator(":checked")).to_have_count(1)
    hits.locator("input").nth(1).check()
    send.click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    assert linked(db) == [(4, by_company, ""), (4, by_address, "")] and desk.asked == []
    expect(desk.locator("#linkedMails [data-mail]")).to_have_count(2)
    desk.visit("mail?state=등록 완료")
    for mid in (by_company, by_address):
        expect(desk.locator(f".mailbox a[href^='#mail/{mid}']")).to_be_visible()


@pytest.mark.parametrize("route", ["orders/new?customer=1", "orders/new?quote=1"])
def test_mail_arrived_while_writing(desk, db, route):
    """적는 동안 온 메일도 올리기 전에 알린다. 메일을 읽는 동안에는 잠겨 두 번 눌러도 한 번이고, 고르기 전에는 올리지 않는다."""
    new_board(desk, route, brought="quote" in route)
    mine, held = waiting_mail(db, "적는 동안 온 발주서"), hold(desk, "**/overview", "GET")
    submit(desk).evaluate("button=>{button.click();button.click()}")
    wait_for(desk, held)
    expect(said(desk)).to_have_text("새로 온 메일을 확인하는 중입니다.")
    for part in ("#orderOwner", "#memo", "#related", "#orderForm"):
        assert desk.locator(part).evaluate("el=>el.inert")
    finder = desk.locator("#finder")
    expect(finder).to_be_hidden()
    held[0].continue_()
    finder.locator(f"input[value='{mine}']").check()
    assert desk.posts == [] and len(held) == 1
    expect(said(desk)).to_be_empty()
    finder.get_by_role("button", name="연결하고 올리기").click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    assert desk.posts == ["orders"] and linked(db) == [(4, mine, "")]


def test_mails_not_read(desk, db):
    """메일을 읽지 못하면 저절로 올리지 않고 묻는다. 그만두면 적은 값과 초점이 남고, 다시 확인해 읽히면 메일을 고르게 한다."""
    mine = waiting_mail(db, "발주서")
    new_board(desk)
    finder = desk.locator("#finder")
    button = lambda name: finder.get_by_role("button", name=name)  # noqa: E731
    unread(desk, True)
    submit(desk).click()
    expect(finder).to_contain_text("새로 온 메일을 확인하지 못했습니다.")
    expect(finder.locator("button")).to_have_text(["취소", "메일 없이 올리기", "다시 확인"])
    button("취소").click()
    expect(finder).to_be_hidden()
    expect(submit(desk)).to_be_focused()
    expect(said(desk)).to_be_empty()
    expect(line(desk, 0).locator("[name=quantity]")).to_have_value("8")
    submit(desk).click()
    expect(button("다시 확인")).to_be_focused()
    button("다시 확인").click()
    expect(finder).to_contain_text("새로 온 메일을 확인하지 못했습니다.")
    unread(desk, False)
    button("다시 확인").click()
    expect(finder.locator(f"input[value='{mine}']")).to_be_visible()
    button("취소").click()
    unread(desk, True)
    submit(desk).click()
    expect(button("다시 확인")).to_be_visible()
    assert desk.posts == [] and desk.asked == []
    unread(desk, False)
    button("메일 없이 올리기").click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    assert desk.posts == ["orders"] and linked(db) == []


def test_left_while_reading_mails(desk, db):
    """메일을 읽는 동안 나가면 저장하지 않은 내용이라고 묻고, 나간 뒤에는 창을 열지도 올리지도 않는다."""
    waiting_mail(db, "발주서")
    new_board(desk)
    held = hold(desk, "**/overview", "GET")
    submit(desk).click()
    wait_for(desk, held)
    desk.evaluate("location.hash='orders'")
    expect(desk.locator("h1")).to_contain_text("수주 목록")
    with desk.expect_response("**/overview"):
        held[0].continue_()
    settle(desk)
    desk.wait_for_timeout(200)
    expect(desk.locator("#finder")).to_be_hidden()
    assert desk.posts == [] and desk.asked == ["저장하지 않은 내용이 있습니다. 저장하지 않고 나갈까요?"]


@pytest.mark.parametrize("answer", ["취소", "Escape", "메일 없이 올리기"])
def test_order_without_mail(desk, db, answer):
    """그만두면 올리지 않고 적은 값과 초점이 남는다. 메일 없이 올리면 두 번 눌러도 발주는 하나다."""
    waiting_mail(db, "발주서")
    new_board(desk)
    submit(desk).click()
    finder = desk.locator("#finder")
    expect(finder).to_be_visible()
    assert desk.posts == []
    if answer == "메일 없이 올리기":
        finder.get_by_role("button", name=answer).evaluate("button=>{button.click();button.click()}")
        expect(desk.locator("h1")).to_have_text("발주 상세")
        assert desk.posts == ["orders"] and lines_of(db, 4) == [("전원", 8, None, "대기")] and linked(db) == []
        return
    desk.keyboard.press("Escape") if answer == "Escape" else finder.get_by_role("button", name=answer).click()
    expect(finder).to_be_hidden()
    expect(submit(desk)).to_be_focused()
    expect(line(desk, 0).locator("[name=quantity]")).to_have_value("8")
    assert desk.posts == [] and lines_of(db, 4) == []
    submit(desk).click()
    expect(finder).to_be_visible()


@pytest.mark.parametrize("case", ["다른 고객사의 메일뿐", "견적에 이은 메일뿐", "이은 메일이 있음", "메일에서 연 발주", "올린 발주"])
def test_mails_not_asked(desk, db, case):
    """알릴 메일이 없거나 이미 이었으면 묻지 않고 올린다. 올린 발주를 고칠 때도 묻지 않는다."""
    mine = waiting_mail(db, "발주서", 2 if case == "다른 고객사의 메일뿐" else 1)
    if case == "견적에 이은 메일뿐":
        db.execute("INSERT INTO quote_mail(quote_id,mid) VALUES (1,%s)", (mine,))
    new_board(desk, {"메일에서 연 발주": f"orders/new?mail={mine}&customer=1", "올린 발주": "orders/3"}.get(case, "orders/new?customer=1"))
    if case == "이은 메일이 있음":
        desk.locator("#linkedMails header button").click()
        desk.locator("#finder .hit", has_text="추가 발주").click()
        desk.locator("#finder").get_by_role("button", name="연결").click()
        expect(desk.locator("#linkedMails [data-mail]")).to_have_count(1)
    submit(desk).click()
    if case == "올린 발주":
        expect(said(desk)).to_have_text("저장했습니다.")
    else:
        expect(desk.locator("h1")).to_have_text("발주 상세")
        assert [mid for _, mid, _ in linked(db)] == {"이은 메일이 있음": [3], "메일에서 연 발주": [mine]}.get(case, [])
    expect(desk.locator("#finder")).to_be_hidden()


def test_chosen_mail_taken(desk, db):
    """고르는 사이 다른 사람이 그 메일로 먼저 올렸으면 까닭이 보이고 적은 값과 고른 메일이 남는다. 빼면 다시 묻고, 그 메일은 나오지 않는다."""
    mine, other = waiting_mail(db, "발주서"), waiting_mail(db, "다른 발주서")
    new_board(desk)
    line(desk, 0).locator("[name=quantity]").fill("9")
    submit(desk).click()
    finder = desk.locator("#finder")
    finder.locator(f"input[value='{mine}']").check()
    with db.transaction():
        app.create_order(db, new_order(model("전원", 3, 1), mails=[mine]))
    finder.get_by_role("button", name="연결하고 올리기").click()
    expect(said(desk)).to_contain_text(f"이어 둔 메일로 이미 올린 발주({number_of(db, rid=4)})가 있습니다.")
    expect(line(desk, 0).locator("[name=quantity]")).to_have_value("9")
    kept = desk.locator("#linkedMails [data-mail]")
    expect(kept).to_have_attribute("data-mail", str(mine))
    submit(desk).click()
    expect(said(desk)).to_contain_text("이미 올린 발주")
    expect(finder).to_be_hidden()
    kept.locator(".remove").click()
    submit(desk).click()
    finder.locator(f"input[value='{other}']").check()
    expect(finder.locator(".hit")).to_have_count(1)
    finder.get_by_role("button", name="연결하고 올리기").click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    assert desk.posts == ["orders"] * 3 and linked(db)[1:] == [(5, other, "")]


@both
def test_choose_a_revision(desk, db):
    """보낸 리비전을 먼저 골라 두고 다른 리비전도 고를 수 있다. 작성하는 중이어도 되고, 앞 리비전을 보다가 누르면 그 리비전이 들어간다."""
    note = desk.locator(".linkedOrders small")
    desk.visit("quote/1")
    expect(note).to_have_text("R1 (보내지 않음)의 내용이 들어갑니다.")
    change_estimate(db, "send")
    desk.visit("quote/1")
    expect(desk.locator('.linkedOrders a[href="#orders/new?quote=1"]')).to_be_visible()
    expect(note).to_have_count(0)
    for pieces in (777, 9):
        change_estimate(db, "revise")
        save_sheet(db, [row(model="제어", product=1, pcs=pieces, price=5)])
        if pieces == 777:
            finish_reanalysis(db, 1)
            change_estimate(db, "complete")
    db.execute("UPDATE product SET min_drill=0.15 WHERE id=1")
    quantity, source = desk.locator("#orderForm [name=quantity]"), desk.locator("#orderForm .name a")
    desk.visit("quote/1")
    expect(desk.locator(".linkedOrders small")).to_have_text("R1의 내용이 들어갑니다.")
    desk.locator('.linkedOrders a[href="#orders/new?quote=1"]').click()
    expect(quantity.first).to_have_value("10")
    expect(source.first).to_contain_text("R1")
    expect(desk.locator("#orderNotes")).to_contain_text("제품이 바뀌어 견적할 때의 값을 넣었습니다. 최소드릴 없음 (지금 0.15)")
    desk.visit("quote/1/2")
    expect(desk.locator(".linkedOrders small")).to_have_text("R2 (보내지 않음)의 내용이 들어갑니다.")
    desk.locator('.linkedOrders a[href="#orders/new?quote=1&revision=2"]').click()
    expect(quantity).to_have_count(1)
    expect(quantity).to_have_value("777")
    desk.visit("orders/new?customer=1")
    desk.locator("#findEstimate").click()
    choice = desk.locator("#finder .hit select")
    expect(choice.locator("option")).to_have_text(["R2 (보내지 않음)", "R1"])
    expect(choice).to_have_value("1")
    choice.select_option("2")
    desk.locator('#finder [data-estimate-id="1"]').click()
    expect(quantity).to_have_value("777")
    submit(desk).click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    assert db.execute("SELECT revision,quantity FROM order_model WHERE order_id=4").fetchall() == [(2, 777)]


@both
def test_bring_another_estimate(desk, db):
    """새 발주에서 견적서를 찾아 불러온다. 이미 발주에 이어진 견적서면 먼저 묻고, 읽지 못한 값도 알린다. 이름 없는 모델은 올리지 못한다."""
    app.create_estimate(db, {"customer": 1})
    save_sheet(db, [row(pcs=3, kit=3, price=5, material="FR-4", layers="4~6")], 2)
    legacy_revision(db, 2)
    app.create_estimate(db, {"customer": 1})  # 작성하지 않은 견적서는 불러오지 못한다.
    # 아직 발주에 이어지지 않은 견적서는 묻지 않고 연다.
    desk.visit("quote/2")
    desk.locator('.linkedOrders a[href="#orders/new?quote=2"]').click()
    expect(names(desk)).to_have_count(1)
    assert desk.asked == []
    desk.visit("orders/new?customer=1")
    desk.locator("#findEstimate").click()
    hits = desk.locator("#finder .hit")
    expect(hits).to_have_count(2)
    # 리비전이 하나여도 보내지 않은 것임을 알린다.
    expect(hits.filter(has_text="R1 (보내지 않음)")).to_have_count(2)
    expect(hits.filter(has_text=number_of(db, "estimate"))).to_contain_text(f"이어진 발주　{number_of(db)}")
    desk.locator("#finder [type=search]").fill("없는 말")
    expect(desk.locator("#finder .found")).to_have_text("'없는 말'이 든 견적서가 없습니다.")
    desk.locator("#finder [type=search]").fill("")
    # 묻고 그만두면 창과 적던 목록이 그대로다. 이어지지 않은 견적서는 묻지 않는다.
    desk.agree = False
    desk.locator('#finder [data-estimate-id="1"]').click()
    assert desk.asked == [f"이 견적서는 이미 {number_of(db)}에 이어져 있습니다. 그래도 불러올까요?"]
    desk.locator('#finder [data-estimate-id="2"]').click()
    expect(desk.locator("#finder")).to_be_hidden()
    expect(names(desk)).to_have_text(["모델명 없음"])
    assert len(desk.asked) == 1
    expect(desk.locator("#orderNotes")).to_have_text(f"{number_of(db, 'estimate', 2)}　1번 줄의 층수를 읽지 못해 비웠습니다: 4~6")
    submit(desk).click()
    expect(said(desk)).to_have_text("1번 줄의 모델명을 적어 주세요.")
    names(desk).click()
    desk.locator("#productDialog [name=name]").fill("이름을 적은 보드")
    desk.locator("#productDialog [type=submit]").click()
    submit(desk).click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    assert lines_of(db, 4) == [("이름을 적은 보드", 3, None, "대기")]


@both
def test_edit_lines(desk, db):
    """수량과 납기를 고치고 모델을 복사하고 뺀다. 투입하거나 취소한 모델은 저장해도 그대로지만 복사할 수 있다."""
    desk.visit("orders/1")
    expect(desk.locator("#products > b span")).to_have_text("3")
    expect(submit(desk)).to_be_disabled()
    expect(line(desk, 2).locator("input, .remove")).to_have_count(0)
    line(desk, 2).locator(".specToggle").click()
    expect(desk.locator("#orderForm .specRow")).to_contain_text("규격 변경")
    line(desk, 0).locator("[name=quantity]").fill("12")
    expect(said(desk)).to_have_text("저장되지 않은 변경사항이 있습니다.")
    line(desk, 0).locator("[name=due_date]").fill("")
    line(desk, 2).locator(".copy").click()
    dialog = desk.locator("#productDialog")
    expect(dialog.locator(".note").first).to_contain_text("‘뺄 보드’의 값을 복사했습니다.")
    dialog.locator("[name=name]").fill("다시 넣은 보드")
    dialog.locator("[type=submit]").click()
    expect(names(desk)).to_have_text(["제어", "전원", "뺄 보드", "다시 넣은 보드"])
    expect(line(desk, 3)).to_contain_text("저장 전")
    line(desk, 3).locator("[name=quantity]").fill("4")
    # 다시 그려도 펼친 사양은 그대로다.
    expect(desk.locator("#orderForm .specRow")).to_contain_text("규격 변경")
    desk.agree = False
    line(desk, 1).locator(".remove").click()
    expect(names(desk)).to_have_count(4)
    desk.agree = True
    line(desk, 1).locator(".remove").click()
    assert desk.asked == ["‘전원’ 모델을 뺄까요?"] * 2
    expect(names(desk)).to_have_text(["제어", "뺄 보드", "다시 넣은 보드"])
    submit(desk).click()
    expect(said(desk)).to_have_text("저장했습니다.")
    expect(submit(desk)).to_be_disabled()
    assert lines_of(db) == [("제어", 12, None, "대기"), ("뺄 보드", 5, None, "취소"), ("다시 넣은 보드", 4, None, "대기")]
    assert db.execute("SELECT type,product_id=(SELECT max(id) FROM product) FROM order_model WHERE id=5").fetchone() == ("신규", True)
    assert history(db)[-3:] == ["model_remove", "model_edit", "model_add"]


@both
def test_models_under_analysis(desk, db):
    """분석 중인 모델도 고치고 뺄 수 있지만 투입할 수 없고, 메뉴의 대기 수와 사양서, 견적서의 찾기 창에는 들지 않는다."""
    with db.transaction():
        app.create_order(db, new_order(model("새 보드", quantity=3), model("둘째 보드", quantity=4), model("제어", 1)))
    app.create_estimate(db, {"customer": 1})
    desk.visit("orders/4")
    state, note = desk.locator("#orderForm .state em"), desk.locator("#products > .note")
    expect(state).to_have_text(["분석", "분석", "대기"])
    expect(state.first).to_have_class("drafting")
    expect(desk.locator("#waiting")).to_have_text("3")
    expect(note).to_contain_text("분석 중인 모델 2개는 제품 분석을 마치면 대기가 됩니다.")
    # 이름과 수량, 사양을 고친다.
    line(desk, 0).locator("[name=quantity]").fill("30")
    names(desk).first.click()
    dialog = desk.locator("#productDialog")
    expect(dialog.locator("h2")).to_have_text("제품 수정")
    expect(dialog.locator("[name=material]")).to_have_value("")  # 처음 값은 제품 분석에서만 넣는다.
    dialog.locator("[name=layers]").fill("6")
    dialog.locator("[type=submit]").click()
    line(desk, 1).locator(".remove").click()
    submit(desk).click()
    expect(said(desk)).to_have_text("저장했습니다.")
    expect(note).to_contain_text("분석 중인 모델 1개는")
    assert db.execute("SELECT spec->'layers',quantity,analysis FROM order_model WHERE order_id=4 ORDER BY id").fetchall() == [(6, 30, "분석"), (None, 10, "")]
    choose(desk, 5, "취소", pick="취소")
    give_reason(desk)
    expect(state).to_have_text(["취소", "대기"])
    expect(note).to_have_count(0)
    choose(desk, 5, "재개", pick="재개")
    expect(state).to_have_text(["분석", "대기"])
    # 목록에서 '분석'으로 거르고, 사양서와 견적서의 찾기 창에는 없다.
    desk.visit("orders")
    desk.locator("#list .filter", has_text="분석").click()
    expect(desk.locator("#list tr[data-id] .name > a")).to_have_text(["새 보드"])
    desk.visit("specs/new")
    desk.locator(".bring").click()
    expect(desk.locator(".waitingModels tbody b").first).to_be_visible()
    expect(desk.locator(".waitingModels tbody", has_text="새 보드")).to_have_count(0)
    desk.locator("#finder .productActions button").first.click()
    desk.visit("quote/2")
    desk.locator(".findOrder").click()
    expect(desk.locator("#finder [data-order-model='7']")).to_have_count(1)
    expect(desk.locator("#finder [data-order-model='5']")).to_have_count(0)
    # 분석을 마치면 대기가 되어 모두 할 수 있다.
    finish_analysis(db)
    desk.visit("orders/4")
    expect(state).to_have_text(["대기", "대기"])
    expect(note).to_have_count(0)
    choose(desk, 5, "투입", "취소", pick="투입")
    expect(state).to_have_text(["투입", "대기"])


@both
def test_saved_while_analyzed(desk, db):
    """열어 둔 발주를 저장하기 전에 분석이 저장됐으면 옛 사양으로 덮어쓰지 않고 알린다."""
    with db.transaction():
        app.create_order(db, new_order(model("새 보드", quantity=3)))
    desk.visit("orders/4")
    line(desk, 0).locator("[name=quantity]").fill("30")
    app.analyze_model(db, analysis(db, 5, True, layers=8))
    submit(desk).click()
    expect(said(desk)).to_contain_text("다른 화면에서 이 수주를 먼저 바꿨습니다.")
    expect(line(desk, 0).locator("[name=quantity]")).to_have_value("30")
    assert db.execute("SELECT spec->'layers',quantity,analysis FROM order_model WHERE id=5").fetchone() == (8, 3, "완료")


@both
def test_product_dialog_keeps_the_order(desk, db):
    """제품 창에서 고치거나 새 모델을 넣어도 적던 수량, 납기, 메모와 다른 줄이 남는다. 닫으면 적던 자리로 돌아온다."""
    previous = db.execute("SELECT thickness FROM product WHERE id=1").fetchone()[0]
    desk.visit("orders/1")
    dialog, memo = desk.locator("#productDialog"), desk.locator("#memoText")
    line(desk, 0).locator("[name=quantity]").fill("33")
    line(desk, 1).locator("[name=due_date]").fill("2027-03-04")
    memo.fill("적던 메모")

    def kept():
        expect(line(desk, 0).locator("[name=quantity]")).to_have_value("33")
        expect(line(desk, 1).locator("[name=due_date]")).to_have_value("2027-03-04")
        expect(memo).to_have_value("적던 메모")

    names(desk).nth(0).click()
    expect(dialog.locator(".note")).to_contain_text(["사양은 이 발주에 저장됩니다. 제품 기본 사양은 분석 완료 시에만 갱신합니다."])
    dialog.locator("[name=thickness]").fill("1.6")
    expect(dialog.locator("[name=type]")).to_have_value("수정")
    dialog.locator("[type=submit]").click()
    expect(dialog).to_be_hidden()
    expect(line(desk, 0).locator(".specToggle")).to_contain_text("1.6")
    expect(line(desk, 0).locator("td").nth(1)).to_have_text("수정")
    kept()
    # 그만두면 아무것도 바뀌지 않는다.
    names(desk).nth(1).click()
    dialog.locator("[name=thickness]").fill("9")
    dialog.locator(".productActions [type=button]").click()
    expect(line(desk, 1).locator(".specToggle")).not_to_contain_text("9")
    # 빈 수량이 없으면 찾기 단추로, 있으면 그 칸으로 돌아온다.
    desk.locator("#orderForm .findItem").click()
    desk.locator("#finder .productActions button").click()
    expect(desk.locator("#orderForm .findItem")).to_be_focused()
    add_product(desk, 3)
    expect(line(desk, 3).locator("[name=quantity]")).to_be_focused()
    desk.keyboard.type("5")
    # 찾는 제품이 없으면 찾던 말로 새 제품을 적는다.
    desk.locator("#orderForm .findItem").click()
    desk.locator("#finder [type=search]").fill("없던 보드")
    desk.locator("#finder .newProduct").click()
    expect(dialog.locator("[name=name]")).to_have_value("없던 보드")
    dialog.locator("[type=submit]").click()
    expect(names(desk)).to_have_text(["제어", "전원", "뺄 보드", "전원", "없던 보드"])
    line(desk, 4).locator("[name=quantity]").fill("6")
    kept()
    submit(desk).click()
    expect(said(desk)).to_have_text("저장했습니다.")
    expect(memo).to_have_value("적던 메모")
    assert lines_of(db) == [("제어", 33, "2027-01-20", "대기"), ("전원", 1200, "2027-03-04", "대기"), ("뺄 보드", 5, None, "취소"),
                            ("전원", 5, None, "대기"), ("없던 보드", 6, None, "대기")]
    assert db.execute("SELECT thickness,(SELECT memo FROM sales_order WHERE id=1) FROM product WHERE id=1").fetchone() == (previous, "급한 발주")


@both
def test_status(desk, db):
    """대기인 모델을 투입하거나 취소하고, 다시 대기로 되돌린다. 취소에는 사유가 있어야 하고 적던 값이 있으면 먼저 묻는다."""
    desk.visit("orders/1")
    state, dialog = desk.locator("#orderForm .state em"), desk.locator("#cancelDialog")
    expect(state).to_have_text(["대기", "대기", "취소"])
    choose(desk, 1, "투입", "취소", pick="투입")
    expect(state.nth(0)).to_have_text("투입")
    expect(line(desk, 0).locator("input, .remove")).to_have_count(0)
    names(desk).nth(0).click()
    expect(desk.locator("#productDialog .note")).to_have_text(["투입한 모델이라 고칠 수 없습니다. 대기로 되돌리면 고칠 수 있습니다."])
    desk.locator("#productDialog .productActions button").click()
    choose(desk, 1, "대기로 되돌리기", pick="대기로 되돌리기")
    expect(state.nth(0)).to_have_text("대기")

    line(desk, 0).locator("[name=quantity]").fill("99")
    desk.agree = False
    choose(desk, 2, "투입", "취소", pick="취소")
    assert desk.asked == ["저장하지 않은 내용은 사라집니다. 계속할까요?"]
    expect(dialog).to_be_hidden()
    expect(line(desk, 0).locator("[name=quantity]")).to_have_value("99")
    line(desk, 0).locator("[name=quantity]").fill("10")
    choose(desk, 2, "투입", "취소", pick="취소")
    expect(dialog.locator("b")).to_have_text("전원")
    dialog.get_by_role("button", name="모델 취소").click()
    assert dialog.locator("[name=reason]").evaluate("el=>el.validity.valueMissing")
    dialog.locator("[name=reason]").fill(" 재고로 대신함 ")
    dialog.get_by_role("button", name="모델 취소").click()
    expect(dialog).to_be_hidden()
    expect(state).to_have_text(["대기", "취소", "취소"])
    expect(desk.locator('[data-model="2"]')).to_be_focused()
    assert db.execute("SELECT status,cancel_reason FROM order_model WHERE id=2").fetchone() == ("취소", "재고로 대신함")
    choose(desk, 2, "재개", pick="재개")
    expect(state).to_have_text(["대기", "대기", "취소"])
    assert db.execute("SELECT status,cancel_reason FROM order_model WHERE id=2").fetchone() == ("대기", "")
    assert len(desk.asked) == 1 and history(db)[-4:] == ["model_release", "model_resume", "model_cancel", "model_resume"]
    # 목록에서도 바꾼다. 사양서에 든 모델은 사양서에서 빼야 한다.
    desk.visit("orders")
    desk.agree = True
    with desk.expect_event("dialog"):
        choose(desk, 4, "대기로 되돌리기", pick="대기로 되돌리기")
    sheet = number_of(db, "spec_sheet")
    assert desk.asked[1:] == [f"사양서 {sheet}에 들어 있는 모델입니다. 사양서 {sheet}에서 빼 주세요."]
    choose(desk, 1, "투입", "취소", pick="투입")
    expect(desk.locator('#list [data-id="1"] em')).to_have_text("투입")


@both
def test_changed_somewhere_else_first(desk, db):
    """다른 곳에서 먼저 바꿨으면 저장도 상태 변경도 거절한다. 적던 값은 화면에 남고 DB와 이력은 그대로다."""
    desk.visit("orders/1")
    save(db, 1, model("제어", 1, 77, id=1), model("전원", 3, 1200, id=2))
    before = lines_of(db), history(db), db.execute("SELECT version FROM sales_order WHERE id=1").fetchone()
    late = "다른 화면에서 이 수주를 먼저 바꿨습니다. 새로고침해 확인해 주세요."
    choose(desk, 1, "투입", "취소", pick="투입")
    expect(desk.locator("#orderForm .state em").nth(0)).to_have_text("대기")
    settle(desk)
    assert desk.asked == [late]
    choose(desk, 1, "투입", "취소", pick="취소")
    dialog = desk.locator("#cancelDialog")
    dialog.locator("[name=reason]").fill("적던 사유")
    dialog.get_by_role("button", name="모델 취소").click()
    expect(dialog.locator("[role=status]")).to_have_text(late)
    expect(dialog.locator("[name=reason]")).to_have_value("적던 사유")
    dialog.get_by_role("button", name="닫기").click()
    line(desk, 0).locator("[name=quantity]").fill("55")
    line(desk, 1).locator("[name=due_date]").fill("2027-05-05")
    submit(desk).click()
    expect(said(desk)).to_have_text(late)
    expect(line(desk, 0).locator("[name=quantity]")).to_have_value("55")
    expect(line(desk, 1).locator("[name=due_date]")).to_have_value("2027-05-05")
    expect(submit(desk)).to_be_enabled()
    assert desk_value(desk, "desk=>desk.unsaved()") is True
    assert (lines_of(db), history(db), db.execute("SELECT version FROM sales_order WHERE id=1").fetchone()) == before
    desk.reload()
    expect(line(desk, 0).locator("[name=quantity]")).to_have_value("77")


@both
def test_deletion(desk, db):
    """상세에서 삭제하면 목록으로 간다. 투입한 모델이 있으면 삭제할 수 없고 그 까닭이 보인다."""
    change(db, 1, "투입")
    desk.visit("orders/1")
    dialog = desk.locator("#deleteDialog")
    desk.locator(".deleteRecord").click()
    expect(dialog).to_contain_text("투입한 모델이 있는 수주는 삭제할 수 없습니다. 대기로 되돌린 뒤 삭제해 주세요.")
    expect(dialog.locator(".confirmDelete")).to_have_count(0)
    dialog.get_by_role("button", name="닫기", exact=True).click()
    change(db, 1, "대기")
    desk.locator(".deleteRecord").click()
    dialog.locator(".confirmDelete").click()
    expect(desk.locator("h1")).to_have_text("수주 목록 1")
    assert db.execute("SELECT id FROM sales_order ORDER BY id").fetchall() == [(2,), (3,)] and history(db)[-1] == "delete"
    # 사양서에 든 모델이 있으면 그 사양서를 보인다.
    desk.visit("orders/2")
    desk.locator(".deleteRecord").click()
    expect(dialog.locator('.dependencies a[href="#specs/1"]')).to_contain_text(number_of(db, "spec_sheet"))
    expect(dialog.locator(".confirmDelete")).to_have_count(0)


@both
def test_reading_only(desk, db, monkeypatch):
    """조회만 하는 사용자에게는 고치는 칸이 없다. 사양은 펴 볼 수 있고 새 발주 주소로 가면 목록이 열린다."""
    permit(monkeypatch)
    desk.visit("orders")
    expect(desk.locator("#newOrder")).to_be_disabled()
    expect(desk.locator("#quoteModels")).to_be_disabled()
    expect(desk.locator("#list .pick input:enabled, [data-model]")).to_have_count(0)
    expect(desk.locator("#list tr[data-id] em")).to_have_count(4)
    desk.visit("orders/1")
    expect(desk.locator("#orderForm input, #orderForm .remove, [data-model], #linkedMails button, #memo button")).to_have_count(0)
    expect(desk.locator("#orderForm .tableActions button:enabled, .copy:enabled, #orderForm footer button:enabled")).to_have_count(0)
    expect(desk.locator("#memoText")).not_to_be_editable()
    expect(desk.locator("#memo [role=status]")).to_have_text("조회 전용입니다.")
    line(desk, 0).locator(".specToggle").click()
    expect(desk.locator("#orderForm .specRow")).to_contain_text("FR-4")
    names(desk).nth(0).click()
    expect(desk.locator("#productDialog h2")).to_have_text("제품 보기")
    expect(desk.locator("#productDialog input:enabled, #productDialog [type=submit]")).to_have_count(0)
    desk.locator("#productDialog .productActions button").click()
    desk.visit("orders/new")
    expect(desk.locator("h1")).to_have_text("수주 목록 4")


@both
def test_orders_only(desk, db, monkeypatch):
    """수주 권한만 있으면 등록된 제품으로만 올린다. 제품이 이어지지 않은 모델이 있으면 까닭을 보이고 저장을 막는다."""
    permit(monkeypatch, "orders")
    desk.visit("orders")
    expect(desk.locator("#newOrder")).to_be_enabled()
    expect(desk.locator("#list .pick input:enabled")).to_have_count(0)
    desk.visit("orders/new?quote=1")
    expect(names(desk)).to_have_text(["제어", "새 센서"])
    expect(line(desk, 1).locator(".name")).to_contain_text("제품 미연결")
    expect(line(desk, 0).locator(".name")).not_to_contain_text("제품 미연결")
    expect(desk.locator("#orderForm .newProduct")).to_be_disabled()
    expect(desk.locator("#orderForm .copy:enabled")).to_have_count(0)
    expect(submit(desk)).to_be_disabled()
    expect(said(desk)).to_have_text("제품 등록 권한이 없습니다. 제품이 연결되지 않은 모델을 빼고 저장해 주세요.")
    line(desk, 1).locator(".remove").click()
    expect(said(desk)).to_be_empty()
    names(desk).click()
    expect(desk.locator("#productDialog [name=name]")).to_be_disabled()
    desk.locator("#productDialog [name=array_cols]").fill("2")
    desk.locator("#productDialog [name=array_rows]").fill("3")
    desk.locator("#productDialog [type=submit]").click()
    before = db.execute("SELECT * FROM product ORDER BY id").fetchall()
    submit(desk).click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    assert db.execute("SELECT type,spec->'array_cols',spec->'array_rows' FROM order_model WHERE order_id=4").fetchall() == [("수정", 2, 3)]
    assert db.execute("SELECT * FROM product ORDER BY id").fetchall() == before
