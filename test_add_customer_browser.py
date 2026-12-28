"""고객사를 고르는 네 화면과 고객사 목록에서 고객사를 추가하고, 하던 일을 이어서 하는 화면."""
import os

import pytest

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect

from test_orders_browser import add_product, desk, line, page, permit, submit  # noqa: E402,F401

pytestmark = pytest.mark.browser
both = pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)


def add(page, name, given=""):  # noqa: F811
    """[＋ 고객사 추가]로 연 창에 채워진 이름을 보고 적어 보낸다."""
    page.locator(".addCustomer:visible").click()
    box = page.locator("#customerDialog")
    expect(box.get_by_label("고객사명")).to_have_value(given)
    box.get_by_label("고객사명").fill(name)
    box.get_by_role("button", name="추가", exact=True).click()
    return box


@both
def test_from_a_mail(desk, db):
    """목록에 없는 업체의 메일에서 추가하고 화면을 옮기지 않고 올린다. 담당자로 저장할지도 고른 것처럼 묻는다."""
    db.execute("INSERT INTO mail(sender,sender_address,title,body) VALUES ('김담당','kim@example.test','첫 거래','보드')")
    desk.visit("mail/4")
    desk.locator("article").evaluate("article=>{article.dataset.same='그대로'}")
    chosen = desk.locator("#customer option:checked")
    # 이미 있는 이름이면 그 고객사를 고르게 한다. 다른 화면에서 방금 추가한 고객사도 고를 수 있다.
    db.execute("INSERT INTO customer(name) VALUES ('방금 추가')")
    box = add(desk, "방금  추가")
    expect(box.locator("[role=status]")).to_contain_text("이미 있는 고객사입니다: 방금 추가")
    box.get_by_role("button", name="이 고객사 선택").click()
    expect(chosen).to_have_text("방금 추가")
    box = add(desk, " 새  <b>업체</b> ")
    expect(box).to_be_hidden()
    expect(chosen).to_have_text("새 <b>업체</b>")
    expect(desk.locator(".contactSave")).to_have_text("이 주소(kim@example.test)를 새 <b>업체</b>의 담당자로 저장")
    expect(desk.locator("article")).to_have_attribute("data-same", "그대로")
    desk.locator("#register").click()
    expect(desk.locator('.detail a[href="#quotes/2"]')).to_be_visible()
    assert db.execute("SELECT c.name,k.name FROM quote q JOIN customer c ON c.id=customer_id JOIN customer_contact k ON k.customer_id=c.id WHERE q.id=2").fetchone() == ("새 <b>업체</b>", "김담당")
    assert desk.asked == []


def test_first_customer(web, db):
    """고객사가 하나도 없을 때도 추가할 수 있고, 새로고침한 뒤 찾기와 상세, 견적요청 접수에 쓴다."""
    db.execute("INSERT INTO mail(sender,title,body) VALUES ('김담당','첫 거래','보드')")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        try:
            tab = browser.new_page()
            tab.goto(f"{web}/#customers")
            tab.locator("#newCustomer").click()
            tab.get_by_label("고객사명").fill("첫 업체")
            tab.get_by_role("button", name="추가", exact=True).click()
            expect(tab.locator("#app h2")).to_have_text("첫 업체")
            tab.goto("about:blank")
            tab.goto(f"{web}/#customers")
            tab.locator("#list input").fill("첫")
            tab.locator("#list table a").click()
            expect(tab.locator("#app h2")).to_have_text("첫 업체")
            tab.goto(f"{web}/#mail/1")
            tab.locator("#customer").select_option(label="첫 업체")
            tab.locator("#register").click()
            expect(tab.locator('.detail a[href="#quotes/1"]')).to_be_visible()
        finally:
            browser.close()
    assert db.execute("SELECT c.name FROM quote JOIN customer c ON c.id=customer_id").fetchone() == ("첫 업체",)


def test_from_a_new_order(desk, db):
    """발주를 적다가 추가해도 메모와 펼친 메일, 메일의 메모가 남고, 찾던 말이 이름에 채워진다."""
    desk.visit("orders/new?mail=3")
    desk.locator("#memoText").fill("오전 납품")
    desk.locator("#linkedMails .mailNote input").fill("첫 발주")
    desk.locator("#orderOwner input").fill("새 업체")
    add(desk, "새 업체 주식회사", given="새 업체")
    expect(desk.locator("#orderOwner b")).to_have_text("고객사　새 업체 주식회사")
    expect(desk.locator("#memoText")).to_have_value("오전 납품")
    expect(desk.locator("#linkedMails details")).to_have_attribute("open", "")
    expect(desk.locator("#linkedMails .mailNote input")).to_have_value("첫 발주")


def test_from_a_product_and_an_estimate(desk, db):
    """제품을 적다가 추가해도 적은 값이 남는다. 신규 견적에서는 추가한 고객사를 찾아 두고, 고른 뒤에 견적서를 만든다."""
    desk.visit("products")
    desk.locator(".newProduct").click()
    dialog = desk.locator("#productDialog")
    dialog.locator("[name=name]").fill("적던 보드")
    dialog.locator("[name=width]").fill("50")
    dialog.locator("[name=height]").fill("40")
    add(desk, "제품 업체")
    expect(dialog.locator("[name=customer_id] option:checked")).to_have_text("제품 업체")
    expect(dialog.locator("[name=width]")).to_have_value("50")
    dialog.locator("[type=submit]").click()
    expect(dialog).to_be_hidden()
    assert db.execute("SELECT c.name FROM product p JOIN customer c ON c.id=p.customer_id WHERE p.name='적던 보드'").fetchone() == ("제품 업체",)
    desk.visit("estimates")
    desk.locator("#newEstimate").click()
    desk.locator("#finder input").fill("견적")
    add(desk, "견적 업체", given="견적")
    expect(desk.locator("#finder .hit b")).to_have_text(["견적 업체"])
    expect(desk.locator("#finder [data-customer]")).to_be_focused()
    assert db.execute("SELECT count(*) FROM estimate").fetchone() == (1,)
    desk.keyboard.press("Enter")
    expect(desk.locator("#app h2").first).to_contain_text("견적 업체")
    assert db.execute("SELECT c.name FROM estimate e JOIN customer c ON c.id=e.customer_id WHERE e.id=2").fetchone() == ("견적 업체",)


@both
def test_list_and_rename(desk, db, monkeypatch):
    """목록에서 추가하면 상세가 열리고, 상세에서 이름을 고친다. 고치지 못하면 까닭을 알리고 적은 이름을 남긴다. 권한이 없으면 할 수 없다."""
    desk.visit("customers")
    desk.locator("#newCustomer").click()
    box = desk.locator("#customerDialog")
    box.get_by_label("고객사명").fill("새 업체")
    box.get_by_role("button", name="추가", exact=True).click()
    title = desk.locator("#app h2")
    expect(title).to_have_text("새 업체")
    rename, name, save = desk.locator("#renameCustomer"), box.get_by_label("고객사명"), box.get_by_role("button", name="저장")
    rename.click()
    expect(name).to_have_value("새 업체")
    name.fill("다른 고객")
    save.click()
    expect(box.locator("[role=status]")).to_have_text("이미 있는 고객사입니다: 다른 고객")
    expect(name).to_have_value("다른 고객")
    name.fill("고친 업체")
    save.click()
    expect(title).to_have_text("고친 업체")
    expect(box).to_be_hidden()
    # 새 이름으로 고르고 찾는다.
    desk.visit("mail/3")
    desk.locator("#customer").select_option(label="고친 업체")
    desk.visit("customers")
    desk.locator("#list input").fill("고친")
    desk.locator("#list table a").click()
    expect(title).to_have_text("고친 업체")
    db.execute("UPDATE customer SET version=version+1 WHERE id=3")
    rename.click()
    name.fill("늦은 이름")
    save.click()
    expect(box.locator("[role=status]")).to_have_text("다른 화면에서 고치거나 삭제한 고객사입니다. 새로고침해 확인해 주세요.")
    assert db.execute("SELECT name FROM customer WHERE id=3").fetchone() == ("고친 업체",)
    permit(monkeypatch, "quotes", "orders", "estimates", "products")
    for route, button in (("customers", "#newCustomer"), ("customers/3", "#renameCustomer")):
        desk.visit(route)
        expect(desk.locator(button)).to_be_disabled()
    for route in ("mail/3", "orders/new"):
        desk.visit(route)
        expect(desk.locator("#customer, #orderOwner input").first).to_be_visible()
        expect(desk.locator(".addCustomer")).to_have_count(0)
