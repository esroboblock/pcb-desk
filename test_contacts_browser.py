"""메일을 올리며 담당자를 저장하고, 같은 주소의 다음 메일에 고객사를 골라 두고, 고객사 상세에서 고치고 지우는 화면."""
import pytest

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import hold, hold_reads, reading, settle, wait_for  # noqa: E402
from test_orders_browser import add_product, desk, line, page, permit, submit  # noqa: E402,F401

pytestmark = pytest.mark.browser
both = pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)


@pytest.fixture
def letters(db, desk):  # noqa: F811
    """메일 4~6은 대소문자만 다른 같은 주소이고, 7은 도메인만 같고, 8은 처음 보는 주소다."""
    for sender, address in (("<b>김</b> 담당", " Kim@Example.test "), ("다른 이름", "kim@example.TEST"), ("김담당", "KIM@example.test"),
                            ("박담당", "park@example.test"), ("최담당", "choi@other.test")):
        db.execute("INSERT INTO mail(sender,sender_address,title,body) VALUES (%s,%s,'문의','보드')", (sender, address))
    return desk


def saved(db):
    return db.execute("SELECT customer_id,name,address FROM customer_contact ORDER BY id").fetchall()


@both
def test_next_mail_is_linked(letters, db):
    """처음 온 주소를 올리면 저장되고, 다음 메일은 까닭과 함께 고객사가 골라져 있다. 바꿀 수 있고, 올리는 것은 사람이 한다."""
    note, save, customer = letters.locator(".contactNote > small"), letters.locator(".contactSave"), letters.locator("#customer")
    letters.visit("mail/4")
    expect(customer).to_have_value("")
    expect(note).to_be_hidden()
    expect(save).to_be_hidden()
    customer.select_option("1")
    expect(save).to_have_text("이 주소(kim@example.test)를 테스트 전자의 담당자로 저장")
    expect(save.get_by_role("checkbox")).to_be_checked()
    letters.locator("#register").click()
    expect(letters.locator('.detail a[href="#quote/2"]')).to_be_visible()
    first = (1, "<b>김</b> 담당", "kim@example.test")
    assert saved(db) == [first]

    letters.visit("mail/5")
    expect(customer).to_have_value("1")
    expect(note).to_have_text("저장된 담당자라 골라 두었습니다: 테스트 전자 · <b>김</b> 담당")
    expect(save).to_be_hidden()
    settle(letters)
    assert db.execute("SELECT (SELECT count(*) FROM quote),(SELECT count(*) FROM sales_order)").fetchone() == (2, 3)
    # 다른 고객사로 바꾸면 저장은 꺼져 있다. 켜고 발주로 가면 고른 대로 이어진다.
    customer.select_option("2")
    expect(note).to_be_hidden()
    expect(save).to_contain_text("테스트 전자의 담당자로 저장된 주소입니다.")
    expect(save.get_by_role("checkbox")).not_to_be_checked()
    save.get_by_role("checkbox").check()
    letters.locator("#receive").click()
    expect(letters.locator("#orderOwner b")).to_have_text("고객사　다른 고객")
    expect(save.get_by_role("checkbox")).to_be_checked()
    add_product(letters, 2)
    line(letters, 0).locator("[name=quantity]").fill("5")
    submit(letters).click()
    expect(letters.locator("h1")).to_have_text("발주 상세")
    assert saved(db) == [first, (2, "다른 이름", "kim@example.test")]

    # 둘 이상에 저장된 주소와 도메인만 같은 주소는 고르지 않고 후보만 알린다.
    names = ", ".join(name for name, in db.execute("SELECT name FROM customer WHERE id IN (1,2) ORDER BY name"))
    for mid, text in ((6, f"여러 고객사의 담당자로 저장된 주소입니다. 고객사를 골라 주세요: {names}"),
                      (7, f"메일 주소의 도메인이 같은 담당자가 있는 고객사입니다. 확인하고 골라 주세요: {names}")):
        letters.visit(f"mail/{mid}")
        expect(note).to_have_text(text)
        expect(customer).to_have_value("")


def test_personal_mail_domain(letters, db):
    """누구나 쓰는 메일은 도메인이 같아도 후보로 알리지 않는다. 주소가 같으면 골라 둔다."""
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,'김담당','example.kim.test@naver.com')")
    for mid, address in ((7, "example.park.test@naver.com"), (8, "Example.Kim.test@naver.com")):
        db.execute("UPDATE mail SET sender_address=%s WHERE id=%s", (address, mid))
    note, customer = letters.locator(".contactNote > small"), letters.locator("#customer")
    letters.visit("mail/8")
    expect(note).to_have_text("저장된 담당자라 골라 두었습니다: 테스트 전자 · 김담당")
    expect(customer).to_have_value("1")
    letters.visit("mail/7")
    expect(letters.locator("article")).to_have_text("보드")
    expect(customer).to_have_value("")
    expect(note).to_be_hidden()


def test_do_not_save(letters, db):
    """저장을 끄고 올리면 저장하지 않는다. 메일에서 끈 것은 발주 화면에서도 꺼져 있다. 주소가 없는 메일에는 묻지 않는다."""
    save = letters.locator(".contactSave")
    letters.visit("mail/8")
    letters.locator("#customer").select_option("1")
    save.get_by_role("checkbox").uncheck()
    letters.locator("#receive").click()
    expect(letters.locator("h1")).to_have_text("발주 모델 추가")
    expect(save.get_by_role("checkbox")).not_to_be_checked()
    add_product(letters, 1)
    line(letters, 0).locator("[name=quantity]").fill("5")
    submit(letters).click()
    expect(letters.locator("h1")).to_have_text("발주 상세")
    letters.visit("mail/7")
    letters.locator("#customer").select_option("1")
    save.get_by_role("checkbox").uncheck()
    letters.locator("#register").click()
    expect(letters.locator('.detail a[href="#quote/2"]')).to_be_visible()
    letters.visit("mail/3")
    letters.locator("#customer").select_option("1")
    expect(save).to_be_hidden()
    assert saved(db) == []


def test_remove_while_editing_another(letters, db):
    """담당자를 고치던 중 다른 담당자를 지우려 하면 먼저 묻는다. 아니라고 하면 지우지 않고 고치던 값이 남는다."""
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,'김담당','kim@example.test'), (1,'이담당','lee@example.test')")
    letters.visit("customers/1")
    first, second = (letters.locator(f'.contacts [data-contact="{cid}"]') for cid in (1, 2))
    first.get_by_role("button", name="고치기").click()
    first.get_by_label("담당자 이름").fill("김 과장")
    letters.agree = False
    second.get_by_role("button", name="삭제").click()
    assert letters.asked == ["고치던 담당자가 있습니다. 저장하지 않고 넘어갈까요?"]
    expect(first.get_by_label("담당자 이름")).to_have_value("김 과장")
    assert len(saved(db)) == 2
    letters.agree = True
    second.get_by_role("button", name="삭제").click()
    expect(second).to_have_count(0)
    assert letters.asked[1] == letters.asked[0] and "‘이담당’" in letters.asked[2] and saved(db) == [(1, "김담당", "kim@example.test")]


@both
def test_contacts_of_a_customer(letters, db, monkeypatch):
    """고객사 상세에서 담당자를 고치고 지운다. 다른 화면에서 먼저 바꿨으면 알리고 적은 값은 남긴다. 권한이 없으면 보기만 한다."""
    for name, address in (("<b>김</b>", "kim@example.test"), ("", "lee@example.test")):
        db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,%s,%s)", (name, address))
    letters.visit("customers/1")
    rows, status = letters.locator(".contacts tbody tr"), letters.locator(".contacts [role=status]")
    first, second = (letters.locator(f'.contacts [data-contact="{cid}"]') for cid in (1, 2))
    expect(rows).to_have_count(2)
    expect(first).to_contain_text("<b>김</b>")
    expect(second).to_contain_text("이름 없음")
    second.get_by_role("button", name="고치기").click()
    name, address = letters.get_by_label("담당자 이름"), letters.get_by_label("메일 주소")
    expect(name).to_be_focused()
    name.fill("이 대리")
    address.fill("kim@example.test")
    letters.get_by_role("button", name="저장", exact=True).click()
    expect(status).to_have_text("이미 이 고객사의 담당자로 저장된 주소입니다.")
    expect(name).to_have_value("이 대리")
    address.fill("Lee.New@example.test")
    # 저장하지 않은 값이 있으면 다른 줄로 넘어가기 전에 묻는다.
    letters.agree = False
    first.get_by_role("button", name="고치기").click()
    assert letters.asked == ["고치던 담당자가 있습니다. 저장하지 않고 넘어갈까요?"]
    letters.agree = True
    name.press("Enter")
    expect(second).to_contain_text("lee.new@example.test")
    assert saved(db)[1] == (1, "이 대리", "lee.new@example.test")

    db.execute("UPDATE customer_contact SET name='먼저 고침',version=version+1 WHERE id=2")
    second.get_by_role("button", name="삭제").click()
    expect(status).to_have_text("다른 화면에서 고치거나 지운 담당자입니다. 새로고침해 확인해 주세요.")
    first.get_by_role("button", name="삭제").click()
    expect(rows).to_contain_text(["먼저 고침"])
    assert letters.asked[1:] == ["‘이 대리’ 담당자를 삭제할까요? 견적이나 발주에 이은 적이 있는 담당자는 삭제할 수 없으니 [사용 안 함]을 눌러 주세요.", "‘<b>김</b>’ 담당자를 삭제할까요? 견적이나 발주에 이은 적이 있는 담당자는 삭제할 수 없으니 [사용 안 함]을 눌러 주세요."]
    assert saved(db) == [(1, "먼저 고침", "lee.new@example.test")]
    permit(monkeypatch, "quotes")
    letters.visit("customers/1")
    for button in ("고치기", "삭제"):
        expect(rows.first.get_by_role("button", name=button)).to_be_disabled()


def test_stop_using_a_contact(letters, db):
    """퇴사한 담당자를 사용하지 않게 하면 고르는 칸과 주소 찾기에서 빠지고, 이미 고른 발주에는 표시와 함께 남는다. 주소를 이어받은 사람은 새 담당자로 저장한다."""
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,'김담당','kim@example.test'), (1,'이담당','lee@example.test')")
    db.execute("UPDATE sales_order SET contact_id=1 WHERE id=1")
    owner, = db.execute("SELECT customer_id FROM sales_order WHERE id=1").fetchone()
    assert owner == 1
    letters.visit("customers/1")
    first, status = letters.locator('.contacts [data-contact="1"]'), letters.locator(".contacts [role=status]")
    first.get_by_role("button", name="삭제").click()
    expect(status).to_have_text("견적이나 발주에 이은 적이 있는 담당자라 삭제할 수 없습니다. 더 쓰지 않으려면 [사용 안 함]을 눌러 주세요.")
    first.get_by_role("button", name="사용 안 함").click()
    expect(first.locator("em")).to_have_text("사용 안 함")
    expect(letters.locator(".contacts tbody tr").last).to_contain_text("김담당")

    letters.visit("orders/1")
    person = letters.locator(".contactPick select")
    expect(person.locator("option")).to_have_text(["담당자 선택 안 함", "이담당 · lee@example.test", "김담당 · kim@example.test (사용 안 함)"])
    expect(person).to_have_value("1")

    letters.visit("mail/4")
    save = letters.locator(".contactSave")
    expect(letters.locator("#customer")).to_have_value("")
    letters.locator("#customer").select_option("1")
    expect(letters.locator(".contactPick option")).to_have_text(["담당자 선택 안 함", "이담당 · lee@example.test"])
    expect(save).to_contain_text("이 고객사에서 사용하지 않는 담당자(김담당)의 주소입니다. 저장하면 새 담당자로 추가합니다.")
    expect(save.get_by_role("checkbox")).to_be_checked()
    letters.locator("#register").click()
    expect(letters.locator('.detail a[href="#quote/2"]')).to_be_visible()
    assert db.execute("SELECT name,active FROM customer_contact WHERE address='kim@example.test' ORDER BY id").fetchall() == [("김담당", False), ("<b>김</b> 담당", True)]
    letters.visit("customers/1")
    first.get_by_role("button", name="다시 사용").click()
    expect(status).to_have_text("같은 메일 주소를 쓰는 담당자가 있어 다시 사용할 수 없습니다: <b>김</b> 담당. 어느 한쪽의 주소를 고친 뒤 다시 눌러 주세요.")


@both
def test_stop_using_a_customer(letters, db):
    """사용하지 않는 고객사는 고르는 칸에서 빠지고 목록에는 표시와 함께 뒤에 남는다. 화면을 연 사이 중지됐으면 까닭을 알리고, 다시 사용하면 돌아온다."""
    letters.visit("mail/4")
    letters.locator("#customer").select_option("1")
    db.execute("UPDATE customer SET active=false,version=version+1 WHERE id=1")
    letters.locator("#register").click()
    expect(letters.locator("#register")).to_be_enabled()
    wait_for(letters, letters.asked)
    assert letters.asked[0].startswith("사용하지 않는 고객사입니다: 테스트 전자.")
    letters.visit("customers")
    last = letters.locator("#list tbody tr").last
    expect(last).to_contain_text("테스트 전자 사용 안 함")
    letters.visit("mail/4")
    expect(letters.locator("#customer option")).to_have_text(["거래 고객사 선택", "다른 고객"])
    letters.visit("orders/new?customer=1")
    expect(letters.locator("#orderOwner")).to_contain_text("사용하지 않는 고객사라 새 발주를 올릴 수 없습니다.")
    letters.visit("customers/1")
    expect(letters.locator(".detail h2 em")).to_have_text("사용 안 함")
    expect(letters.locator(".newProduct")).to_be_disabled()
    letters.locator("#customerState").click()
    expect(letters.locator(".detail h2 em")).to_have_count(0)
    expect(letters.locator(".newProduct")).to_be_enabled()
    letters.locator("#customerState").click()
    assert "‘테스트 전자’ 고객사를 더 사용하지 않을까요?" in letters.asked[-1]
    expect(letters.locator(".detail h2 em")).to_have_text("사용 안 함")
    assert db.execute("SELECT active,version FROM customer WHERE id=1").fetchone() == (False, 4)


def test_new_products_of_a_stopped_customer(letters, db):
    """사용하지 않는 고객사라도 진행 중인 견적요청과 발주에서는 신규 제품을 등록하고 분석을 마친다. 제품 목록과 고객사 화면에서는 등록하지 못한다."""
    db.execute("UPDATE customer SET active=false,version=version+1 WHERE id=1")
    mid, = db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','진행 중') RETURNING id").fetchone()
    qid, = db.execute("INSERT INTO quote(mid,customer_id) VALUES (%s,1) RETURNING id", (mid,)).fetchone()
    count = lambda name: db.execute("SELECT count(*) FROM product WHERE customer_id=1 AND name=%s", (name,)).fetchone()[0]  # noqa: E731
    box = letters.locator("#productDialog")

    letters.visit(f"quote/{qid}")
    letters.locator("#products .newProduct").click()
    box.locator("[name=name]").fill("요청 신규")
    box.locator("[type=submit]").click()
    expect(box.locator("[role=status]")).to_have_text("등록되었습니다.")
    assert count("요청 신규") == 1

    letters.visit("orders/1")
    letters.locator("#orderForm .newProduct").click()
    box.locator("[name=name]").fill("발주 신규")
    box.locator("[type=submit]").click()
    letters.locator('#orderForm tr:has-text("발주 신규") [name=quantity]').fill("5")
    submit(letters).click()
    expect(letters.locator('#orderForm tr:has-text("발주 신규")')).to_contain_text("분석")
    letters.visit("quotes/o1")
    letters.locator("[data-finish]").click()
    expect(letters.locator("[data-finish]")).to_have_count(0)
    assert count("발주 신규") == 1

    letters.visit("customers/1")
    expect(letters.locator("#app .newProduct")).to_be_disabled()
    letters.visit("products")
    letters.locator("#app .newProduct").click()
    expect(box.locator("[name=customer_id] option")).to_have_text(["고객사 선택", "다른 고객"])
    # 업무의 번호를 함께 보내도 제품 목록의 등록은 업무로 보지 않는다.
    for work in ({}, {"quote": qid}, {"order": 1}, {"quote": 1}):
        assert letters.evaluate("work=>fetch('./products',{method:'POST',body:JSON.stringify({name:'목록 신규',customer_id:1,...work})}).then(r=>r.status)", work) == 409
    assert count("목록 신규") == 0


@both
def test_wait_for_a_late_answer(letters, db):
    """고객사 화면은 저장의 답을 받고 다시 그릴 때까지 잠겨, 그사이 적은 담당자의 값이 사라지는 일이 없다. 저장하지 못하면 풀고 까닭을 알린다."""
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,'김담당','kim@example.test')")
    letters.visit("customers/1")
    row, state, badge = letters.locator('.contacts [data-contact="1"]'), letters.locator("#customerState"), letters.locator(".detail h2 em")
    edit = row.get_by_role("button", name="고치기", include_hidden=True)

    def locked():
        # 잠긴 자리는 눌러도 닿지 않는다.
        for button in (edit, state, letters.locator("#renameCustomer"), letters.locator("#newContact")):
            assert button.evaluate("""el=>{
              const {x,y,width,height}=el.getBoundingClientRect()
              const hit=document.elementFromPoint(x+width/2,y+height/2)
              el.focus()
              return !!el.closest('[inert]')&&!el.contains(hit)&&document.activeElement!==el
            }""")

    # 사용 안 함과 다시 사용은 위쪽 단추, 셋째는 담당자 표의 단추다.
    for press, url in ((state, "**/customer-states"), (state, "**/customer-states"), (row.get_by_role("button", name="사용 안 함"), "**/customer-contacts")):
        stopped = badge.count()
        held = hold(letters, url)
        press.click()
        wait_for(letters, held)
        locked()
        hold_reads(letters)
        held[0].continue_()
        reading(letters)
        locked()
        letters.evaluate("()=>{const go=window.reads;window.reads=null;go.forEach(done=>done())}")
        expect(letters.locator("[inert]")).to_have_count(0)
        expect(badge).to_have_count(stopped if press is not state else 1 - stopped)
        letters.unroute(url)
        letters.visit("customers/1")

    # 이름을 고치는 창을 답이 오기 전에 닫아도 뒤의 화면은 잠겨 있다.
    held = hold(letters, "**/customer-names")
    letters.locator("#renameCustomer").click()
    letters.locator("#customerDialog").get_by_label("고객사명").fill("새 이름")
    letters.locator("#customerDialog").get_by_role("button", name="저장").click()
    wait_for(letters, held)
    letters.locator("#customerDialog").get_by_role("button", name="취소").click()
    locked()
    held[0].continue_()
    expect(letters.locator(".detail h2")).to_have_text("새 이름")

    db.execute("UPDATE customer SET version=version+1 WHERE id=1")
    state.click()
    expect(letters.locator(".detail [role=status]")).to_have_text("다른 화면에서 고치거나 삭제한 고객사입니다. 새로고침해 확인해 주세요.")
    edit.click()
    expect(letters.get_by_label("담당자 이름")).to_be_focused()
