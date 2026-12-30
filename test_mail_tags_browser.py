"""메일의 태그 화면. 상세에서 붙이고 떼기, 태그 관리, 저장하지 못했을 때, 권한, 분류 프로그램과 함께 쓰기, 넓은 화면의 배치."""
import pytest

from backend.mail.tags import add_tag, change_mail_tag, change_tag
from mail_tags import change_tags, mail_tags
from test_permissions import snapshot

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import hold, settle  # noqa: E402
from test_mail_browser import both, desk, new_tab, permit, virtual  # noqa: E402,F401
from test_product_dialog import page  # noqa: E402,F401
from test_virtual_mail import enabled  # noqa: E402,F401

pytestmark = pytest.mark.browser
LONG = "가나다라마바사아자차" * 3


@pytest.fixture
def tagged(desk, db):  # noqa: F811
    """이름순으로 납기문의 3, 발주요청 1, 옛 분류 2(사용 안 함). 메일 1에는 셋이 다 붙어 있고 메일 2에는 없다."""
    for name, description in (("발주요청", "제작을 맡긴 메일"), ("옛 분류", ""), ("납기문의", "출고일을 물은 메일")):
        tag = add_tag(db, {"name": name, "description": description})
        change_mail_tag(db, {"action": "add", "mail": 1, "tag": tag})
    change_tag(db, {"action": "deactivate", "tag": 2, "version": 1})
    return desk


def shown(page):  # noqa: F811
    return page.locator(".mailTags .tag")


def attached(db, mail):
    return [tag for tag, in db.execute("SELECT tag_id FROM mail_tag WHERE mail_id=%s ORDER BY 1", (mail,))]


def picker(page):  # noqa: F811
    return page.locator("#tagPanel")


def box(page, name):  # noqa: F811
    return picker(page).get_by_role("checkbox", name=name)


def pick(page, words):  # noqa: F811
    """열린 창에서 찾아 첫 태그를 키보드로 체크한다."""
    picker(page).locator("[type=search]").fill(words)
    expect(picker(page).locator(".choices label:visible")).to_have_count(1)
    page.keyboard.press("Tab")
    if page.evaluate("document.activeElement.className") == "choices":
        page.keyboard.press("Tab")
    page.keyboard.press("Space")


@both
def test_attach_and_detach(tagged, db):
    """키보드로 여러 태그를 이어 붙이고 하나만 뗀다. 그동안 고른 고객사와 읽던 자리가 남는다. 사용하지 않는 태그는 붙은 메일에만 보인다."""
    db.execute("UPDATE mail SET body=repeat(E'긴 본문\n',200) WHERE id=2")
    tagged.visit("mail/2")
    detail, search = tagged.locator(".detail"), picker(tagged).locator("[type=search]")
    expect(detail.locator(".detailTop .mailTags")).to_have_count(1)
    expect(shown(tagged)).to_have_count(0)
    tagged.locator("#customer").select_option("2")
    # 태그 단추가 보이는 자리다. 더 내려가 있으면 초점을 받은 단추를 브라우저가 보이게 올린다.
    detail.evaluate("el => {el.scrollTop = 20}")
    tagged.locator(".addTag").focus()
    tagged.keyboard.press("Enter")
    expect(search).to_be_focused()
    expect(picker(tagged).locator(".choices b")).to_have_text(["#납기문의", "#발주요청"])
    pick(tagged, "맡긴")
    expect(shown(tagged)).to_have_text(["#발주요청×"])
    expect(box(tagged, "발주요청")).to_be_focused()
    pick(tagged, "납기")
    expect(shown(tagged)).to_have_text(["#납기문의×", "#발주요청×"])
    expect(box(tagged, "납기문의")).to_be_focused()
    search.fill("없는 말")
    expect(picker(tagged).locator(".noTag")).to_have_text("'없는 말'이 든 태그가 없습니다.")
    search.fill("")
    box(tagged, "납기문의").focus()
    tagged.keyboard.press("Escape")
    expect(picker(tagged)).to_be_hidden()
    expect(tagged.locator(".addTag")).to_be_focused()
    tagged.keyboard.press("Shift+Tab")
    expect(tagged.get_by_role("button", name="발주요청 태그 떼기")).to_be_focused()
    tagged.keyboard.press("Enter")
    expect(shown(tagged)).to_have_text(["#납기문의×"])
    expect(tagged.locator(".addTag")).to_be_focused()
    settle(tagged)
    assert attached(db, 2) == [3]
    assert (tagged.locator("#customer").input_value(), detail.evaluate("el => el.scrollTop")) == ("2", 20)
    tagged.locator("#customer").select_option("")
    tagged.reload()
    expect(shown(tagged)).to_have_text(["#납기문의×"])
    tagged.visit("mail/1")
    expect(shown(tagged)).to_have_text(["#납기문의×", "#발주요청×", "#옛 분류 · 사용 안 함×"])
    assert tagged.asked == []


@both
def test_list(virtual, tagged, db):  # noqa: F811
    """받은 메일과 보낸 메일 목록에도 태그가 보인다. 붙이고 떼면 그 줄만 바뀌고 찾는 말, 거르기, 스크롤, 초점과 다른 탭에서 적던 글이 남는다."""
    db.execute("INSERT INTO mail(sender,title) SELECT '담당자','문의 '||n FROM generate_series(1,30) n")
    db.execute("UPDATE mailbox_entry SET sent=true WHERE mid=3 AND mailbox='staff'")
    writer = new_tab(tagged)
    writer.goto(f"{tagged.base}/#write")
    writer.locator(".draft textarea").fill("적던 글")
    tagged.visit("mail")
    expect(tagged.locator('.item[href="#mail/1"] .tag')).to_have_text(["#납기문의", "#발주요청", "#옛 분류 · 사용 안 함"])
    expect(tagged.locator(".itemTags")).to_have_count(1)
    tagged.visit("mail/2?q=문의&state=미등록")
    listed, rows = tagged.locator(".mailbox > section").first, tagged.locator(".results .item")
    expect(tagged.locator("article")).to_have_text("센서 5개")
    expect(tagged.locator(".results")).not_to_have_attribute("aria-busy", "true")
    before = rows.evaluate_all("rows => rows.map(row => row.outerHTML)")
    listed.evaluate("el => {el.scrollTop = 400}")
    tagged.locator(".tagOn", has_text="발주요청").click()
    expect(tagged.locator(".active .tag")).to_have_text(["#발주요청"])
    expect(writer.locator('.item[href="#mail/2"] .tag')).to_have_text(["#발주요청"])
    expect(writer.locator(".draft textarea")).to_have_value("적던 글")
    settle(tagged)
    after = rows.evaluate_all("rows => rows.map(row => row.outerHTML)")
    assert [i for i, (old, new) in enumerate(zip(before, after, strict=True)) if old != new] == [30]
    rows.nth(29).evaluate("el => el.focus({preventScroll: true})")
    # 적던 글을 두고 옮기므로 먼저 묻는다.
    writer.once("dialog", lambda dialog: dialog.accept())
    writer.goto(f"{tagged.base}/#mail/2")
    writer.reload()
    writer.get_by_role("button", name="발주요청 태그 떼기").click()
    expect(tagged.locator(".tag")).to_have_count(0)
    expect(rows.nth(29)).to_be_focused()
    assert rows.evaluate_all("rows => rows.map(row => row.outerHTML)") == before
    assert listed.evaluate("el => el.scrollTop") == 400 and tagged.locator(".search input").input_value() == "문의"
    expect(tagged.locator('.filter[value="미등록"]')).to_have_attribute("aria-pressed", "true")

    tagged.visit("sent/3")
    tagged.locator(".addTag").click()
    box(tagged, "납기문의").check()
    expect(tagged.locator('.active[href="#sent/3"] .tag')).to_have_text(["#납기문의"])
    assert attached(db, 3) == [3] and writer.errors == []


@both
def test_manage(tagged, db):
    """추가하고 고치고 사용을 멈춘다. 이름을 바꾸면 붙은 메일에 새 이름이 보이고, 다시 사용해도 뗀 태그는 돌아오지 않는다."""
    tagged.visit("mail")
    tagged.get_by_role("link", name="태그 관리").click()
    expect(tagged.locator("#mail")).to_have_class("on")
    rows, dialog = tagged.locator(".tagTable tbody tr"), tagged.locator("#tagDialog")
    expect(rows).to_have_count(3)
    expect(rows.nth(2).locator("td")).to_contain_text(["#옛 분류", "", "1통", "사용 안 함", "다시 사용"])
    tagged.locator("#newTag").click()
    tagged.keyboard.type("# 발주요청")
    tagged.keyboard.press("Tab")
    tagged.keyboard.type("<b>적던</b> 설명")
    dialog.locator("[type=submit]").click()
    expect(dialog.locator("[role=alert]")).to_have_text("이미 있는 태그입니다: 발주요청")
    expect(dialog.locator("textarea")).to_have_value("<b>적던</b> 설명")
    dialog.locator("[name=name]").fill("# 긴급")
    tagged.keyboard.press("Enter")
    expect(dialog).to_be_hidden()
    expect(rows).to_have_count(4)
    expect(rows.first).to_contain_text("#긴급<b>적던</b> 설명0통사용 중")

    tagged.get_by_role("button", name="발주요청 고치기").click()
    expect(dialog.locator(".note")).to_be_hidden()
    dialog.locator("[name=name]").fill("발주")
    expect(dialog.locator(".note")).to_have_text("이 태그가 붙은 메일 1통에 새 이름이 보입니다.")
    dialog.locator("[type=submit]").click()
    expect(tagged.get_by_role("button", name="발주 고치기")).to_be_focused()
    tagged.agree = False
    stop = tagged.get_by_role("button", name="발주 사용 안 함")
    stop.click()
    assert db.execute("SELECT active FROM tag WHERE id=1").fetchone() == (True,)
    tagged.agree = True
    stop.click()
    again = tagged.get_by_role("button", name="발주 다시 사용")
    expect(again).to_be_focused()
    assert tagged.asked == ["‘발주’ 태그를 사용하지 않을까요? 새로 붙일 수 없게 되고, 이미 붙은 메일 1통에는 남습니다."] * 2

    tagged.visit("mail/1")
    tagged.get_by_role("button", name="발주 태그 떼기").click()
    expect(shown(tagged)).to_have_text(["#납기문의×", "#옛 분류 · 사용 안 함×"])
    tagged.visit("tags")
    again.click()
    expect(stop).to_be_enabled()
    tagged.visit("mail/1")
    expect(shown(tagged)).to_have_text(["#납기문의×", "#옛 분류 · 사용 안 함×"])
    assert len(tagged.asked) == 2


def test_not_saved(tagged, db):
    """다른 탭에서 바꾼 태그는 바로 보인다. 저장하지 못하면 까닭을 알리고 저장된 상태로 되돌리며, 고치던 값은 둔다."""
    tagged.visit("mail/2")
    tagged.locator("#customer").select_option("2")
    other = new_tab(tagged)
    other.goto(f"{tagged.base}/#mail/2")
    other.locator(".addTag").click()
    box(other, "발주요청").check()
    expect(shown(tagged)).to_have_text(["#발주요청×"])
    expect(tagged.locator("#customer")).to_have_value("2")

    problem = tagged.locator(".mailTags [role=alert]")
    tagged.route("**/mail-tags", lambda route: route.abort(), times=1)
    shown(tagged).locator("button").click()
    expect(problem).to_have_text("저장 결과를 확인하지 못했습니다. 새로고침해 확인해 주세요.")
    expect(shown(tagged).locator("button")).to_be_focused()
    # 창을 연 뒤 다른 곳에서 사용하지 않게 바꾼 태그
    tagged.locator(".addTag").click()
    expect(problem).to_be_hidden()
    change_tag(db, {"action": "deactivate", "tag": 3, "version": 1})
    box(tagged, "납기문의").click()
    expect(picker(tagged).locator("[role=alert]")).to_have_text("사용하지 않는 태그라 붙일 수 없습니다: 납기문의")
    expect(picker(tagged).locator(".choices b")).to_have_text(["#발주요청"])
    assert attached(db, 2) == [1]

    tagged.visit("tags")
    tagged.get_by_role("button", name="납기문의 고치기").click()
    dialog = tagged.locator("#tagDialog")
    dialog.locator("textarea").fill("적던 설명")
    change_tag(db, {"action": "activate", "tag": 3, "version": 2})
    dialog.locator("[type=submit]").click()
    expect(dialog.locator("[role=alert]")).to_have_text("다른 화면에서 먼저 바꾼 태그입니다. 새로고침해 확인해 주세요.")
    expect(dialog.locator("textarea")).to_have_value("적던 설명")
    assert db.execute("SELECT description FROM tag WHERE id=3").fetchone() == ("출고일을 물은 메일",)
    assert other.errors == []


@both
def test_count_while_editing(tagged, db):
    """이름을 고치는 사이 다른 탭에서 붙이거나 떼면 안내의 메일 수가 바뀐다. 적던 값과 커서는 남고, 같은 안내는 다시 쓰지 않는다."""
    change_mail_tag(db, {"action": "remove", "mail": 1, "tag": 1})
    tagged.visit("tags")
    row, dialog = tagged.locator('.tagTable [data-tag="1"]'), tagged.locator("#tagDialog")
    name, note = dialog.locator("[name=name]"), dialog.locator(".note")
    other = new_tab(tagged)

    def turn(mail, tag="발주요청"):
        """다른 탭에서 그 메일의 태그를 붙이거나 뗀다."""
        other.goto("about:blank")
        other.goto(f"{tagged.base}/#mail/{mail}")
        other.locator(".addTag").click()
        box(other, tag).click()

    tagged.get_by_role("button", name="발주요청 고치기").click()
    turn(1)
    expect(row).to_contain_text("1통")
    expect(note).to_be_hidden()  # 이름을 고치지 않았다.
    turn(1)
    expect(row).to_contain_text("0통")
    name.fill("발주 문의")
    expect(note).to_be_hidden()
    dialog.locator("textarea").fill("적던 설명")
    name.evaluate("el => {el.focus(); el.setSelectionRange(1, 3)}")
    note.evaluate("el => {window.said = 0; new MutationObserver(() => {said += 1}).observe(el, {childList: true, characterData: true, subtree: true})}")
    turn(1)
    expect(note).to_have_text("이 태그가 붙은 메일 1통에 새 이름이 보입니다.")
    turn(2)
    expect(note).to_have_text("이 태그가 붙은 메일 2통에 새 이름이 보입니다.")
    # 다른 태그만 바뀌었거나 이름을 더 적어 안내가 같으면 다시 쓰지 않는다.
    turn(2, "납기문의")
    expect(tagged.locator('.tagTable [data-tag="3"]')).to_contain_text("2통")
    settle(tagged)
    assert tagged.evaluate("said") == 2
    expect(name).to_be_focused()
    assert name.evaluate("el => [el.value, el.selectionStart, el.selectionEnd]") == ["발주 문의", 1, 3]
    tagged.keyboard.type("!")
    expect(name).to_have_value("발!문의")
    settle(tagged)
    assert tagged.evaluate("said") == 2
    turn(1)
    expect(note).to_have_text("이 태그가 붙은 메일 1통에 새 이름이 보입니다.")
    turn(2)
    expect(row).to_contain_text("0통")
    expect(note).to_be_hidden()
    expect(dialog.locator("textarea")).to_have_value("적던 설명")

    # 다른 탭에서 이름이 바뀌어도 처음 이름과 견주고, 저장은 지금처럼 거절된다.
    turn(1)
    expect(note).to_be_visible()
    other.goto(f"{tagged.base}/#tags")
    other.get_by_role("button", name="발주요청 고치기").click()
    other.locator("#tagDialog [name=name]").fill("먼저 바꾼 이름")
    other.locator("#tagDialog [type=submit]").click()
    expect(row).to_contain_text("먼저 바꾼 이름")
    expect(note).to_have_text("이 태그가 붙은 메일 1통에 새 이름이 보입니다.")
    name.fill("발주요청")
    expect(note).to_be_hidden()
    name.fill("나중 이름")
    dialog.locator("[type=submit]").click()
    expect(dialog.locator("[role=alert]")).to_have_text("다른 화면에서 먼저 바꾼 태그입니다. 새로고침해 확인해 주세요.")
    expect(name).to_have_value("나중 이름")
    assert db.execute("SELECT name FROM tag WHERE id=1").fetchone() == ("먼저 바꾼 이름",)

    # 추가하는 창에는 안내가 없고, 닫은 뒤에 새로 읽어도 탈이 없다.
    dialog.get_by_role("button", name="취소").click()
    turn(1, "먼저 바꾼 이름")
    expect(row).to_contain_text("0통")
    tagged.locator("#newTag").click()
    name.fill("새 태그")
    turn(1, "먼저 바꾼 이름")
    expect(row).to_contain_text("1통")
    expect(note).to_be_hidden()
    assert other.errors == []


def test_late_answer(tagged, db):
    """답을 기다리는 동안 그 단추를 막는다. 그사이 다른 메일로 옮기면 그 메일의 태그와 화면은 그대로다."""
    tagged.visit("mail/1")
    held = hold(tagged, "**/mail-tags")
    tagged.get_by_role("button", name="납기문의 태그 떼기").click()
    expect(tagged.get_by_role("button", name="납기문의 태그 떼기")).to_be_disabled()
    expect(tagged.get_by_role("button", name="발주요청 태그 떼기")).to_be_enabled()
    tagged.evaluate("location.hash='mail/2'")
    expect(tagged.locator("article")).to_have_text("센서 5개")
    with tagged.expect_response("**/messages/staff/overview"):
        held[0].continue_()
    settle(tagged)
    expect(shown(tagged)).to_have_count(0)
    expect(tagged.locator(".mailTags [role=alert]")).to_be_hidden()
    tagged.go_back()
    expect(shown(tagged)).to_have_count(2)
    assert attached(db, 1) == [1, 2]


def test_who_can_tag(virtual, tagged, monkeypatch, db):  # noqa: F811
    """메일 권한이 없으면 태그만 보인다. 가상 고객 화면에는 태그도 태그 관리도 없다."""
    guest = new_tab(tagged)
    guest.goto(f"{tagged.base}/guest?box=a@example.test#write")
    guest.locator(".draft [name=title]").fill("가상 문의")
    guest.locator(".draft button").click()
    expect(guest.locator(".detail h2")).to_have_text("가상 문의")
    mid, = db.execute("SELECT mid FROM mailbox_entry JOIN mail ON id=mid WHERE mailbox='staff' AND title='가상 문의'").fetchone()
    change_mail_tag(db, {"action": "add", "mail": mid, "tag": 1})
    guest.reload()
    expect(guest.locator(".detail h2")).to_have_text("가상 문의")
    settle(guest)
    expect(guest.locator(".mailTags, .itemTags, a[href='#tags']")).to_have_count(0)
    assert "발주요청" not in guest.locator("body").inner_text() and guest.errors == []

    permit(monkeypatch, "quotes")
    tagged.visit("mail/1")
    expect(shown(tagged)).to_have_text(["#납기문의", "#발주요청", "#옛 분류 · 사용 안 함"])
    expect(tagged.locator(".mailTags button")).to_have_count(0)
    tagged.visit("mail/2")
    expect(tagged.locator(".mailTags")).to_be_hidden()
    tagged.visit("tags")
    buttons = tagged.locator("#newTag, .tagTable button")
    expect(buttons).to_have_count(7)
    assert all(button.is_disabled() for button in buttons.all())


def test_with_classifier(desk, db):  # noqa: F811
    """분류 프로그램이 붙인 태그를 직원이 고치고 프로그램이 다시 분류한다. 연결은 2건, 이력은 4건이고 업무는 그대로다."""
    for name in ("발주요청", "긴급", "납기문의"):
        add_tag(db, {"name": name, "description": ""})
    work = lambda: {name: rows for name, rows in snapshot(db).items() if name.startswith(("quote", "estimate", "order", "sales_order", "spec"))}  # noqa: E731
    before = work()
    with db.transaction():
        change_tags(db, 1, add=[1, 2])
    desk.visit("mail/1")
    expect(shown(desk)).to_have_text(["#긴급×", "#발주요청×"])
    desk.get_by_role("button", name="긴급 태그 떼기").click()
    expect(shown(desk)).to_have_text(["#발주요청×"])
    desk.locator(".addTag").click()
    box(desk, "납기문의").check()
    expect(shown(desk)).to_have_text(["#납기문의×", "#발주요청×"])
    assert mail_tags(db, 1) == {"attached": [1, 3], "removed": [2]}
    with db.transaction():
        change_tags(db, 1, add=[1])
    desk.reload()
    expect(shown(desk)).to_have_text(["#납기문의×", "#발주요청×"])
    program, staff = ("system", "system:mail-classifier"), ("user", "standalone")
    assert db.execute("SELECT action,related_id,actor_kind,actor_id FROM business_history WHERE target_kind='mail' AND target_id='1' AND action LIKE 'tag%' ORDER BY id").fetchall() == [
        ("tag_add", 1, *program), ("tag_add", 2, *program), ("tag_remove", 2, *staff), ("tag_add", 3, *staff)]
    assert attached(db, 1) == [1, 3] and work() == before


def test_many_long_tags(tagged, db):
    """이름이 30자인 태그가 열 개 붙어도 페이지와 목록, 상세가 옆으로 밀리지 않고, 떼는 단추가 다 보인다."""
    for n in range(10):
        change_mail_tag(db, {"action": "add", "mail": 2, "tag": add_tag(db, {"name": f"{LONG[:-1]}{n}", "description": "긴 설명 " * 40})})
    for width in (1024, 1366, 1920):
        tagged.set_viewport_size({"width": width, "height": 900})
        for route, count in (("mail/2", 10), ("tags", 13)):
            tagged.visit(route)
            expect(tagged.locator(".mailTags .tag, .tagTable tbody tr")).to_have_count(count)
            expect(tagged.locator(".active .tag")).to_have_count(10 if route == "mail/2" else 0)
            over = tagged.evaluate("""() => [document.documentElement, ...document.querySelectorAll('#app section, .item, .itemTags, .mailTags, .tag')]
                .filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.className || el.tagName)""")
            assert over == [], (width, route)
        tagged.visit("mail/2")
        for button in shown(tagged).locator("button").all():
            box = button.bounding_box()
            assert box["width"] >= 32 and box["height"] >= 30


@both
def test_suggested(tagged, db):
    """많이 쓴 태그 다섯을 후보로 보인다. 붙은 것은 빼고 채우지 않으며, 그 메일을 보는 동안 자리가 바뀌지 않는다. 이름을 누르면 그 태그만 찾는다."""
    db.execute("DELETE FROM mail_tag")
    db.execute("INSERT INTO mail(sender,title) SELECT '담당자','문의 '||n FROM generate_series(1,9) n")
    # 하나는 4통, 나 가 다는 3통(이름순), 라는 2통, 마는 1통, 바는 붙은 적이 없다.
    for name, count in (("하나", 4), ("나", 3), ("다", 3), ("가", 3), ("라", 2), ("마", 1), ("바", 0)):
        tag = add_tag(db, {"name": name, "description": ""})
        for mail in range(4, 4 + count) if name != "마" else [12]:
            change_mail_tag(db, {"action": "add", "mail": mail, "tag": tag})
    names = lambda: tagged.locator(".tagOn").all_inner_texts()  # noqa: E731
    tagged.visit("mail/4")
    expect(tagged.locator(".tagName")).to_have_text(["#가", "#나", "#다", "#라", "#하나"])
    assert names() == [] and tagged.locator(".tagBar").count() == 0
    tagged.visit("mail/7")
    expect(tagged.locator(".tagName")).to_have_text(["#하나"])
    assert names() == ["＋ 가", "＋ 나", "＋ 다", "＋ 라"]
    # 붙이면 그 자리의 다음 후보로 초점이 가고, 떼면 제자리에 다시 나온다.
    tagged.locator(".tagOn", has_text="나").focus()
    tagged.keyboard.press("Enter")
    expect(tagged.locator(".tagName")).to_have_text(["#나", "#하나"])
    expect(tagged.locator(".tagOn", has_text="다")).to_be_focused()
    for mail in (8, 9, 10, 11):
        change_mail_tag(db, {"action": "add", "mail": mail, "tag": 8})
    tagged.get_by_role("button", name="나 태그 떼기", exact=True).click()
    expect(tagged.locator(".tagOn")).to_have_text(["＋ 가", "＋ 나", "＋ 다", "＋ 라"])
    change_tag(db, {"action": "deactivate", "tag": 6, "version": 1})
    tagged.locator(".tagOn", has_text="가").click()
    expect(tagged.locator(".tagOn")).to_have_text(["＋ 나", "＋ 라"])
    settle(tagged)
    tagged.visit("mail/8")
    expect(tagged.locator(".tagName")).to_have_text(["#라"])
    expect(tagged.locator(".tagOn")).to_have_text(["＋ 가", "＋ 하나", "＋ 나", "＋ 마"])

    # 태그 이름은 다른 조건을 비우고 그 태그만 찾는다. 뒤로 가면 앞의 조건이다.
    tagged.visit("mail/7?q=문의&state=미등록")
    tagged.locator(".tagName", has_text="하나").click()
    expect(tagged.locator(".results .item")).to_have_count(4)
    assert tagged.evaluate("decodeURIComponent(location.hash)") == "#mail?tags=4"
    tagged.go_back()
    expect(tagged.locator(".tagName", has_text="하나")).to_be_visible()
    assert tagged.evaluate("decodeURIComponent(location.hash)") == "#mail/7?q=문의&state=미등록"


def test_quick_changes(tagged, db):
    """저장하는 동안 다시 바꾸면 마지막에 고른 상태로 저장한다. 실패하면 저장된 상태로 되돌린다."""
    tagged.visit("mail/2")
    tagged.locator(".addTag").click()
    sent = []
    tagged.on("request", lambda request: sent.append(request.post_data_json["action"]) if request.url.endswith("/mail-tags") else None)
    held = hold(tagged, "**/mail-tags")
    box(tagged, "발주요청").check()
    tagged.wait_for_timeout(100)
    # 답을 기다리는 동안에도 체크 칸은 막히지 않고, 그사이 읽은 자료가 고른 상태를 덮지 않는다.
    change_mail_tag(db, {"action": "add", "mail": 2, "tag": 3})
    other = new_tab(tagged)
    other.goto(f"{tagged.base}/#tags")
    other.evaluate("new BroadcastChannel('mail:'+new URL('./',location.href).pathname).postMessage('tags')")
    expect(box(tagged, "납기문의")).to_be_checked()
    expect(box(tagged, "발주요청")).to_be_checked()
    box(tagged, "발주요청").uncheck()
    expect(box(tagged, "발주요청")).to_be_focused()
    held[0].continue_()
    expect(tagged.locator('.tagOn[data-tag="1"]')).to_be_enabled()
    settle(tagged)
    assert sent == ["add", "remove"] and attached(db, 2) == [3]
    expect(box(tagged, "발주요청")).not_to_be_checked()
    expect(box(tagged, "납기문의")).to_be_checked()
    tagged.unroute_all()
    # 세 번 바꿔 처음에 보낸 것과 같아지면 더 보내지 않는다.
    held = hold(tagged, "**/mail-tags")
    for _ in range(3):
        box(tagged, "발주요청").click()
    tagged.wait_for_timeout(100)
    held[0].continue_()
    expect(tagged.locator('.tagOff[data-tag="1"]')).to_be_enabled()
    settle(tagged)
    assert sent == ["add", "remove", "add"] and attached(db, 2) == [1, 3]
    tagged.unroute_all()

    tagged.route("**/mail-tags", lambda route: route.fulfill(status=400, content_type="text/plain", body="저장하지 못했습니다."))
    box(tagged, "발주요청").click()
    expect(picker(tagged).locator("[role=alert]")).not_to_be_empty()
    expect(box(tagged, "발주요청")).to_be_checked()
    # 창을 닫은 뒤에 실패하면 태그 줄에 알리고, 다른 메일로 옮긴 뒤면 알림창으로 알린다.
    tagged.unroute_all()
    held = hold(tagged, "**/mail-tags")
    box(tagged, "발주요청").click()
    picker(tagged).get_by_role("button", name="닫기").click()
    expect(tagged.locator(".addTag")).to_be_focused()
    tagged.wait_for_timeout(100)
    held.pop().abort()
    expect(tagged.locator(".mailTags [role=alert]")).to_have_text("저장 결과를 확인하지 못했습니다. 새로고침해 확인해 주세요.")
    tagged.locator('.tagOff[data-tag="1"]').click()
    tagged.wait_for_timeout(100)
    tagged.evaluate("location.hash='mail/1'")
    expect(shown(tagged)).to_have_count(3)
    held.pop().abort()
    settle(tagged)
    assert tagged.asked[-1] == "저장 결과를 확인하지 못했습니다. 새로고침해 확인해 주세요." and attached(db, 2) == [1, 3]


@both
def test_picker_stays(tagged, db):
    """다른 탭의 알림으로 다시 그려도 창과 찾던 말, 초점이 남는다. 바깥을 누르거나 다른 메일로 옮기면 닫힌다."""
    tagged.visit("mail/2")
    adding, panel = tagged.locator(".addTag"), picker(tagged)
    adding.click()
    expect(adding).to_have_attribute("aria-expanded", "true")
    panel.locator("[type=search]").fill("납기")
    tagged.evaluate("window.onhashchange()")
    settle(tagged)
    expect(panel).to_be_visible()
    expect(panel.locator("[type=search]")).to_be_focused()
    expect(panel.locator(".choices label:visible")).to_have_count(1)
    expect(adding).to_have_attribute("aria-expanded", "true")
    button, place = adding.bounding_box(), panel.bounding_box()
    assert place["y"] >= button["y"] + button["height"] and place["x"] >= 0 and place["x"] + place["width"] <= tagged.viewport_size["width"]
    adding.click()
    expect(panel).to_be_hidden()
    adding.click()
    tagged.locator(".detail article").click()
    expect(panel).to_be_hidden()
    expect(adding).to_be_focused()
    expect(adding).to_have_attribute("aria-expanded", "false")
    # 연 뒤에 상세를 다시 그려도 Esc나 [×]로 닫으면 지금의 단추로 돌아온다. 다른 칸을 눌러 닫으면 그 칸에 둔다.
    words = tagged.get_by_role("searchbox", name="메일 찾기", exact=True)
    for close in ("Escape", "×", "다른 칸"):
        adding.focus()
        tagged.keyboard.press("Enter")
        expect(panel.locator("[type=search]")).to_be_focused()
        tagged.evaluate("window.onhashchange()")
        settle(tagged)
        if close == "Escape":
            tagged.keyboard.press("Escape")
        elif close == "×":
            panel.get_by_role("button", name="닫기").click()
        else:
            words.click()
        expect(panel).to_be_hidden()
        expect(words if close == "다른 칸" else adding).to_be_focused()
        if close == "Escape":
            tagged.keyboard.press("Tab")
            expect(tagged.get_by_role("button", name="메일 삭제")).to_be_focused()
    adding.click()
    tagged.evaluate("location.hash='mail/1'")
    expect(shown(tagged)).to_have_count(3)
    expect(panel).to_be_hidden()
    tagged.locator(".addTag").click()
    panel.get_by_role("link", name="태그 관리").click()
    expect(tagged.locator(".tagTable")).to_be_visible()
    expect(panel).to_be_hidden()
    db.execute("UPDATE tag SET active=false")
    tagged.visit("mail/2")
    tagged.locator(".addTag").click()
    expect(panel.locator(".noTag")).to_have_text("사용하는 태그가 없습니다. 태그 관리에서 추가해 주세요.")


@both
def test_other_page(tagged, db):
    """다른 화면에 같은 번호가 있어도 창은 그 메일의 상세에서만 열려 있고 거기서만 저장한다. 나갔다 오면 후보를 새로 정하고, 떠나지 않기로 하면 그대로 쓴다."""
    sent = []
    tagged.on("request", lambda request: request.url.endswith("/mail-tags") and sent.append(request.url))
    adding, panel, offered = tagged.locator(".addTag"), picker(tagged), tagged.locator(".tagOn")
    go = lambda place: tagged.evaluate("place => {location.hash = place}", place)  # noqa: E731
    tagged.visit("customers/2")
    go("mail/2")
    expect(offered).to_have_text(["＋ 납기문의", "＋ 발주요청"])
    adding.click()
    expect(panel).to_be_visible()
    tagged.go_back()
    expect(adding).to_have_count(0)
    expect(panel).to_be_hidden()
    go("mail/2")
    adding.click()
    go("reply/2")
    expect(panel).to_be_hidden()
    # 주소가 먼저 바뀐 짧은 사이에 체크해도 보내지 않는다.
    go("mail/2")
    adding.click()
    tagged.evaluate("history.replaceState(null, '', '#customers/2')")
    box(tagged, "발주요청").click()
    expect(panel).to_be_hidden()
    settle(tagged)
    assert sent == [] and attached(db, 2) == []
    # 받은 메일과 보낸 메일을 함께 보는 목록에서 연 상세에서도 고른다.
    tagged.visit("all/2")
    adding.click()
    box(tagged, "발주요청").click()
    expect(tagged.locator('.tagName[data-tag="1"]')).to_be_visible()
    settle(tagged)
    assert len(sent) == 1 and attached(db, 2) == [1]
    expect(panel).to_be_visible()
    change_mail_tag(db, {"action": "remove", "mail": 2, "tag": 1})

    db.execute("INSERT INTO mail(sender,title) SELECT '담당자','문의 '||n FROM generate_series(1,2) n")
    for mid, in db.execute("SELECT id FROM mail WHERE title LIKE '문의 _'").fetchall():
        change_mail_tag(db, {"action": "add", "mail": mid, "tag": 1})
    tagged.visit("mail/2")
    expect(offered).to_have_text(["＋ 발주요청", "＋ 납기문의"])
    db.execute("DELETE FROM mail_tag WHERE tag_id=1")
    tagged.evaluate("window.onhashchange()")
    settle(tagged)
    expect(offered).to_have_text(["＋ 발주요청", "＋ 납기문의"])
    go("mail?q=")
    expect(adding).to_have_count(0)
    go("mail/2")
    expect(offered).to_have_text(["＋ 납기문의"])

    # 저장하지 않은 것이 있어 떠나지 않기로 하면 주소만 되돌아오고 화면은 그대로다.
    tagged.evaluate("window.onhashchange = () => history.replaceState(null, '', '#mail/2')")
    go("customers/2")
    tagged.wait_for_function("location.hash === '#mail/2'")
    adding.click()
    box(tagged, "발주요청").click()
    expect(shown(tagged)).to_have_text(["#발주요청×"])
    offered.first.click()
    expect(shown(tagged)).to_have_text(["#납기문의×", "#발주요청×"])
