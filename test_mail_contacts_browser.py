"""메일 상세의 주소마다 보이는 소속과 연락처 창. 추가와 수정, 겹칠 때, 저장하지 못했을 때, 권한, 닫기 전에 묻기."""
import pytest

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import finish, hold_reads, reading, settle  # noqa: E402
from test_mail_browser import both, desk, heard, items, listen, new_tab, permit, virtual  # noqa: E402,F401
from test_mail_works_browser import link  # noqa: E402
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


def cut(page, *, reached):  # noqa: F811
    """연락처 저장의 첫 답을 끊는다. reached면 서버에는 저장된 뒤다. 보낸 요청을 모아 돌려준다."""
    sent = []

    def answer(route):
        sent.append(route.request.post_data_json)
        if len(sent) > 1:
            return route.continue_()
        if reached:
            route.fetch()
        route.abort()

    page.unroute("**/customer-contacts")
    page.route("**/customer-contacts", answer)
    return sent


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

    # 이메일이 있으면 답만 끊긴 것을 다시 보내지 않는다.
    db.execute("DELETE FROM customer_contact WHERE address=%s", (NEW,))
    letters.visit("mail/2")
    sent = cut(letters, reached=True)
    owner(letters, NEW).locator("button").click()
    form.locator("[data-customer]", has_text="세림전자").click()
    save.click()
    expect(status).to_contain_text("저장 결과를 확인하지 못했습니다.")
    save.click()
    expect(panel(letters)).to_be_hidden()
    assert len(sent) == 1 and saved(db)[3:] == [(letters.serim, "김영수", NEW, "")]
    db.execute("DELETE FROM customer_contact WHERE address=%s", (NEW,))
    letters.visit("mail/2")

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


@both
@pytest.mark.parametrize("existing", [False, True], ids=["none", "existing"])
@pytest.mark.parametrize("fixed", [False, True], ids=["same", "phone"])
@pytest.mark.parametrize("reached", [False, True], ids=["lost", "stored"])
def test_unknown_without_address(letters, db, reached, fixed, existing):
    """이메일 없는 연락처의 답을 받지 못했다. 다시 저장해도 스스로 보내지 않고, 그 뒤 생긴 연락처를 열지 새로 추가할지 묻는다. 전부터 있던 같은 내용은 보이지 않는다."""
    if existing:
        db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (%s,'김영수','')", (letters.serim,))
    before = saved(db)
    letters.visit("mail/2")
    form, status = panel(letters).locator("form"), panel(letters).locator("[role=status]")
    save, sent = form.get_by_role("button", name="저장", exact=True), cut(letters, reached=reached)
    owner(letters, NEW).locator("button").click()
    form.locator("[data-customer]", has_text="세림전자").click()
    form.locator("[name=address]").fill("")
    save.click()
    expect(status).to_contain_text("저장 결과를 확인하지 못했습니다.")
    phone = "02-000-0000" if fixed else ""
    form.locator("[name=phone]").fill(phone)
    if fixed:
        # 고객사를 바꿔도 앞서 보낸 고객사에서 찾는다.
        form.locator("[name=customer]").fill("한빛전자")
        form.locator("[data-customer]").click()
    save.click()
    last = (letters.hanbit if fixed else letters.serim, "김영수", "", phone)
    opened, more = status.get_by_role("button", name="열기"), status.get_by_role("button", name="새로 추가")
    if reached:
        before = [*before, (letters.serim, "김영수", "", "")]
        expect(status).to_contain_text("세림전자에 새로 생긴 연락처가 있습니다.")
    else:
        expect(status).to_contain_text("앞의 저장이 아직 처리 중일 수 있습니다.")
    expect(opened).to_have_count(1 if reached else 0)
    expect(form.locator("[name=phone]")).to_have_value(phone)
    # 다시 눌러도 보내지 않는다. 꼭 적을 칸을 비우고 [새로 추가]를 눌렀던 것도 남지 않는다.
    form.locator("[name=name]").fill("")
    more.click()
    form.locator("[name=name]").fill("김영수")
    with letters.expect_response("**/products"):
        save.click()
    expect(more).to_be_enabled()
    assert len(sent) == 1 and saved(db) == before
    if reached and not existing:
        opened.click()
        expect(panel(letters).locator("h3")).to_have_text("연락처 상세")
        assert len(sent) == 1
        return
    more.click()
    expect(panel(letters)).to_be_hidden()
    assert len(sent) == 2 and saved(db) == [*before, last]


@both
def test_unknown_address_changed(letters, db):
    """이메일이 있는 연락처가 저장된 뒤 답이 끊겼고, 그사이 다른 화면에서 이메일을 고쳤다. 서버가 겹침을 막지 못하므로 스스로 보내지 않고 묻는다."""
    letters.visit("mail/2")
    form, status = panel(letters).locator("form"), panel(letters).locator("[role=status]")
    save, sent = form.get_by_role("button", name="저장", exact=True), cut(letters, reached=True)
    owner(letters, NEW).locator("button").click()
    form.locator("[data-customer]", has_text="세림전자").click()
    save.click()
    expect(status).to_contain_text("저장 결과를 확인하지 못했습니다.")
    db.execute("UPDATE customer_contact SET address='changed@hanbit.example',version=version+1 WHERE address=%s", (NEW,))
    save.click()
    status.get_by_role("button", name="김영수 · changed@hanbit.example 열기").click()
    expect(form.locator("[name=address]")).to_have_value("changed@hanbit.example")
    assert len(sent) == 1 and saved(db)[3:] == [(letters.serim, "김영수", "changed@hanbit.example", "")]


@both
def test_unknown_still_saving(letters, db):
    """첫 저장이 서버에서 처리 중일 때 답이 끊겼다. 다시 저장해도 보내지 않고, 끝난 뒤에는 새로 생긴 연락처로 보인다. 그사이 다른 화면에서 고쳤거나 다른 사람도 추가했으면 모두 보인다. 답을 받으면 동명이인도 묻지 않고 추가한다."""
    letters.visit("mail/2")
    # 요청은 그대로 가고 화면만 답을 받지 못한다.
    letters.evaluate("""() => {
      const real = fetch
      window.sent = 0
      window.fetch = (url, options) => {
        if (!String(url).includes('customer-contacts') || sent++) return real(url, options)
        real(url, options)
        return Promise.reject(new TypeError('끊김'))
      }
    }""")
    form, status = panel(letters).locator("form"), panel(letters).locator("[role=status]")
    save, opened = form.get_by_role("button", name="저장", exact=True), status.get_by_role("button", name="열기")
    before = saved(db)

    def again():
        with letters.expect_response("**/products"):
            save.click()
        expect(status.get_by_role("button", name="새로 추가")).to_be_enabled()
        assert letters.evaluate("sent") == 1

    def start():
        owner(letters, NEW).locator("button").click()
        form.locator("[data-customer]", has_text="세림전자").click()
        form.locator("[name=address]").fill("")
        save.click()

    with db.transaction():
        db.execute("SELECT 1 FROM customer WHERE id=%s FOR UPDATE", (letters.serim,))
        start()
        expect(status).to_contain_text("저장 결과를 확인하지 못했습니다.")
        again()
        expect(status).to_contain_text("앞의 저장이 아직 처리 중일 수 있습니다.")
    for _ in range(50):
        if len(saved(db)) > len(before):
            break
        letters.wait_for_timeout(100)
    again()
    expect(opened).to_have_text(["김영수 열기"])
    db.execute("UPDATE customer_contact SET phone='02-111-1111',version=version+1 WHERE name='김영수'")
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (%s,'다른 사람','')", (letters.serim,))
    form.locator("[name=phone]").fill("02-222-2222")
    again()
    expect(opened).to_have_count(2)
    status.get_by_role("button", name="김영수 · 02-111-1111 열기").click()
    expect(form.locator("[name=phone]")).to_have_value("02-111-1111")
    panel(letters).get_by_role("button", name="닫기").click()
    assert len(saved(db)) == len(before) + 2

    start()
    expect(panel(letters)).to_be_hidden()
    assert [row[1] for row in saved(db)][-3:] == ["김영수", "다른 사람", "김영수"] and letters.evaluate("sent") == 2


def read_again(page):  # noqa: F811
    """다른 화면에서 바뀐 것을 읽게, 메일 4를 함께 받은 다른 사람의 연락처를 고친다."""
    owner(page, ONE, 4).locator("button").click()
    phone = panel(page).locator("[name=phone]")
    phone.fill(phone.input_value() + "1")
    panel(page).get_by_role("button", name="변경 저장").click()
    expect(panel(page)).to_be_hidden()


@both
@pytest.mark.parametrize("first", [False, True], ids=["customer-first", "contact-first"])
def test_sender_of_another_customer(letters, db, first):
    """보낸 사람을 A사에 저장하는 것과 거래 고객사로 B사를 고르는 것은 어느 것을 먼저 해도 같다."""
    letters.visit("all/4")
    customer, keep = letters.locator("#customer"), letters.locator(".contactSave")
    steps = [lambda: customer.select_option(label="세림전자"), lambda: add_sender(letters, "한빛전자")]
    for step in reversed(steps) if first else steps:
        step()
    expect(keep.locator("small")).to_have_text("한빛전자의 담당자로 저장된 주소입니다.")
    expect(keep.locator("input")).not_to_be_checked()
    letters.locator("#register").click()
    expect(letters.locator(".linkedWork .workLine")).to_contain_text("세림전자")
    assert saved(db)[3:] == [(letters.hanbit, "김영수", NEW, "")]
    assert db.execute("SELECT customer_id,contact_id FROM quote WHERE mid=4").fetchone() == (letters.serim, None)


@both
def test_check_by_hand_stays(letters, db):
    """직접 켜거나 끈 체크는 소속이 바뀌어도 남고 안내만 바뀐다. 손대지 않은 체크는 소속이 없어지면 다시 켜진다. 담당자를 골라 막힌 동안에도 같다."""
    db.execute("UPDATE mail SET recipients=%s WHERE id=4", ([ONE],))
    keep, person = letters.locator(".contactSave"), letters.locator(".contactPick select")
    check, note = keep.locator("input"), keep.locator("small")

    def forget():
        db.execute("DELETE FROM customer_contact WHERE address=%s", (NEW,))
        read_again(letters)

    def start():
        letters.visit("all/4")
        letters.locator("#customer").select_option(label="세림전자")
        expect(check).to_be_checked()

    start()
    check.uncheck()
    check.check()
    add_sender(letters, "한빛전자")
    expect(note).to_have_text("한빛전자의 담당자로 저장된 주소입니다.")
    expect(check).to_be_checked()
    check.uncheck()
    forget()
    expect(note).to_have_count(0)
    expect(check).not_to_be_checked()

    start()
    person.select_option(label=f"자재팀 · {MANY}")
    expect(check).to_be_disabled()
    add_sender(letters, "한빛전자")
    expect(check).to_be_disabled()
    person.select_option("")
    expect(check).not_to_be_checked()
    forget()
    expect(check).to_be_checked()


@both
@pytest.mark.parametrize("chosen", [False, True], ids=["untouched", "chosen"])
def test_entry_hidden_and_back(letters, db, chosen):
    """업무가 이어져 접수 칸이 숨은 동안 연락처를 추가해도, 다시 보일 때 고른 고객사와 담당자가 맞다. 고르지 않았으면 비어 있고, 숨은 동안에는 옮길 때 묻지 않는다."""
    db.execute("UPDATE mail SET recipients=%s WHERE id=4", ([ONE],))
    customer, person, where = letters.locator("#customer"), letters.locator(".contactPick select"), letters.locator(".mailEntry")
    toggle = letters.get_by_role("button", name="견적·수주 접수")
    letters.visit("mail/4")
    if chosen:
        customer.select_option(label="세림전자")
        expect(person).to_have_value("")
    link(db, 4, order=1)
    read_again(letters)
    expect(customer).to_be_hidden()
    add_sender(letters, "세림전자")
    db.execute("DELETE FROM order_mail WHERE mid=4")
    read_again(letters)
    if where.is_hidden():
        toggle.click()
    expect(customer.locator("option:checked")).to_have_text("세림전자" if chosen else "거래 고객사 선택")
    if chosen:
        expect(person.locator("option:checked")).to_contain_text("김영수")
        expect(letters.locator(".contactSave")).to_be_hidden()
    link(db, 4, order=1)
    read_again(letters)
    expect(customer).to_be_hidden()
    letters.evaluate("location.hash='mail/1'")
    expect(letters.locator('.turn[data-mail="1"]')).to_be_visible()
    assert letters.asked == [] and letters.errors == []


def notify(page, db, title):  # noqa: F811
    """새 메일을 넣고, 다른 탭이 메일을 보냈을 때와 같은 알림을 보낸다."""
    db.execute("INSERT INTO mail(sender,title) VALUES ('담당자',%s)", (title,))
    listen(page)
    page.other.evaluate("new BroadcastChannel('mail:'+new URL('./',location.href).pathname).postMessage('refresh')")
    heard(page)


@pytest.fixture
def told(letters):
    letters.other = new_tab(letters)
    letters.other.goto(f"{letters.base}/#customers")
    return letters


@both
@pytest.mark.parametrize("joined", [True, False], ids=["ordered", "unregistered"])
def test_told_with_a_suggested_customer(told, db, joined):
    """저장된 담당자의 메일이라 고객사가 저절로 골라졌어도, 고르거나 적은 것이 없으면 다른 탭의 알림에 새 메일을 보인다. 접수 칸이 숨어 있어도 같다."""
    if joined:
        link(db, 2, order=1)
    told.visit("mail/2")
    customer = told.locator("#customer")
    expect(customer.locator("option:checked")).to_have_text("한빛전자")
    expect(customer).to_be_hidden() if joined else expect(customer).to_be_visible()
    # 태그 창과 업무를 찾는 창은 다시 그려도 열려 있고 적던 것이 남는다.
    told.get_by_role("button", name="＋ 태그", exact=True).click()
    told.locator("#tagPanel input[type=search]").fill("발주")
    notify(told, db, "첫 알림")
    expect(items(told).filter(has_text="첫 알림")).to_have_count(1)
    expect(told.locator("#tagPanel input[type=search]")).to_have_value("발주")
    told.keyboard.press("Escape")
    told.get_by_role("button", name="기존 업무 연결").click()
    found = told.locator("#finder")
    found.locator("[value='quote/1']").check()
    found.locator("[name=note]").fill("적던 메모")
    notify(told, db, "둘째 알림")
    expect(items(told).filter(has_text="둘째 알림")).to_have_count(1)
    expect(found.locator("[value='quote/1']")).to_be_checked()
    expect(found.locator("[name=note]")).to_have_value("적던 메모")
    assert told.errors == []


@both
def test_told_while_writing(told, db):
    """고객사나 담당자를 직접 바꿨거나 새 고객사를 적고 있으면 그대로 둔다. 연락처 창에 적던 것은 화면을 다시 그려도 남는다."""
    customer, person = told.locator("#customer"), told.locator(".contactPick select")
    told.visit("mail/2")
    owner(told, ONE).locator("button").click()
    name = panel(told).locator("[name=name]")
    name.fill("적던 이름")
    notify(told, db, "창을 연 동안")
    expect(items(told).filter(has_text="창을 연 동안")).to_have_count(1)
    expect(name).to_have_value("적던 이름")
    expect(name).to_be_focused()
    told.keyboard.press("Escape")
    expect(panel(told)).to_be_hidden()

    told.get_by_role("button", name="＋ 고객사 추가").click()
    fresh = told.locator("#customerDialog input").first
    fresh.fill("적던 고객사")
    notify(told, db, "고객사를 적는 동안")
    expect(fresh).to_be_visible()
    expect(fresh).to_have_value("적던 고객사")
    told.locator("#customerDialog").get_by_role("button", name="취소").click()

    person.select_option(label=f"구매팀 · {MANY}")
    notify(told, db, "담당자를 고른 동안")
    expect(person.locator("option:checked")).to_contain_text("구매팀")
    customer.select_option(label="세림전자")
    notify(told, db, "고객사를 고른 동안")
    expect(customer.locator("option:checked")).to_have_text("세림전자")
    customer.select_option("")
    notify(told, db, "고객사를 비운 동안")
    expect(customer).to_have_value("")
    assert told.errors == []


@both
@pytest.mark.parametrize("mail", [2, 3], ids=["suggested", "unknown"])
def test_choosing_while_told(told, db, mail):
    """알림을 받고 새로 읽는 사이에 고객사를 고르면 고른 것은 남고 목록에 새 메일이 보인다."""
    told.visit(f"mail/{mail}")
    customer = told.locator("#customer")
    expect(customer).to_be_visible()
    hold_reads(told)
    notify(told, db, "읽는 사이")
    reading(told)
    customer.select_option(label="세림전자")
    finish(told)
    expect(items(told).filter(has_text="읽는 사이")).to_have_count(1)
    expect(customer.locator("option:checked")).to_have_text("세림전자")
    assert told.errors == []
