"""메일함의 저장 필터 화면: 저장하고 불러오기, 바꿔 저장하기, 두 탭, 남의 주소와 삭제된 필터, 읽을 수 없는 필터, 실패, 넓이."""
import json
from datetime import date, timedelta
from functools import partial

import pytest

expect = pytest.importorskip("playwright.sync_api").expect

from backend.common import workdays  # noqa: E402
from backend.mail.tags import change_mail_tag  # noqa: E402
from backend.saved_filters.service import change_filter  # noqa: E402
from identity import DEFAULT_USER  # noqa: E402
from test_late_reply import hold, settle  # noqa: E402
from test_mail_browser import desk, items, new_tab, permit, virtual  # noqa: E402,F401
from test_mail_search import NOW, letter  # noqa: E402
from test_mail_search_browser import chosen, condition, conditions, panel, titles, today  # noqa: E402,F401
from test_mail_tags_browser import tagged  # noqa: E402,F401
from test_product_dialog import page  # noqa: E402,F401
from test_virtual_mail import enabled  # noqa: E402,F401

pytestmark = pytest.mark.browser
UNREGISTERED = {"direction": "received", "registered": False}


def keep(db, name, conditions=UNREGISTERED, owner=DEFAULT_USER.actor_id):  # noqa: F811
    """화면을 거치지 않고 필터를 저장해 '번호-버전'을 돌려준다."""
    with db.transaction():
        return change_filter(db, {"action": "add", "target": "mail", "name": name, "conditions": conditions}, owner=owner)


def stored(db):
    return db.execute("SELECT name,conditions,version FROM saved_filter ORDER BY id").fetchall()


def name(page):  # noqa: F811
    return page.locator(".savedName")


def state(page):  # noqa: F811
    return page.locator(".saved [role=status]")


def save(page):  # noqa: F811
    """[조건 저장]"""
    return page.locator(".search .keep")


def to_save(page):  # noqa: F811
    """연 필터의 조건을 바꿔 [조건 저장]이 그 필터에 저장할 때만 있다."""
    return page.locator(".search .keep.on")


def window(page):  # noqa: F811
    return page.locator("#savedDialog")


def open_filter(page, title):  # noqa: F811
    name(page).click()
    window(page).get_by_role("link", name=title, exact=True).click()
    expect(name(page)).to_have_text(title)
    expect(page.locator(".results")).not_to_have_attribute("aria-busy", "true")


def add_filter(page, title):  # noqa: F811
    name(page).click()
    window(page).locator(".addFilter input").fill(title)
    window(page).get_by_role("button", name="새 필터로 저장").click()
    expect(window(page)).to_be_hidden()
    expect(name(page)).to_have_text(title)


def test_example(tagged, db):  # noqa: F811
    """긴급 견적요청을 키보드로 저장하고 연다. 태그를 붙이고 떼면 결과가 따라 바뀌고, 필터를 삭제해도 메일과 태그는 남는다."""
    a, b = letter(db, "A"), letter(db, "B")
    tag = partial(change_mail_tag, db)
    for mail, number in ((a, 1), (a, 3), (b, 1)):
        tag({"action": "add", "mail": mail, "tag": number})
    db.execute("DELETE FROM mail_tag WHERE mail_id=1")
    tagged.visit("mail?tags=1,3")
    expect(titles(tagged)).to_have_text(["A"])
    name(tagged).focus()
    tagged.keyboard.press("Enter")
    expect(window(tagged).locator(".found")).to_have_text("저장한 필터가 없습니다.")
    tagged.keyboard.press("Tab")
    tagged.keyboard.type("긴급 견적요청")
    tagged.keyboard.press("Enter")
    expect(window(tagged)).to_be_hidden()
    expect(name(tagged)).to_have_text("긴급 견적요청")
    expect(name(tagged)).to_be_focused()
    assert stored(db) == [("긴급 견적요청", {"direction": "received", "tags": {"all": [1, 3]}}, 1)]

    tag({"action": "add", "mail": b, "tag": 3})
    tagged.visit("sent")
    name(tagged).focus()
    tagged.keyboard.press("Enter")
    expect(window(tagged).get_by_role("link")).to_have_text(["긴급 견적요청"])
    tagged.keyboard.press("Tab")
    tagged.keyboard.press("Enter")
    # 저장한 메일함이 지금과 달라 받은 메일로 옮겨도 초점은 필터의 이름에 있다.
    expect(titles(tagged)).to_have_text(["B", "A"])
    expect(name(tagged)).to_be_focused()
    assert conditions(tagged) == {"tags": "1,3", "filter": "1-1"} and "#mail?" in tagged.url
    # 태그별로 세면 둘씩이고 메일은 둘이다.
    expect(tagged.locator(".results .tag")).to_have_text(["#납기문의", "#발주요청"] * 2)
    expect(tagged.locator(".total [role=status]")).to_contain_text("2통")

    items(tagged).last.click()
    tagged.get_by_label("납기문의 태그 떼기").click()
    expect(titles(tagged)).to_have_text(["B"])
    expect(tagged.locator(".detail h2")).to_have_text("A")
    expect(state(tagged)).to_be_empty()
    linked = db.execute("SELECT mail_id,tag_id FROM mail_tag ORDER BY 1,2").fetchall()
    name(tagged).click()
    window(tagged).get_by_role("button", name="삭제").click()
    expect(window(tagged)).to_be_hidden()
    expect(name(tagged)).to_have_text("저장 필터")
    assert "‘긴급 견적요청’ 필터를 삭제할까요?" in tagged.asked[-1] and stored(db) == []
    # 조건과 열어 둔 메일은 그대로다.
    assert conditions(tagged) == {"tags": "1,3"} and f"#mail/{a}" in tagged.url
    expect(titles(tagged)).to_have_text(["B"])
    assert db.execute("SELECT mail_id,tag_id FROM mail_tag ORDER BY 1,2").fetchall() == linked == [(a, 1), (b, 1), (b, 3)]


def test_every_condition(tagged, today, db, monkeypatch):  # noqa: F811
    """어떤 조건이든 저장했다 불러오면 주소의 뜻과 결과가 같다. 보고 업무일은 여는 날을 따르고 고른 보고일은 그대로다."""
    for title, hours, tag in (("오늘", 1, 1), ("어제 저녁", 14, 2), ("어제 낮", 20, None), ("a?b#c&d%e+f", 90, 3)):
        mid = letter(db, title, received_at=NOW - timedelta(hours=hours), recipients=["other@example.test"])
        if tag:
            db.execute("INSERT INTO mail_tag(mail_id,tag_id) VALUES (%s,%s)", (mid, tag))
    kinds = ["state=미등록", "state=등록 완료", "period=today", "period=report", "period=report&day=2026-12-22", "from=2026-12-18&to=2026-12-21", "receipt=cc",
             "replied=no", "tags=1,2&match=any", "tags=1&without=3", "untagged=1", "q=a%3Fb%23c%26d%25e%2Bf", "q=견적 요청&state=등록 완료&period=report&replied=no&without=2",
             "q=%20어제%20%20&period=report"]
    seen = {}
    for number, address in enumerate(kinds):
        tagged.visit("mail?" + address)
        expect(tagged.locator(".total [role=status]")).to_contain_text("통 가운데")
        expect(tagged.locator(".results")).not_to_have_attribute("aria-busy", "true")
        seen[number] = conditions(tagged), titles(tagged).all_text_contents()
        add_filter(tagged, f"필터 {number}")
        assert conditions(tagged) == {**seen[number][0], "filter": f"{number + 1}-1"}
    assert len({tuple(found) for _, found in seen.values()}) > 6
    tagged.visit("sent")
    for number, (address, found) in seen.items():
        open_filter(tagged, f"필터 {number}")
        expect(titles(tagged)).to_have_text(found)
        expect(state(tagged)).to_be_empty()
        assert conditions(tagged) == {**address, "filter": f"{number + 1}-1"}
    monkeypatch.setattr(workdays, "now", lambda: NOW + timedelta(days=1))
    open_filter(tagged, "필터 3")
    expect(tagged.locator(".total")).to_contain_text("12/22(화) 17:00 ~ 12/23(수) 17:00")
    expect(items(tagged)).to_have_count(0)
    open_filter(tagged, "필터 4")
    expect(tagged.locator(".total")).to_contain_text("12/21(월) 17:00 ~ 12/22(화) 17:00")
    expect(titles(tagged)).to_have_text(seen[4][1])


def test_both_boxes(tagged, db):  # noqa: F811
    """받은 메일과 보낸 메일을 주소로 함께 찾은 조건도 저장하고 다시 연다."""
    letter(db, "보낸 메일", sent=True, recipients=["kim@buyer.example"])
    letter(db, "받은 메일", cc=["kim@buyer.example"])
    tagged.visit("all?addr=kim@buyer.example&origin=sent")
    expect(items(tagged)).to_have_count(2)
    add_filter(tagged, "김영수")
    assert db.execute("SELECT conditions FROM saved_filter").fetchall() == [({"direction": "both", "address": "kim@buyer.example"},)]
    expect(name(tagged)).to_have_text("김영수")
    tagged.visit("mail")
    open_filter(tagged, "김영수")
    expect(items(tagged)).to_have_count(2)
    assert "#all?addr=kim%40buyer.example&filter=1-1" in tagged.url
    name(tagged).click()
    expect(window(tagged).locator(".hit small")).to_have_text("받은 메일과 보낸 메일")


def test_change(tagged, db):  # noqa: F811
    """조건을 바꾸면 '바뀜'을 알리고 [저장]을 눌러야 저장된다. 상세에 고른 고객사는 남고, 새로고침과 뒤로 가기에도 조건과 필터가 그대로다."""
    keep(db, "미등록 메일")
    tagged.visit("mail")
    open_filter(tagged, "미등록 메일")
    expect(to_save(tagged)).to_have_count(0)
    items(tagged).filter(has_text="<새> 문의").click()
    tagged.locator("#customer").select_option("2")
    held = hold(tagged, "**/search?**", "GET")
    with tagged.expect_request("**/search?**"):
        tagged.locator(".search input").fill("문의")
    expect(state(tagged)).to_be_empty()
    held[0].continue_()
    expect(state(tagged)).to_have_text("바뀜")
    assert stored(db)[0][1:] == (UNREGISTERED, 1)
    tagged.reload()
    expect(state(tagged)).to_have_text("바뀜")
    expect(name(tagged)).to_have_text("미등록 메일")
    tagged.locator("#customer").select_option("2")
    save(tagged).click()
    expect(to_save(tagged)).to_have_count(0)
    expect(state(tagged)).to_be_empty()
    expect(save(tagged)).to_be_focused()
    assert stored(db) == [("미등록 메일", {**UNREGISTERED, "words": "문의"}, 2)]
    assert conditions(tagged) == {"state": "미등록", "q": "문의", "filter": "1-2"}
    # 이름을 고쳐도 상세는 다시 그리지 않고, 메일의 링크에는 새 버전이 남는다.
    name(tagged).click()
    window(tagged).get_by_label("연 필터의 이름").fill("새 이름")
    window(tagged).get_by_role("button", name="이름 고치기").click()
    expect(name(tagged)).to_have_text("새 이름")
    expect(tagged.locator("#customer")).to_have_value("2")
    items(tagged).filter(has_text="바깥 문의").click()
    expect(tagged.locator(".detail h2")).to_have_text("바깥 문의")
    assert conditions(tagged)["filter"] == "1-3"
    # 저장하기 전의 주소로 돌아가도 내가 바꾼 것을 남이 바꾼 것으로 알리지 않는다.
    tagged.go_back()
    tagged.go_back()
    expect(items(tagged)).to_have_count(2)
    expect(state(tagged)).to_have_text("바뀜")
    assert conditions(tagged) == {"state": "미등록", "filter": "1-3"}

    # 조건을 하나씩 다 빼도 필터는 열려 있지만 조건 없이 저장할 수는 없다.
    tagged.locator('.filter[value=""]').click()
    expect(state(tagged)).to_have_text("바뀜 · 조건이 없어 저장할 수 없습니다.")
    expect(save(tagged)).to_be_disabled()
    expect(items(tagged)).to_have_count(3)
    # 메일함을 옮기거나 [초기화]를 누르면 필터를 닫는다.
    tagged.locator('.filter[value="등록 완료"]').click()
    tagged.locator('.mailbar a[href^="#sent"]').click()
    expect(name(tagged)).to_have_text("저장 필터")
    assert conditions(tagged) == {"state": "등록 완료"}
    open_filter(tagged, "새 이름")
    tagged.locator(".all").click()
    expect(name(tagged)).to_have_text("저장 필터")
    assert conditions(tagged) == {} and stored(db)[0][2] == 3


def test_draft_stays(virtual, tagged, db):  # noqa: F811
    """메일을 적는 동안 필터를 저장하고 이름을 고치고 닫고 삭제해도 적던 글이 남는다."""
    keep(db, "미등록 메일")
    tagged.visit("write?state=미등록&q=문의&filter=1-1")
    draft = tagged.locator(".draft textarea")
    draft.fill("적던 글")
    save(tagged).click()
    expect(to_save(tagged)).to_have_count(0)
    assert stored(db)[0][2] == 2
    expect(draft).to_have_value("적던 글")
    name(tagged).click()
    window(tagged).get_by_label("연 필터의 이름").fill("새 이름")
    tagged.keyboard.press("Enter")
    expect(name(tagged)).to_have_text("새 이름")
    name(tagged).click()
    window(tagged).get_by_role("button", name="필터 닫기").click()
    expect(name(tagged)).to_have_text("저장 필터")
    assert conditions(tagged) == {"state": "미등록", "q": "문의"} and stored(db)[0][::2] == ("새 이름", 3)
    add_filter(tagged, "다른 필터")
    name(tagged).click()
    window(tagged).get_by_role("button", name="삭제").click()
    expect(name(tagged)).to_have_text("저장 필터")
    expect(draft).to_have_value("적던 글")
    assert len(stored(db)) == 1 and "#write?" in tagged.url
    # 필터를 새로 여는 것은 옮기는 것이므로 먼저 묻는다. 옮기지 않으면 창만 닫히고, 뒤에 목록을 다시 그려도 초점을 가져가지 않는다.
    tagged.asked.clear()
    tagged.agree, url = False, tagged.url
    name(tagged).click()
    with tagged.expect_event("dialog"):
        window(tagged).get_by_role("link", name="새 이름").click()
    settle(tagged)
    expect(window(tagged)).to_be_hidden()
    expect(name(tagged)).to_have_text("저장 필터")
    expect(draft).to_have_value("적던 글")
    assert tagged.url == url and len(tagged.asked) == 1
    tagged.evaluate("document.activeElement.blur()")
    tagged.locator(".filter[value='미등록']").evaluate("button => button.click()")
    expect(tagged.locator(".results")).not_to_have_attribute("aria-busy", "true")
    assert tagged.evaluate("document.activeElement === document.body")
    tagged.agree = True
    open_filter(tagged, "새 이름")
    expect(draft).to_have_count(0)


def test_two_tabs(tagged, db):  # noqa: F811
    """두 탭에서 같은 필터를 열면 먼저 저장한 것이 남는다. 늦은 쪽은 새로고침해도 예전 조건으로 덮어쓰지 못하고 최신 필터를 열 수 있다."""
    keep(db, "함께 연 필터")
    first = {**UNREGISTERED, "words": "문의"}
    tagged.visit("mail?state=미등록&filter=1-1")
    late = new_tab(tagged)
    late.goto(f"{tagged.base}/#mail?q=바깥&filter=1-1")
    for tab in (tagged, late):
        expect(name(tab)).to_have_text("함께 연 필터")
    expect(state(late)).to_have_text("바뀜")
    tagged.locator(".search input").fill("문의")
    save(tagged).click()
    expect(to_save(tagged)).to_have_count(0)
    # 목록을 읽은 뒤에 바뀌었으면 서버가 거절한다.
    save(late).click()
    expect(late.locator(".saved [role=alert]")).to_contain_text("먼저 바꾼 필터입니다")
    expect(state(late)).to_have_text("다른 곳에서 먼저 바뀜")
    assert stored(db) == [("함께 연 필터", first, 2)] and conditions(late) == {"q": "바깥", "filter": "1-1"}
    late.reload()
    expect(state(late)).to_have_text("다른 곳에서 먼저 바뀜")
    expect(to_save(late)).to_have_count(0)
    name(late).click()
    expect(window(late).get_by_role("button", name="삭제")).to_be_disabled()
    late.keyboard.press("Escape")
    late.locator(".saved .latest").click()
    expect(late.locator(".search input")).to_have_value("문의")
    expect(state(late)).to_be_empty()
    assert conditions(late) == {"state": "미등록", "q": "문의", "filter": "1-2"} and stored(db) == [("함께 연 필터", first, 2)]


def test_changed_elsewhere(tagged, db):  # noqa: F811
    """필터가 든 주소로 돌아오면 다른 탭에서 삭제하거나 고친 것을 안다. 확인하는 동안에도 메일은 보이고 저장은 할 수 없다. 메일을 고르거나 조건을 바꿀 때는 다시 읽지 않는다."""
    def away(*changes):
        tagged.locator("#estimateNav").click()
        expect(name(tagged)).to_have_count(0)
        for data in changes:
            with db.transaction():
                change_filter(db, data, owner=DEFAULT_USER.actor_id)
        asked.clear()

    asked = []
    tagged.on("request", lambda request: asked.append(request.url) if request.url.endswith("/saved-filters/mail") else None)
    for title in ("지울 필터", "고칠 필터"):
        keep(db, title)
    tagged.visit("mail")
    open_filter(tagged, "지울 필터")
    away({"action": "delete", "filter": 1, "version": 1})
    held = hold(tagged, "**/saved-filters/mail", "GET")
    tagged.go_back()
    expect(items(tagged)).to_have_count(2)
    tagged.locator(".search input").fill("문의")
    expect(tagged.locator(".results")).not_to_have_attribute("aria-busy", "true")
    settle(tagged)
    expect(name(tagged)).to_have_text("지울 필터")
    expect(to_save(tagged)).to_have_count(0)
    name(tagged).focus()
    held[0].continue_()
    expect(name(tagged)).to_have_text("저장 필터")
    expect(name(tagged)).to_be_focused()
    expect(tagged.locator(".saved")).to_be_hidden()
    assert conditions(tagged) == {"state": "미등록", "q": "문의", "filter": "1-1"}
    items(tagged).first.click()
    expect(tagged.locator(".detail h2")).to_be_visible()
    tagged.locator('.filter[value=""]').click()
    expect(items(tagged)).to_have_count(3)
    expect(tagged.locator(".saved")).to_be_hidden()
    assert len(asked) == 1

    # 이 탭에서 저장한 것은 저장하기 전의 주소로 돌아와도 남이 바꾼 것이 아니다. 남이 이름을 고쳤으면 새 이름과 함께 알린다.
    tagged.visit("mail?state=미등록&q=문의&filter=2-1")
    expect(save(tagged)).to_be_enabled()
    asked.clear()
    save(tagged).click()
    expect(to_save(tagged)).to_have_count(0)
    assert len(asked) == 1
    away()
    tagged.evaluate("location.hash='mail?state=미등록&q=문의&filter=2-1'")
    expect(name(tagged)).to_have_text("고칠 필터")
    settle(tagged)
    expect(state(tagged)).to_be_empty()
    assert conditions(tagged)["filter"] == "2-2" and len(asked) == 1
    away({"action": "rename", "filter": 2, "version": 2, "name": "고친 이름"})
    tagged.go_back()
    expect(name(tagged)).to_have_text("고친 이름")
    expect(state(tagged)).to_have_text("다른 곳에서 먼저 바뀜")
    expect(to_save(tagged)).to_have_count(0)
    tagged.locator(".saved .latest").click()
    expect(state(tagged)).to_be_empty()

    # 확인하지 못했으면 메일은 조회하고 알던 필터도 그대로 쓴다. 창을 연 사이 삭제한 필터를 골라도 이름이 남지 않는다.
    away()
    tagged.route("**/saved-filters/mail", lambda route: route.abort(), times=1)
    tagged.go_back()
    expect(items(tagged)).to_have_count(2)
    tagged.locator(".search input").fill("바깥")
    expect(save(tagged)).to_be_enabled()
    keep(db, "그사이 지울 필터")
    name(tagged).click()
    link = window(tagged).get_by_role("link", name="그사이 지울 필터")
    expect(link).to_be_visible()
    with db.transaction():
        change_filter(db, {"action": "delete", "filter": 3, "version": 1}, owner=DEFAULT_USER.actor_id)
    link.click()
    expect(name(tagged)).to_have_text("저장 필터")
    expect(items(tagged)).to_have_count(2)


def test_not_mine(tagged, db):  # noqa: F811
    """남의 필터나 삭제된 필터, 모양이 틀린 필터의 주소는 조건으로만 조회한다. 남의 필터 이름은 화면과 응답 어디에도 없다."""
    keep(db, "남의 비밀 이름", owner="다른 사람")
    for value in ("1-1", "9-1", "1", "1-1-1", "x", "0-1", ""):
        tagged.visit(f"mail?state=미등록&filter={value}")
        expect(items(tagged)).to_have_count(2)
        settle(tagged)
        expect(name(tagged)).to_have_text("저장 필터")
        expect(tagged.locator(".saved")).to_be_hidden()
    answers = []
    tagged.goto("about:blank")
    tagged.on("response", lambda response: answers.append(response) if "/frontend/" not in response.url else None)
    tagged.goto(f"{tagged.base}/#mail?filter=1-1")
    expect(items(tagged)).to_have_count(3)
    expect(tagged.locator(".all")).to_be_disabled()
    name(tagged).click()
    expect(window(tagged).locator(".found")).to_have_text("저장한 필터가 없습니다.")
    expect(window(tagged).locator(".openedFilter")).to_be_hidden()
    assert "비밀" not in tagged.content() and any("/saved-filters/mail" in answer.url for answer in answers)
    assert not [answer.url for answer in answers if "비밀" in answer.text()]


def test_unreadable(tagged, db):  # noqa: F811
    """조건을 읽을 수 없는 필터는 전체 메일로 열리지 않고 까닭을 보인다. 조건을 다시 골라 저장할 때까지 저장된 것은 그대로다."""
    keep(db, "없는 태그")
    broken = {"direction": "received", "tags": {"all": [99]}}
    db.execute("UPDATE saved_filter SET conditions=%s", (json.dumps(broken),))
    tagged.visit("mail")
    name(tagged).click()
    expect(window(tagged).locator(".hit")).to_contain_text("조건을 읽을 수 없음")
    window(tagged).get_by_role("link", name="없는 태그").click()
    alert = tagged.locator(".results [role=alert]")
    expect(alert).to_contain_text("‘없는 태그’ 필터를 열 수 없습니다.")
    expect(items(tagged)).to_have_count(0)
    expect(to_save(tagged)).to_have_count(0)
    # 새로고침해 필터를 아직 확인하지 못한 동안에도 전체 메일을 보이지 않는다.
    held = hold(tagged, "**/saved-filters/mail", "GET")
    tagged.reload()
    expect(tagged.locator(".results")).to_have_text("저장 필터를 확인하는 중입니다.")
    held[0].continue_()
    expect(alert).to_contain_text("없는 태그가 들어 있습니다.")
    tagged.get_by_role("button", name="조건 고르기").click()
    expect(panel(tagged).get_by_role("button", name="전체")).to_be_focused()
    tagged.keyboard.press("Escape")
    expect(condition(tagged, "period")).to_be_focused()
    condition(tagged, "tags").click()
    panel(tagged).get_by_label("발주요청 포함").click()
    panel(tagged).get_by_role("button", name="적용").click()
    expect(items(tagged)).to_have_count(1)
    expect(chosen(tagged)).to_have_text(["#발주요청"])
    expect(state(tagged)).to_have_text("바뀜")
    assert stored(db) == [("없는 태그", broken, 1)]
    save(tagged).click()
    expect(state(tagged)).to_be_empty()
    assert stored(db) == [("없는 태그", {"direction": "received", "tags": {"all": [1]}}, 2)]


def test_only_box(tagged, db):  # noqa: F811
    """메일함뿐인 조건이 저장된 필터를 열면 전체 메일이 아니라 까닭과 [조건 고르기]가 보인다."""
    keep(db, "메일함뿐")
    db.execute("""UPDATE saved_filter SET conditions='{"direction":"received"}'""")
    tagged.visit("mail?state=미등록")
    name(tagged).click()
    window(tagged).get_by_role("link", name="메일함뿐").click()
    expect(tagged.locator(".results [role=alert]")).to_contain_text("조건을 하나 이상 골라 주세요.")
    expect(tagged.locator(".results button")).to_have_text(["조건 고르기", "모두 보기"])
    expect(items(tagged)).to_have_count(0)
    expect(tagged.locator(".total [role=status]")).to_be_empty()
    assert conditions(tagged) == {"filter": "1-1"}


def test_failure(tagged, db):  # noqa: F811
    """저장하지 못하면 까닭을 알리고 조건과 적던 이름이 남는다. 필터 목록을 읽지 못해도 조건으로는 조회한다."""
    keep(db, "있는 이름")
    tagged.visit("mail?q=문의&filter=1-1")
    expect(state(tagged)).to_have_text("바뀜")
    answers = [lambda route: route.fulfill(status=500), lambda route: route.abort()]
    tagged.route("**/saved-filters", lambda route: answers.pop(0)(route) if answers else route.fallback())
    alert = tagged.locator(".saved [role=alert]")
    save(tagged).click()
    expect(alert).to_have_text("서비스가 일시 중단되었습니다. 복구된 뒤 처리 결과를 확인하고 다시 시도해 주세요.")
    expect(save(tagged)).to_be_focused()
    save(tagged).click()
    expect(alert).to_contain_text("저장 결과를 확인하지 못했습니다.")
    expect(state(tagged)).to_have_text("바뀜")
    assert stored(db)[0][2] == 1 and conditions(tagged) == {"q": "문의", "filter": "1-1"}
    name(tagged).click()
    adding = window(tagged).locator(".addFilter")
    adding.get_by_role("textbox").fill("있는  이름")
    adding.get_by_role("button").click()
    expect(window(tagged).locator("[role=alert]")).to_have_text("같은 이름의 필터가 이미 있습니다. 다른 이름을 적어 주세요.")
    expect(adding.get_by_role("textbox")).to_have_value("있는  이름")
    adding.get_by_role("textbox").fill("새 필터")
    adding.get_by_role("button").click()
    expect(name(tagged)).to_have_text("새 필터")
    expect(alert).to_be_empty()
    number, = db.execute("SELECT id FROM saved_filter WHERE name='새 필터'").fetchone()
    assert len(stored(db)) == 2 and conditions(tagged) == {"q": "문의", "filter": f"{number}-1"}

    tagged.route("**/saved-filters/mail", lambda route: route.abort())
    tagged.reload()
    expect(alert).to_have_text("저장 필터를 불러오지 못했습니다.")
    expect(tagged.locator(".total [role=status]")).to_have_text("3통 가운데 3통")
    # 조건이 없으면 어떤 필터인지 모르므로 전체 메일을 보이지 않는다.
    tagged.visit(f"mail?filter={number}-1")
    expect(tagged.locator(".results [role=alert]")).to_have_text("저장 필터를 불러오지 못했습니다.")
    expect(items(tagged)).to_have_count(0)
    tagged.unroute("**/saved-filters/mail")
    tagged.locator(".results").get_by_role("button", name="다시 시도").click()
    expect(items(tagged)).to_have_count(3)
    expect(state(tagged)).to_contain_text("바뀜")


def test_day_off(tagged, today, db, monkeypatch):  # noqa: F811
    """저장한 뒤 쉬는 날이 된 보고일의 필터는 까닭과 다음 근무일을 보인다. 그날로 옮기면 '바뀜'이고 저장할 수 있다."""
    keep(db, "연말 보고", {"direction": "received", "period": {"kind": "report", "day": "2026-12-28"}})
    monkeypatch.setitem(workdays.HOLIDAYS, date(2026, 12, 28), "임시 휴일")
    tagged.visit("mail")
    name(tagged).click()
    window(tagged).get_by_role("link").click()
    expect(tagged.locator(".results [role=alert]")).to_contain_text("쉬는 날은 보고일로 고를 수 없습니다")
    expect(name(tagged)).to_have_text("연말 보고")
    expect(to_save(tagged)).to_have_count(0)
    tagged.locator(".nextDay").click()
    expect(state(tagged)).to_have_text("바뀜")
    save(tagged).click()
    expect(state(tagged)).to_be_empty()
    assert stored(db)[0][1]["period"] == {"kind": "report", "day": "2026-12-29"}


def test_save_button(tagged, db):  # noqa: F811
    """[조건 저장]은 조건이 없으면 눌리지 않고, 연 필터가 없거나 바꾸지 않았으면 새 이름을 묻는다. 바꿨으면 그 필터에 저장한다."""
    tagged.visit("mail")
    expect(save(tagged)).to_be_disabled()
    condition(tagged, "state").click()
    panel(tagged).get_by_role("button", name="미등록").click()
    for title in ("첫째", "둘째"):
        expect(save(tagged)).to_have_attribute("title", "새 필터로 저장")
        save(tagged).click()
        expect(window(tagged).locator(".addFilter input")).to_be_focused()
        tagged.keyboard.type(title)
        tagged.keyboard.press("Enter")
        expect(window(tagged)).to_be_hidden()
        expect(name(tagged)).to_have_text(title)
        expect(tagged.locator(".saved")).to_be_hidden()
        expect(save(tagged)).to_be_focused()
    tagged.locator(".search input").fill("문의")
    expect(save(tagged)).to_have_attribute("title", "‘둘째’ 필터에 저장")
    expect(tagged.locator(".saved b").first).to_have_text("둘째")
    save(tagged).click()
    expect(state(tagged)).to_be_empty()
    expect(window(tagged)).to_be_hidden()
    assert stored(db) == [("첫째", UNREGISTERED, 1), ("둘째", {**UNREGISTERED, "words": "문의"}, 2)]


def test_reader(tagged, db, monkeypatch):  # noqa: F811
    """메일을 바꾸는 권한이 없어도 제 필터를 저장한다."""
    permit(monkeypatch)
    tagged.visit("mail?q=문의")
    add_filter(tagged, "조회만 하는 사람")
    assert [title for title, *_ in stored(db)] == ["조회만 하는 사람"]


def test_width(tagged, db):  # noqa: F811
    """30자 이름과 필터 30개가 있어도 1024, 1366, 1920에서 옆으로 밀리지 않고 창의 [닫기]까지 보인다."""
    for number in range(30):
        keep(db, "가나다라마바사아자차" * 2 + f"WWWWWWWW{number:02}")
    tagged.visit("mail")
    for width in (1024, 1366, 1920):
        tagged.set_viewport_size({"width": width, "height": 700})
        tagged.visit("mail/2?q=문의&filter=30-1")
        expect(state(tagged)).to_have_text("바뀜")
        over = """() => [document.documentElement, ...document.querySelectorAll('.mailbox section, .search, .saved, .saved *, dialog[open], dialog[open] :not(input)')]
            .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1).map(el => el.className || el.tagName)"""
        assert tagged.evaluate(over) == [], width
        name(tagged).click()
        expect(window(tagged).locator(".hit")).to_have_count(30)
        expect(window(tagged).locator(".productActions button")).to_be_in_viewport(ratio=1)
        assert tagged.evaluate(over) == [], width
