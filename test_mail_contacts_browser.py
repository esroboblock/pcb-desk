"""메일 상세의 주소마다 보이는 소속과 연락처 창. 추가와 수정, 겹칠 때, 저장하지 못했을 때, 권한, 닫기 전에 묻기."""
import pytest

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import settle  # noqa: E402
from test_mail_browser import both, desk, permit, virtual  # noqa: E402,F401
from test_product_dialog import page  # noqa: E402,F401
from test_virtual_mail import enabled  # noqa: E402,F401

pytestmark = pytest.mark.browser
ONE, MANY, NEW, SAME = "one@hanbit.example", "buy@shared.example", "new@hanbit.example", "new@naver.com"


@pytest.fixture
def letters(desk, db):  # noqa: F811
    """메일 2의 보낸 사람은 한 고객사, 받는 사람은 여러 고객사, 참조는 새 주소다. 새 주소는 답장(메일 4)의 보낸 사람이기도 하다."""
    db.execute("DELETE FROM customer_contact")
    hanbit, serim = (db.execute("INSERT INTO customer(name) VALUES (%s) RETURNING id", (name,)).fetchone()[0] for name in ("한빛전자", "세림전자"))
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (%s,'하나',%s),(%s,'구매팀',%s),(%s,'자재팀',%s)", (hanbit, ONE, hanbit, MANY, serim, MANY))
    db.execute("UPDATE mail SET sender='하나',sender_address=%s,recipients=%s,recipient_names=%s,cc=%s,cc_names=%s,title='문의' WHERE id=2",
               (ONE, [MANY, "desk@example.test"], ["구매팀", ""], ["New@Hanbit.example"], ["김영수"]))
    db.execute("INSERT INTO mail(sender,sender_address,recipients,title,reply_to) VALUES ('김영수',%s,'{desk@example.test}','RE: 문의',2)", (NEW,))
    desk.hanbit, desk.serim = hanbit, serim
    return desk


def owner(page, address, mail=2):  # noqa: F811
    return page.locator(f'.turn[data-mail="{mail}"] .addressOwner[data-address="{address}"]')


def panel(page):  # noqa: F811
    return page.locator("#contactPanel")


def saved(db):
    return db.execute("SELECT customer_id,name,address,phone FROM customer_contact ORDER BY id").fetchall()


@both
def test_add_and_edit(letters, db):
    """네 경우가 세 자리에서 맞게 보인다. 새 고객사와 함께 추가하면 펼친 메일의 같은 주소에 모두 보이고, 업무와 메일 원문은 그대로다."""
    papers = lambda: [db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() for table in ("quote", "sales_order", "estimate", "estimate_revision")] + [  # noqa: E731
        db.execute("SELECT sender,sender_address,recipients,cc,sender_company_id FROM mail ORDER BY id").fetchall()]
    before = papers()
    letters.visit("mail/2")
    other = letters.locator('.turn[data-mail="4"] .toggle')
    other.click()
    expect(owner(letters, ONE)).to_contain_text("한빛전자 · 하나")
    expect(owner(letters, MANY)).to_contain_text("고객사 2곳")
    expect(owner(letters, "desk@example.test")).to_have_text("사내 주소")
    for mail in (2, 4):
        expect(owner(letters, NEW, mail)).to_have_text("＋ 연락처")

    owner(letters, NEW).locator("button").click()
    form = panel(letters).locator("form")
    assert [form.locator(f"[name={name}]").input_value() for name in ("customer", "name", "address", "phone")] == ["", "김영수", NEW, ""]
    expect(form.locator(".choices button").first).to_have_text("한빛전자hanbit.example · 도메인 일치")
    form.get_by_role("button", name="저장", exact=True).click()
    expect(form.locator("[role=status]")).to_have_text("고객사를 찾아 골라 주세요.")
    form.locator("[name=customer]").fill("새빛")
    form.get_by_role("button", name="＋ ‘새빛’ 고객사 신규 등록").click()
    expect(form.locator(".fresh")).to_be_visible()
    assert db.execute("SELECT count(*) FROM customer WHERE name='새빛'").fetchone()[0] == 0
    form.locator("[name=phone]").fill("02-000-0000")
    form.get_by_role("button", name="저장", exact=True).click()
    expect(panel(letters)).to_be_hidden()
    for mail in (2, 4):
        expect(owner(letters, NEW, mail)).to_contain_text("새빛 · 김영수")
    expect(owner(letters, NEW).locator("button")).to_be_focused()
    fresh, = db.execute("SELECT id FROM customer WHERE name='새빛'").fetchone()
    assert saved(db)[-1] == (fresh, "김영수", NEW, "02-000-0000")

    # 여러 곳이면 고른 한 건을 연다.
    owner(letters, MANY).locator("button").click()
    panel(letters).get_by_role("button", name="세림전자 · 자재팀").click()
    expect(panel(letters).get_by_role("link", name="고객사 상세 ↗")).to_have_attribute("href", f"#customers/{letters.serim}")
    panel(letters).get_by_role("button", name="← 목록").click()
    panel(letters).get_by_role("button", name="한빛전자 · 구매팀").click()
    panel(letters).locator("[name=name]").fill("구매 1팀")
    panel(letters).get_by_role("button", name="변경 저장").click()
    expect(panel(letters)).to_be_hidden()
    assert saved(db)[1] == (letters.hanbit, "구매 1팀", MANY, "")
    assert papers() == before and letters.errors == []


def test_refused(letters, db):
    """고객사만 등록되면 다시 저장해도 하나뿐이다. 이미 있는 고객사와 주소는 그것을 고르거나 연다. 먼저 고친 사람이 있으면 덮어쓰지 않는다."""
    letters.visit("mail/2")
    form, status = panel(letters).locator("form"), panel(letters).locator("[role=status]")
    save = form.get_by_role("button", name="저장", exact=True)
    letters.route("**/customer-contacts", lambda route: route.abort())
    owner(letters, NEW).locator("button").click()
    form.locator("[name=customer]").fill("새빛")
    form.locator(".newCustomer").click()
    save.click()
    expect(status).to_contain_text("고객사는 등록했습니다. 저장 결과를 확인하지 못했습니다.")
    letters.unroute("**/customer-contacts")
    save.click()
    expect(panel(letters)).to_be_hidden()
    assert db.execute("SELECT count(*) FROM customer WHERE name='새빛'").fetchone()[0] == 1 and len(saved(db)) == 4

    # 답만 끊겨 저장된 것은 다시 보내지 않는다. 주소가 없으면 서버도 겹친 것을 모른다.
    db.execute("DELETE FROM customer_contact WHERE address=%s", (NEW,))
    letters.visit("mail/2")
    letters.route("**/customer-contacts", lambda route: (route.fetch(), route.abort()))
    owner(letters, NEW).locator("button").click()
    form.locator("[data-customer]", has_text="세림전자").click()
    form.locator("[name=address]").fill("")
    save.click()
    expect(status).to_contain_text("저장 결과를 확인하지 못했습니다.")
    save.click()
    expect(panel(letters)).to_be_hidden()
    letters.unroute("**/customer-contacts")
    assert [row[1:] for row in saved(db)][3:] == [("김영수", "", "")]

    # 이 화면이 모르는 고객사와 연락처를 다른 화면에서 먼저 추가했다.
    late, = db.execute("INSERT INTO customer(name) VALUES ('늦빛') RETURNING id").fetchone()
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (%s,'먼저',%s)", (late, NEW))
    owner(letters, NEW).locator("button").click()
    form.locator("[name=customer]").fill("늦빛")
    form.locator(".newCustomer").click()
    save.click()
    status.get_by_role("button", name="이 고객사 선택").click()
    expect(status).to_have_text("")
    save.click()
    status.get_by_role("button", name="이 연락처 열기").click()
    expect(panel(letters).locator("h3")).to_have_text("연락처 상세")
    expect(form.locator("[name=name]")).to_have_value("먼저")

    db.execute("UPDATE customer_contact SET name='먼저 고침',version=version+1 WHERE address=%s", (NEW,))
    form.locator("[name=phone]").fill("02-111-1111")
    form.get_by_role("button", name="변경 저장").click()
    expect(status).to_contain_text("다른 화면에서 고치거나 지운 담당자입니다.")
    expect(form.locator("[name=phone]")).to_have_value("02-111-1111")
    status.get_by_role("button", name="새 내용 보기").click()
    expect(form.locator("[name=name]")).to_have_value("먼저 고침")
    expect(form.locator("[name=phone]")).to_have_value("")
    assert saved(db)[-1] == (late, "먼저 고침", NEW, "")


def test_ask_before_leaving(letters, db):
    """적던 값이 있으면 닫거나 다른 메일로 옮기기 전에 한 번 묻는다. 자료를 다시 읽거나 같은 메일을 다시 그려도 적던 값이 남는다."""
    letters.visit("mail/2")
    button, name = owner(letters, ONE).locator("button"), panel(letters).locator("[name=name]")
    button.click()
    letters.keyboard.press("Escape")
    expect(panel(letters)).to_be_hidden()
    expect(button).to_be_focused()

    button.click()
    name.fill("적던 이름")
    for leave in (lambda: letters.keyboard.press("Escape"), lambda: panel(letters).get_by_role("button", name="닫기").click(),
                  lambda: letters.locator(".detail h2").click(), lambda: letters.locator('.item[href^="#mail/1"]').click(),
                  lambda: letters.evaluate("location.hash='mail/1'")):
        letters.agree, letters.asked[:] = False, []
        leave()
        settle(letters)
        assert len(letters.asked) == 1
        expect(name).to_have_value("적던 이름")
        assert letters.evaluate("location.hash").startswith("#mail/2")
    letters.evaluate("window.onhashchange()")
    settle(letters)
    expect(name).to_have_value("적던 이름")
    letters.agree, letters.asked[:] = True, []
    letters.keyboard.press("Escape")
    expect(panel(letters)).to_be_hidden()
    expect(button).to_be_focused()
    assert len(letters.asked) == 1 and saved(db)[0][1] == "하나" and letters.errors == []


def test_public_domain_and_permission(letters, db, monkeypatch):
    """누구나 쓰는 도메인은 일치라고 알리지 않는다. 고객사 변경 권한이 없으면 볼 수만 있고, 업무의 연결된 메일에는 이름만 보인다."""
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (%s,'개인','a@naver.com')", (letters.hanbit,))
    db.execute("UPDATE mail SET cc=%s WHERE id=2", ([SAME],))
    letters.visit("mail/2")
    owner(letters, SAME).locator("button").click()
    expect(panel(letters).locator("[data-customer]").first).to_be_visible()
    expect(panel(letters).locator(".choices")).not_to_contain_text("도메인 일치")
    db.execute("UPDATE mail SET sender_address=%s WHERE id=1", (ONE,))
    letters.visit("quote/1")
    letters.locator("#linkedMails summary").first.click()
    linked = letters.locator(f'#linkedMails .addressOwner[data-address="{ONE}"]')
    expect(linked).to_have_text("한빛전자 · 하나")
    expect(linked.locator("button")).to_have_count(0)

    permit(monkeypatch, "mail")
    letters.visit("mail/2")
    expect(owner(letters, SAME)).to_have_text("")
    db.execute("UPDATE mail SET recipients=%s WHERE id=4", ([ONE, MANY],))
    letters.visit("mail/2")
    letters.locator('.turn[data-mail="4"] .toggle').click()
    expect(owner(letters, ONE, 4)).to_contain_text("한빛전자 · 하나")
    expect(owner(letters, MANY, 4)).to_contain_text("고객사 2곳")
    expect(owner(letters, NEW, 4)).to_have_text("")
    owner(letters, ONE).locator("button").click()
    expect(panel(letters).locator("[name=name]")).not_to_be_editable()
    expect(panel(letters).get_by_role("button", name="변경 저장")).to_have_count(0)


def test_register_for_another_customer(letters, db):
    """A사에 저장된 사람의 메일로 B사의 견적요청을 접수해도 A사의 연락처는 그대로다."""
    letters.visit("mail/2")
    before = saved(db)
    letters.locator("#customer").select_option(str(letters.serim))
    save = letters.locator(".contactSave input")
    if save.count():
        save.uncheck()
    letters.locator("#register").click()
    expect(letters.locator('.linkedWork .workLine')).to_contain_text("세림전자")
    assert db.execute("SELECT customer_id FROM quote WHERE mid=2").fetchone()[0] == letters.serim
    assert saved(db) == before


def add_sender(page, customer):  # noqa: F811
    """메일 4의 보낸 사람을 고객사의 연락처로 추가한다."""
    owner(page, NEW, 4).locator("button").click()
    panel(page).locator("[data-customer]", has_text=customer).click()
    panel(page).get_by_role("button", name="저장", exact=True).click()
    expect(panel(page)).to_be_hidden()


def test_entry_follows_contacts(letters, db):
    """연락처를 추가하면 접수 칸의 담당자 목록에 바로 보이고 고른 값은 남는다. 고르지 않은 고객사는 고르지 않으며, 이어서 접수해도 연락처는 하나다."""
    customer, person, keep = letters.locator("#customer"), letters.locator(".contactPick select"), letters.locator(".contactSave")
    forget = lambda: db.execute("DELETE FROM customer_contact WHERE address=%s", (NEW,))  # noqa: E731
    letters.visit("all/4")
    add_sender(letters, "한빛전자")
    expect(customer).to_have_value("")
    letters.evaluate("location.hash='mail/2'")
    expect(owner(letters, ONE)).to_be_visible()
    assert letters.asked == []

    # 사람이 고른 담당자는 둔다. 그 연락처를 지우면 비운다.
    forget()
    letters.visit("all/4")
    customer.select_option(label="한빛전자")
    person.select_option(label=f"구매팀 · {MANY}")
    add_sender(letters, "한빛전자")
    expect(person.locator("option", has_text="김영수")).to_have_count(1)
    expect(person.locator("option:checked")).to_contain_text("구매팀")
    db.execute("DELETE FROM customer_contact WHERE name='구매팀'")
    owner(letters, NEW, 4).locator("button").click()
    panel(letters).locator("[name=phone]").fill("02-000-0000")
    panel(letters).get_by_role("button", name="변경 저장").click()
    expect(panel(letters)).to_be_hidden()
    expect(person).to_have_value("")
    expect(customer.locator("option:checked")).to_have_text("한빛전자")
    forget()
    letters.visit("all/4")
    customer.select_option(label="세림전자")
    expect(keep.locator("input")).to_be_checked()
    add_sender(letters, "세림전자")
    expect(customer.locator("option:checked")).to_have_text("세림전자")
    expect(keep).to_be_hidden()
    expect(person.locator("option:checked")).to_contain_text("김영수")
    letters.locator("#register").click()
    expect(letters.locator(".linkedWork .workLine")).to_contain_text("세림전자")
    added = db.execute("SELECT id FROM customer_contact WHERE address=%s", (NEW,)).fetchall()
    assert len(added) == 1 and db.execute("SELECT customer_id,contact_id FROM quote WHERE mid=4").fetchone() == (letters.serim, added[0][0])


def test_ask_once(letters):
    """연락처 창과 접수 칸에 모두 적은 것이 있어도 옮길 때 한 번만 묻고, 옮기지 않으면 둘 다 남는다. 새 탭으로 여는 링크는 묻지도 닫지도 않는다."""
    letters.visit("mail/2")
    customer, name, other = letters.locator("#customer"), panel(letters).locator("[name=name]"), letters.locator('.item[href^="#mail/1"]')
    customer.select_option(label="세림전자")
    owner(letters, ONE).locator("button").click()
    name.fill("적던 이름")

    def kept(asked):
        settle(letters)
        assert len(letters.asked) == asked and letters.evaluate("location.hash").startswith("#mail/2")
        expect(name).to_have_value("적던 이름")
        expect(customer.locator("option:checked")).to_have_text("세림전자")

    other.click(modifiers=["ControlOrMeta"])
    kept(0)
    letters.agree = False
    other.click()
    kept(1)
    letters.agree = True
    other.click()
    expect(panel(letters)).to_be_hidden()
    expect(letters.locator('.turn[data-mail="1"]')).to_be_visible()
    assert len(letters.asked) == 2 and letters.errors == []
