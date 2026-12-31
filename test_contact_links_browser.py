"""고객사를 고를 때 담당자를 함께 고르거나 추가하고, 견적요청과 발주와 견적서로 이어지는 화면."""
import pytest

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import hold, settle, wait_for  # noqa: E402
from test_orders_browser import add_product, desk, history, line, page, permit, said, submit  # noqa: E402,F401

pytestmark = pytest.mark.browser
both = pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)


@pytest.fixture
def people(db, desk):  # noqa: F811
    """담당자 1~3은 테스트 전자, 4는 다른 고객의 담당자다. 메일 4는 저장하지 않은 주소, 5는 담당자 1의 주소에서 왔다."""
    for cid, name, address, phone in ((1, "<b>김</b>", "kim@example.test", "02-000-1111"), (1, "이담당", "", "02-000-2222"), (1, "이담당", "", ""),
                                      (2, "박담당", "park@example.test", "")):
        db.execute("INSERT INTO customer_contact(customer_id,name,address,phone) VALUES (%s,%s,%s,%s)", (cid, name, address, phone))
    for sender, address in (("새 사람", "new@example.test"), ("김담당", "Kim@example.test")):
        db.execute("INSERT INTO mail(sender,sender_address,title,body) VALUES (%s,%s,'문의','보드')", (sender, address))
    return desk


def add(page, name, address="", phone=""):  # noqa: F811
    """[＋ 담당자 추가]로 연 창에 적어 보낸다."""
    page.locator(".addContact:visible").first.click()
    box = page.locator("#customerDialog")
    for label, value in (("담당자 이름", name), ("메일 주소", address), ("전화번호", phone)):
        box.get_by_label(label).fill(value)
    box.get_by_role("button", name="추가", exact=True).click()
    return box


@both
def test_from_a_mail(people, db):
    """고객사를 고르면 그 고객사의 담당자만 고를 수 있고, 고르면 보낸 사람을 저장하지 않는다. 고객사를 바꾸면 비워진다. 추가한 담당자는 바로 골라진다."""
    people.visit("mail/4")
    customer, person, chosen = people.locator("#customer"), people.locator(".contactPick select"), people.locator(".contactPick option:checked")
    save = people.locator(".contactSave").get_by_role("checkbox")
    expect(people.locator(".contactPick")).to_be_hidden()
    customer.select_option("1")
    # 기호와 한글 사이의 정렬 순서는 DB 로캘에 따른다. 동명이인은 ID 순이다.
    labels = {1: "<b>김</b> · kim@example.test · 02-000-1111", 2: "이담당 · 02-000-2222", 3: "이담당"}
    people_ids = db.execute("SELECT id FROM customer_contact WHERE id IN (1,2,3) ORDER BY name,id")
    expect(person.locator("option")).to_have_text(["담당자 선택 안 함", *(labels[i] for i, in people_ids)])
    expect(chosen).to_have_text("담당자 선택 안 함")
    expect(save).to_be_checked()
    person.select_option("2")
    expect(save).to_be_disabled()
    expect(save).not_to_be_checked()
    person.select_option("")
    expect(save).to_be_enabled()
    expect(save).to_be_checked()
    person.select_option("2")
    customer.select_option("2")
    expect(chosen).to_have_text("담당자 선택 안 함")
    expect(save).to_be_checked()
    # 이미 저장된 주소면 그 담당자를 고르게 한다.
    box = add(people, "박 과장", "PARK@example.test")
    expect(box.locator("[role=status]")).to_contain_text("이미 이 고객사의 담당자로 저장된 주소입니다.")
    box.get_by_role("button", name="이 담당자 선택").click()
    expect(chosen).to_have_text("박담당 · park@example.test")
    customer.select_option("1")
    expect(add(people, "최 <i>부장</i>", phone="02-000-3333")).to_be_hidden()
    expect(chosen).to_have_text("최 <i>부장</i> · 02-000-3333")
    expect(save).to_be_disabled()
    people.locator("#register").click()
    people.locator('.detail a[href="#quote/2"]').click()
    expect(people.locator(".linked")).to_contain_text("담당자　최 <i>부장</i>")
    assert db.execute("SELECT customer_id,contact_id FROM quote WHERE id=2").fetchone() == (1, 5)
    assert db.execute("SELECT count(*) FROM customer_contact").fetchone() == (5,)


@both
def test_to_an_order(people, db):
    """주소가 저장된 담당자는 골라져 있고, 바꿔 고른 담당자는 발주로 이어진다. 올린 발주에서는 고르는 대로 저장한다."""
    people.visit("mail/5")
    chosen, person = people.locator(".contactPick option:checked"), people.locator(".contactPick select")
    expect(chosen).to_contain_text("<b>김</b>")
    people.locator("#receive").click()
    expect(people.locator("h1")).to_have_text("발주 모델 추가")
    expect(chosen).to_contain_text("<b>김</b>")
    people.visit("mail/5")
    person.select_option("2")
    people.locator("#receive").click()
    expect(people.locator("h1")).to_have_text("발주 모델 추가")
    expect(chosen).to_have_text("이담당 · 02-000-2222")
    add_product(people, 1)
    line(people, 0).locator("[name=quantity]").fill("5")
    # 고르는 사이 지워졌으면 알리고 적은 것을 남긴다.
    db.execute("DELETE FROM customer_contact WHERE id=2")
    submit(people).click()
    expect(said(people)).to_contain_text("고른 담당자가 이 고객사에 없습니다.")
    expect(line(people, 0).locator("[name=quantity]")).to_have_value("5")
    person.select_option("3")
    submit(people).click()
    expect(people.locator("h1")).to_have_text("발주 상세")
    expect(chosen).to_have_text("이담당")
    assert db.execute("SELECT contact_id FROM sales_order WHERE id=4").fetchone() == (3,)
    with people.expect_response("**/order-contacts"):
        person.select_option("1")
    expect(person).to_be_focused()
    assert db.execute("SELECT contact_id FROM sales_order WHERE id=4").fetchone() == (1,)
    assert history(db)[-1] == "contact"
    # 저장하지 않은 모델이 있으면 바꾸지 않고 적은 값을 남긴다.
    line(people, 0).locator("[name=quantity]").fill("7")
    with people.expect_event("dialog"):
        person.select_option("")
    assert people.asked == ["저장하지 않은 발주 모델이 있습니다. 먼저 저장해 주세요."]
    expect(chosen).to_contain_text("<b>김</b>")
    expect(line(people, 0).locator("[name=quantity]")).to_have_value("7")
    line(people, 0).locator("[name=quantity]").fill("5")
    db.execute("UPDATE sales_order SET version=version+1 WHERE id=4")
    with people.expect_event("dialog"):
        person.select_option("3")
    assert "다른 화면에서" in people.asked[-1]
    expect(chosen).to_contain_text("<b>김</b>")


@pytest.mark.parametrize("done", [True, False], ids=["저장", "거절"])
def test_models_are_locked_while_the_contact_is_saved(people, db, done):
    """발주의 담당자를 저장하는 동안에는 수량과 납기를 고치거나 견적서의 모델을 넣을 수 없다. 그사이 적은 메모는 남는다. 거절되면 고른 담당자를 되돌리고 다시 고칠 수 있다."""
    people.visit("orders/1")
    person, quantity, due = people.locator(".contactPick select"), line(people, 0).locator("[name=quantity]"), line(people, 0).locator("[name=due_date]")
    late = hold(people, "**/estimate-models/**", "GET")
    people.locator("#findEstimate").click()
    people.locator("#finder [data-estimate-id]").click()
    wait_for(people, late)
    people.locator("#finder .productActions button").click()
    held = hold(people, "**/order-contacts")
    person.select_option("2")
    wait_for(people, held)
    for field in (quantity, due):
        field.scroll_into_view_if_needed()
        settle(people)
        field.click(force=True)
        people.keyboard.type("11")
    expect(quantity).to_have_value("10")
    expect(due).to_have_value("2027-01-20")
    people.asked.clear()
    with people.expect_event("dialog"):
        late[0].continue_()
    assert people.asked == ["저장하는 중이라 견적서의 모델을 넣지 않았습니다. 저장이 끝난 뒤 다시 불러와 주세요."]
    people.locator("#memoText").fill("적던 메모")
    people.locator("#linkedMails .mailNote input").fill("적던 메일 메모")
    if done:
        held[0].continue_()
        expect(person).to_have_value("2")
        expect(people.locator(".contactPick")).not_to_have_attribute("inert", "")
        assert db.execute("SELECT contact_id FROM sales_order WHERE id=1").fetchone() == (2,)
    else:
        with people.expect_event("dialog"):
            held[0].fulfill(status=409, json={"message": "바꿀 수 없습니다."})
        expect(person).to_have_value("")
    expect(people.locator("#memoText")).to_have_value("적던 메모")
    expect(people.locator("#linkedMails .mailNote input")).to_have_value("적던 메일 메모")
    expect(people.locator("#orderForm [data-line]")).to_have_count(3)
    quantity.fill("12")
    expect(said(people)).to_have_text("저장되지 않은 변경사항이 있습니다.")


def test_new_estimate(people, db):
    """신규 견적에서 고객사와 함께 고른 담당자의 이름과 전화가 견적서에 적힌다. 찾는 말을 바꿔도 고른 것이 남는다."""
    people.visit("estimates")
    people.locator("#newEstimate").click()
    words, row = people.locator("#finder input"), people.locator('#finder [data-hit="1"]')
    row.locator("select").select_option("2")
    words.fill("테스트")
    expect(row.locator("option:checked")).to_have_text("이담당 · 02-000-2222")
    add(people, "최부장", phone="02-000-3333")
    expect(row.locator("option:checked")).to_have_text("최부장 · 02-000-3333")
    expect(row.locator("[data-customer]")).to_be_focused()
    people.keyboard.press("Enter")
    expect(people.locator("#sheetForm [name=person]")).to_have_value("최부장")
    expect(people.locator("#sheetForm [name=contact]")).to_have_value("02-000-3333")


def test_in_a_customer(people, db, monkeypatch):
    """고객사 상세에서 담당자를 추가하고 전화를 고친다. 권한이 없으면 추가하지 못하고 고르기만 한다."""
    db.execute("INSERT INTO customer(name) VALUES ('빈 업체')")
    people.visit("customers/3")
    people.locator("#newContact").click()
    box = people.locator("#customerDialog")
    box.get_by_label("담당자 이름").fill("첫 담당")
    box.get_by_role("button", name="추가", exact=True).click()
    rows = people.locator(".contacts tbody tr")
    expect(rows).to_have_count(1)
    expect(box).to_be_hidden()
    rows.get_by_role("button", name="고치기").click()
    rows.get_by_label("전화번호").fill("02-000-4444")
    people.locator("#newContact").click()
    assert people.asked == ["저장하지 않은 내용이 있습니다. 먼저 저장해 주세요."]
    rows.get_by_role("button", name="저장").click()
    expect(rows).to_contain_text("02-000-4444")
    assert db.execute("SELECT name,address,phone FROM customer_contact WHERE customer_id=3").fetchall() == [("첫 담당", "", "02-000-4444")]
    permit(monkeypatch, "quotes", "orders", "estimates")
    people.visit("customers/3")
    expect(people.locator("#newContact")).to_be_disabled()
    people.visit("mail/4")
    people.locator("#customer").select_option("1")
    expect(people.locator(".contactPick select")).to_be_enabled()
    expect(people.locator(".addContact")).to_have_count(0)
    db.execute("UPDATE sales_order SET contact_id=1,party=party||jsonb_build_object('person','<b>김</b>') WHERE id=1")
    permit(monkeypatch, "quotes")
    people.visit("orders/1")
    expect(people.locator(".detail")).to_contain_text("담당자　<b>김</b>")
    expect(people.locator(".contactPick")).to_have_count(0)
