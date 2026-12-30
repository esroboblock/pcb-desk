"""직원 메일함에서 조건을 골라 보는 화면: 조건 창과 칩, 주소, 쪽 넘기기, 거절과 연결 실패, 다시 묻기, 태그 창의 초점."""
import unicodedata
from datetime import datetime, timedelta
from urllib.parse import parse_qs

import pytest

expect = pytest.importorskip("playwright.sync_api").expect

from app import create_order, link_mail  # noqa: E402
from backend.common import workdays  # noqa: E402
from backend.common.workdays import KST  # noqa: E402
from backend.mail.search import search  # noqa: E402
from backend.mail.tags import add_tag, change_mail_tag  # noqa: E402
from test_late_reply import hold, settle  # noqa: E402
from test_mail_browser import desk, heard, items, listen, new_tab  # noqa: E402,F401
from test_mail_search import NOW, letter  # noqa: E402
from test_mail_tags_browser import tagged  # noqa: E402,F401
from test_order import model, new_order  # noqa: E402
from test_product_dialog import page  # noqa: E402,F401
from test_spec_page import wait_for  # noqa: E402

pytestmark = pytest.mark.browser


@pytest.fixture
def today(monkeypatch):
    """오늘은 2026-12-22 화요일 9시다."""
    monkeypatch.setattr(workdays, "now", lambda: NOW)


def chips(page):  # noqa: F811
    return page.locator(".chips .tag")


def conditions(page):  # noqa: F811
    """주소에 남은 조건."""
    return {name: value for name, (value,) in parse_qs(page.url.partition("?")[2]).items()}


def titles(page):  # noqa: F811
    return page.locator(".results .item > div:not(.itemTags)")


def test_same_words(tagged, db):  # noqa: F811
    """서버의 찾기가 견적서와 수주에 메일을 이을 때 쓰는 화면의 찾기와 같은 메일을 찾는다."""
    letter(db, "PCB 제작 문의", sender="홍길동", recipients=["Sales@example.test", "team@example.test"], body="4층 100%_주문\n납기는 1/5")
    letter(db, unicodedata.normalize("NFD", "견적 요청드립니다"), sender="Lee", body="ÀÉ Straße\t탭\\역슬래시")
    letter(db, "빈 본문", sender_address="a+b@example.test", body="")
    # 발주로만 등록해 보낸 회사가 없는 메일. 고객사가 다른 두 수주에 이었다.
    ordered = letter(db, "발주서 송부", sender="이순신")
    with db.transaction():
        for customer in (1, 2):
            link_mail(db, {"order": create_order(db, new_order(model("보드"), customer=customer)), "mail": ordered, "action": "link"})
        # 다른 고객사의 견적에 추가 자료로 이은 메일
        extra = letter(db, "도면 보냅니다", sender="강감찬")
        db.execute("INSERT INTO quote(customer_id,number) VALUES (2,'E-2'),(2,'E-3')")
        db.execute("INSERT INTO quote_mail(quote_id,mid) SELECT id,%s FROM quote WHERE number IN ('E-2','E-3')", (extra,))
    tagged.visit("mail")
    words = ["견적", "견적 요청", "요청 견적", "pcb", "PCB 납기", "100%", "%_", "_", "\\", "àé", "straße", "lee  탭", "테스트", "다른", "team@", "a+b@", "a.b@", " 문의 ", "센서 5개", "제어 120개", "없는말", "", "문의\n납기", "#납기문의", "발주 옛", "다른 고객", "고객 송부", "전자 다른", "다른 도면"]
    seen = tagged.evaluate("""async words=>{
      const [{mailTexts,readBodies},{hasWords}]=await Promise.all(['mail/view.js','common/search.js'].map(file=>import(new URL('./frontend/'+file,document.baseURI))))
      const list=(await (await fetch('messages/staff/overview')).json()).messages.filter(m=>!m.sent)
      await readBodies(list,'messages/staff')
      return words.map(text=>list.filter(m=>hasWords(text.trim(),mailTexts(m))).map(m=>m.id))
    }""", words)
    assert [search(db, {"direction": "received", "words": text}, addresses=[], now=NOW)["ids"] for text in words] == seen
    assert [seen[words.index(text)] for text in ("다른 고객", "고객 송부", "전자 다른", "다른 도면")] == [[extra, ordered], [ordered], [ordered], [extra]]
    assert seen[words.index("견적 요청")] and seen[words.index("발주 옛")] == [1] and not seen[words.index("없는말")]
    # 조건이 없으면 서버에 묻지 않고 다 보인다. 물었을 때와 같은 메일이 같은 차례로 보인다.
    asked = []
    tagged.on("request", lambda request: asked.append(request.url))
    tagged.visit("mail")
    whole = search(db, {"direction": "received"}, addresses=[], now=NOW)
    expect(items(tagged)).to_have_count(len(whole["ids"]))
    assert items(tagged).evaluate_all("rows => rows.map(row => row.hash)") == [f"#mail/{mid}" for mid in whole["ids"]]
    expect(tagged.locator(".filter b")).to_have_text([str(count) for count in whole["counts"].values()])
    assert not [url for url in asked if "/search?" in url]


def test_choose(tagged, today, db):  # noqa: F811
    """키보드로 창에서 한꺼번에 고른다. 고른 것은 칩과 주소에 남고 새로고침, 메일 열기, 뒤로 가기에도 그대로다. 취소하면 바뀌지 않는다."""
    for title, tags in (("A", (1, 3)), ("B", (1,)), ("C", (1, 2)), ("D", ())):
        mid = letter(db, title, received_at=NOW - timedelta(hours=1))
        for tag in tags:
            db.execute("INSERT INTO mail_tag(mail_id,tag_id) VALUES (%s,%s)", (mid, tag))
    letter(db, "E", received_at=NOW - timedelta(days=1), sender="다른 사람")
    tagged.visit("mail")
    more, window = tagged.locator(".more"), tagged.locator("#filterDialog")
    more.focus()
    tagged.keyboard.press("Enter")
    # 사용하지 않는 태그도 붙은 메일이 있으면 고를 수 있다.
    expect(window.locator(".hit b")).to_have_text(["#납기문의", "#발주요청", "#옛 분류 · 사용 안 함"])
    tagged.keyboard.press("ArrowRight")
    tagged.keyboard.press("ArrowRight")
    expect(window.get_by_label("보고 업무일", exact=True)).to_be_checked()
    expect(window.get_by_label("시작일")).to_be_hidden()
    window.get_by_label("태그 찾기").focus()
    tagged.keyboard.type("발주")
    expect(window.locator(".hit:visible")).to_have_count(1)
    tagged.keyboard.press("Enter")
    for name in ("발주요청 포함", "납기문의 포함", "옛 분류 제외"):
        window.get_by_label("태그 찾기").fill("")
        window.get_by_role("button", name=name).focus()
        tagged.keyboard.press("Space")
    window.get_by_label("하나 이상 포함").focus()
    tagged.keyboard.press("Space")
    window.get_by_role("button", name="적용").focus()
    tagged.keyboard.press("Enter")
    expect(titles(tagged)).to_have_text(["B", "A"])
    expect(more).to_be_focused()
    expect(more).to_have_text("조건 4")
    expect(chips(tagged)).to_have_text(["보고 업무일 12/21(월) 17:00 ~ 12/22(화) 17:00×", "#발주요청×", "#납기문의×", "#옛 분류 제외×"])
    expect(tagged.locator(".total [role=status]")).to_have_text("8통 가운데 2통")
    wanted = {"period": "report", "tags": "1,3", "match": "any", "without": "2"}
    assert conditions(tagged) == wanted
    items(tagged).last.click()
    expect(tagged.locator(".detail h2")).to_have_text("A")
    tagged.reload()
    expect(titles(tagged)).to_have_text(["B", "A"])
    assert conditions(tagged) == wanted
    tagged.go_back()
    expect(tagged.locator(".detail")).to_have_text("메일을 선택하세요.")
    expect(titles(tagged)).to_have_text(["B", "A"])

    # 창에는 지금 조건이 골라져 있다. 태그 없음을 고르면 포함과 제외가 풀리고, 취소하면 아무것도 바뀌지 않는다.
    more.click()
    expect(window.locator("[aria-pressed=true]")).to_have_count(3)
    window.get_by_label("태그 없음").check()
    expect(window.locator("[aria-pressed=true]")).to_have_count(0)
    window.get_by_role("button", name="취소").click()
    assert conditions(tagged) == wanted
    tagged.get_by_role("button", name="발주요청 포함 조건 빼기").click()
    expect(titles(tagged)).to_have_text(["A"])
    assert conditions(tagged) == {"period": "report", "tags": "3", "without": "2"}
    more.click()
    window.get_by_label("태그 없음").check()
    window.get_by_label("직접 지정").check()
    window.get_by_role("button", name="적용").click()
    expect(window).to_be_visible()
    window.get_by_label("시작일").fill("2026-12-21")
    window.get_by_label("종료일").fill("2026-12-22")
    window.get_by_role("button", name="적용").click()
    expect(titles(tagged)).to_have_text(["E", "D"])
    expect(chips(tagged)).to_have_text(["2026-12-21 ~ 2026-12-22×", "태그 없음×"])
    # 시각을 모르는 옛 메일은 기간을 고르면 빠진다. 메일 2에는 태그가 없다.
    expect(tagged.locator(".total [role=status]")).to_have_text("8통 가운데 2통 · 날짜가 없는 메일 1통은 빠졌습니다.")
    tagged.locator(".search .all").click()
    expect(items(tagged)).to_have_count(8)
    assert conditions(tagged) == {} and tagged.locator(".search input").evaluate("el => el === document.activeElement")


def test_report_day(tagged, db, monkeypatch):  # noqa: F811
    """지난 보고일을 골라 그 보고의 메일을 다시 본다. 쉬는 날이나 공휴일을 모르는 해를 고르면 다른 조건을 둔 채 보고일만 고친다."""
    monkeypatch.setattr(workdays, "now", lambda: datetime(2026, 12, 29, 9, tzinfo=KST))
    tagged.clock.set_fixed_time("2026-12-29T00:00:00Z")
    second = timedelta(seconds=1)
    for title, moment in (("앞", datetime(2026, 12, 24, 17, tzinfo=KST) - second), ("처음", datetime(2026, 12, 24, 17, tzinfo=KST)),
                          ("끝", datetime(2026, 12, 28, 17, tzinfo=KST) - second), ("뒤", datetime(2026, 12, 28, 17, tzinfo=KST))):
        for mid in (letter(db, title, received_at=moment), letter(db, "보낸 " + title, sent=True, sent_at=moment, received_at=None)):
            change_mail_tag(db, {"action": "add", "mail": mid, "tag": 1})
    more, window, alert = tagged.locator(".more"), tagged.locator("#filterDialog"), tagged.locator(".results [role=alert]")
    day, apply = window.get_by_label("보고일", exact=True), window.get_by_role("button", name="적용")
    tagged.visit("mail?tags=1")
    more.click()
    expect(day).to_be_hidden()
    window.get_by_label("보고일 지정").check()
    expect(window.get_by_label("시작일")).to_be_hidden()
    apply.click()
    expect(window).to_be_visible()
    day.fill("2026-12-25")
    apply.click()
    expect(alert).to_have_text("쉬는 날은 보고일로 고를 수 없습니다: 2026-12-25(금). 다음 근무일은 2026-12-28(월)입니다.")
    expect(items(tagged)).to_have_count(0)
    expect(more).to_have_text("조건 2")
    more.click()
    expect(day).to_have_value("2026-12-25")
    window.get_by_role("button", name="취소").click()
    expect(tagged.locator(".results button")).to_have_text(["12/28(월) 보고 보기", "모두 보기"])
    tagged.locator(".results button").first.click()

    def kept(*found):
        expect(titles(tagged)).to_have_text(found)
        expect(chips(tagged)).to_have_text(["보고일 12/28(월) · 12/24(목) 17:00 ~ 12/28(월) 17:00×", "#발주요청×"])
        assert conditions(tagged) == {"tags": "1", "period": "report", "day": "2026-12-28"}

    kept("끝", "처음")
    expect(tagged.locator(".search input")).to_be_focused()
    items(tagged).last.click()
    expect(tagged.locator(".detail h2")).to_have_text("처음")
    # 다음 날 다시 열어도 그 보고일이다.
    monkeypatch.setattr(workdays, "now", lambda: datetime(2026, 12, 30, 9, tzinfo=KST))
    tagged.reload()
    kept("끝", "처음")
    tagged.go_back()
    expect(tagged.locator(".detail")).to_have_text("메일을 선택하세요.")
    kept("끝", "처음")
    tagged.locator(".mailbar a", has_text="보낸 메일").click()
    kept("보낸 끝", "보낸 처음")
    tagged.locator(".mailbar a", has_text="받은 메일").click()
    kept("끝", "처음")
    more.click()
    expect(day).to_have_value("2026-12-28")
    day.fill("2027-01-04")
    apply.click()
    expect(chips(tagged).first).to_have_text("보고일 2027/1/4(월) · 12/31(목) 17:00 ~ 1/4(월) 17:00×")
    tagged.get_by_role("button", name="보고일 2027/1/4").click()
    expect(titles(tagged)).to_have_text(["뒤", "끝", "처음", "앞", "견적 요청"])
    assert conditions(tagged) == {"tags": "1"}
    tagged.visit("mail?period=report&day=2028-03-02&tags=1")
    expect(alert).to_contain_text("2028년의 공휴일을 몰라")
    expect(tagged.locator(".results button")).to_have_text(["모두 보기"])
    more.click()
    day.fill("2026-12-29")
    apply.click()
    expect(titles(tagged)).to_have_text(["뒤"])
    assert conditions(tagged) == {"tags": "1", "period": "report", "day": "2026-12-29"}


def test_sent(tagged, db):  # noqa: F811
    """보낸 메일로 옮기면 받은 메일에만 쓰는 조건은 빠지고 나머지는 남는다. 돌아와도 빠진 것은 살아나지 않는다."""
    letter(db, "보낸 문의", sent=True)
    tagged.visit("mail?q=문의&receipt=direct&replied=no")
    expect(chips(tagged)).to_have_text(["직접 수신×", "회신 미확인×"])
    tagged.locator(".mailbar a", has_text="보낸 메일").click()
    expect(titles(tagged)).to_have_text(["보낸 문의"])
    expect(tagged.locator(".search input")).to_have_value("문의")
    tagged.locator(".more").click()
    expect(tagged.locator("#filterDialog legend")).to_have_text(["기간", "태그"])
    tagged.keyboard.press("Escape")
    tagged.locator(".mailbar a", has_text="받은 메일").click()
    expect(items(tagged)).to_have_count(3)
    assert conditions(tagged) == {"q": "문의"}
    expect(chips(tagged)).to_have_count(0)


@pytest.mark.parametrize("mark", ["?", "%3F"])
def test_question_mark(tagged, db, mark):  # noqa: F811
    """찾는 말에 물음표가 있어도 뒤의 조건이 남는다. 그대로 쓴 주소와 %3F로 쓴 주소가 같고, 다른 목록도 같다."""
    for title, tag in (("견적? A", 3), ("견적? B", 3), ("견적? C", 1), ("견적 D", 3), ("왜?? #1 견적?", 3)):
        change_mail_tag(db, {"action": "add", "mail": letter(db, title), "tag": tag})
    db.execute("UPDATE mail SET reply_to=(SELECT id FROM mail WHERE title='견적? B') WHERE id=%s", (letter(db, "답장", sent=True),))
    search_box, wanted = tagged.locator(".search input"), {"q": "견적?", "tags": "3", "replied": "no"}

    def kept(words, found):
        expect(titles(tagged)).to_have_text(found)
        expect(search_box).to_have_value(words)
        expect(chips(tagged)).to_have_text(["회신 미확인×", "#납기문의×"])
        assert conditions(tagged) == {**wanted, "q": words}

    tagged.visit(f"mail?q=견적{mark}&tags=3&replied=no")
    kept("견적?", ["왜?? #1 견적?", "견적? A"])
    tagged.reload()
    kept("견적?", ["왜?? #1 견적?", "견적? A"])
    items(tagged).last.click()
    expect(tagged.locator(".detail h2")).to_have_text("견적? A")
    kept("견적?", ["왜?? #1 견적?", "견적? A"])
    tagged.go_back()
    expect(tagged.locator(".detail")).to_have_text("메일을 선택하세요.")
    kept("견적?", ["왜?? #1 견적?", "견적? A"])
    # 물음표가 여럿이거나 끝에 있고 '#'이 든 말도 같다.
    tagged.visit(f"mail?q=왜{mark}{mark} %231 견적{mark}&tags=3&replied=no")
    kept("왜?? #1 견적?", ["왜?? #1 견적?"])
    search_box.fill("#1 견적??")
    expect(tagged.locator(".results")).to_have_text("고른 조건에 맞는 메일이 없습니다.")
    tagged.reload()
    kept("#1 견적??", [])
    search_box.fill("견적?")
    tagged.get_by_role("button", name="회신 미확인 조건 빼기").click()
    expect(titles(tagged)).to_have_text(["왜?? #1 견적?", "견적? B", "견적? A"])
    assert conditions(tagged) == {"q": "견적?", "tags": "3"}

    # 발주 1에 이은 메일의 제목으로 찾는다. 모델은 대기 하나다.
    db.execute("UPDATE mail SET title='견적? 요청' WHERE id=1")
    for state, count in (("대기", 1), ("취소", 0)):
        tagged.visit(f"orders?q=견적{mark}&state={state}")
        for again in (False, True):
            if again:
                tagged.reload()
            expect(search_box).to_have_value("견적?")
            expect(tagged.locator(f'.filter[value="{state}"]')).to_have_attribute("aria-pressed", "true")
            expect(tagged.locator(".results td.name")).to_have_count(count)


def test_not_answered(tagged, db):  # noqa: F811
    """해석할 수 없는 조건은 까닭과 [모두 보기]만, 연결이나 서버의 문제는 까닭과 [다시 시도]를 보인다. 메일이나 0통으로 보이지 않는다."""
    results, alert = tagged.locator(".results"), tagged.locator(".results [role=alert]")
    for wrong, reason in (("period=week", "week"), ("tags=99", "없는 태그"), ("from=2028-01-03", "종료일"), ("color=1", "color")):
        tagged.visit("mail?" + wrong)
        expect(alert).to_contain_text(reason)
        expect(results.locator("button")).to_have_text(["모두 보기"])
        expect(tagged.locator(".more")).to_be_disabled()
        expect(items(tagged)).to_have_count(0)
        expect(tagged.locator(".total [role=status]")).to_be_empty()
    results.locator("button").click()
    expect(items(tagged)).to_have_count(3)
    assert conditions(tagged) == {}
    answers = [lambda route: route.abort(), lambda route: route.fulfill(status=503, json={"message": "근무일을 확인할 수 없습니다."})]
    tagged.route("**/search?**", lambda route: answers.pop(0)(route) if answers else route.fallback())
    tagged.locator('.filter[value="미등록"]').click()
    expect(alert).to_have_text("연결하지 못해 조건에 맞는 메일을 찾지 못했습니다.")
    expect(items(tagged)).to_have_count(0)
    results.locator("button").click()
    expect(alert).to_have_text("근무일을 확인할 수 없습니다.")
    expect(tagged.locator(".total [role=status]")).to_be_empty()
    results.locator("button").click()
    expect(items(tagged)).to_have_count(2)
    expect(tagged.locator(".search input")).to_be_focused()


def test_late_answer(desk):  # noqa: F811
    """치는 동안은 묻지 않고, 앞의 목록을 두고 기다린다. 늦게 온 옛 답은 버린다. 적던 글자와 커서는 그대로다."""
    asked = []
    desk.on("request", lambda request: asked.append(request.url) if "/search?" in request.url else None)
    desk.visit("mail")
    expect(items(desk)).to_have_count(3)
    held, search_box = hold(desk, "**/search?**", "GET"), desk.locator(".search input")
    search_box.focus()
    desk.keyboard.type("바깥", delay=20)
    desk.wait_for_function("document.querySelector('.results').getAttribute('aria-busy')==='true'")
    expect(items(desk)).to_have_count(3)
    desk.wait_for_timeout(300)
    assert len(asked) == len(held) == 1
    desk.keyboard.press("Home")
    desk.keyboard.type("없는 ")
    expect(desk.locator(".results")).to_have_text("'없는 바깥'이 든 메일이 없습니다.")
    held[0].continue_()
    desk.wait_for_timeout(200)
    settle(desk)
    expect(items(desk)).to_have_count(0)
    assert search_box.evaluate("el => [el.value, el.selectionStart]") == ["없는 바깥", 3] and len(asked) == 2
    assert desk.locator(".results").get_attribute("aria-busy") is None


def test_ask_again(tagged, db):  # noqa: F811
    """태그를 떼거나 새 메일이 오면 조건을 다시 묻고 목록만 바꾼다. 읽던 메일과 고른 고객사, 고르던 조건 창이 남는다."""
    change_mail_tag(db, {"action": "add", "mail": 2, "tag": 1})
    tagged.visit("mail/2?tags=1")
    expect(titles(tagged)).to_have_text(["<새> 문의", "견적 요청"])
    tagged.locator("#customer").select_option("2")
    tagged.get_by_role("button", name="발주요청 태그 떼기").click()
    expect(titles(tagged)).to_have_text(["견적 요청"])
    expect(tagged.locator(".detail h2")).to_have_text("<새> 문의")
    expect(tagged.locator("#customer")).to_have_value("2")
    # 목록을 읽은 뒤에 온 메일이 답에 있으면 메일을 새로 읽고 보인다.
    new = letter(db, "새로 온 메일")
    change_mail_tag(db, {"action": "add", "mail": new, "tag": 1})
    tagged.locator(".search input").fill("발주요청")
    expect(titles(tagged)).to_have_text(["새로 온 메일", "견적 요청"])
    expect(tagged.locator("#customer")).to_have_value("2")

    tagged.visit("mail?tags=1")
    tagged.locator(".more").click()
    window = tagged.locator("#filterDialog")
    window.get_by_role("button", name="납기문의 제외").click()
    listen(tagged)
    other = new_tab(tagged)
    other.goto(f"{tagged.base}/#mail")
    change_mail_tag(db, {"action": "remove", "mail": new, "tag": 1})
    other.evaluate("new BroadcastChannel('mail:'+new URL('./',location.href).pathname).postMessage('refresh')")
    heard(tagged)
    expect(titles(tagged)).to_have_text(["견적 요청"])
    expect(window.get_by_role("button", name="납기문의 제외")).to_have_attribute("aria-pressed", "true")
    window.get_by_role("button", name="적용").click()
    expect(tagged.locator(".results")).to_have_text("고른 조건에 맞는 메일이 없습니다.")


def test_pages(tagged, db):  # noqa: F811
    """50통씩 나누어 보인다. 다시 그려도 보던 쪽이고 조건을 바꾸면 첫 쪽이다. 메일의 주소로 열면 그 메일이 있는 쪽이다."""
    db.execute("INSERT INTO mail(sender,title) SELECT '담당자','문의 '||n FROM generate_series(1,130) n")
    span, step = tagged.locator(".pages small"), tagged.locator(".pages button")
    tagged.visit("mail")
    expect(span).to_have_text("1–50 / 133통")
    expect(step.first).to_be_disabled()
    step.last.click()
    step.last.click()
    expect(span).to_have_text("101–133 / 133통")
    expect(items(tagged)).to_have_count(33)
    expect(step.first).to_be_focused()
    items(tagged).last.click()
    expect(tagged.locator(".detail h2")).to_have_text("견적 요청")
    expect(span).to_have_text("101–133 / 133통")
    tagged.get_by_role("button", name="옛 분류 태그 떼기").click()
    expect(tagged.locator(".active .tag")).to_have_count(2)
    expect(span).to_have_text("101–133 / 133통")
    tagged.locator('.filter[value="미등록"]').click()
    expect(span).to_have_text("1–50 / 132통")
    tagged.visit("mail/2?q=문의")
    expect(tagged.locator(".active")).to_contain_text("<새> 문의")
    expect(span).to_have_text("101–133 / 133통")
    tagged.locator(".search input").fill("문의 13")
    expect(items(tagged)).to_have_count(3)
    expect(tagged.locator(".pages")).to_be_hidden()


def test_width(tagged, today, db):  # noqa: F811
    """긴 태그를 여럿 골라도 1024, 1366, 1920에서 옆으로 밀리지 않고 목록이 보이며, 창의 [적용]도 보인다."""
    many = [add_tag(db, {"name": f"{'가나다라마바사아자차' * 3}"[:-1] + str(n), "description": "긴 설명 " * 40}) for n in range(9)]
    for tag in many:
        change_mail_tag(db, {"action": "add", "mail": 2, "tag": tag})
    db.execute("UPDATE mail SET received_at=%s WHERE id=2", (NOW,))
    for width in (1024, 1366, 1920):
        tagged.set_viewport_size({"width": width, "height": 700})
        tagged.visit("mail/2?q=문의&period=report&day=2026-12-22&receipt=direct&replied=no&tags=" + ",".join(map(str, many)))
        expect(chips(tagged)).to_have_count(12)
        over = """() => [document.documentElement, ...document.querySelectorAll('.mailbox section, .search, .chips, .chips .tag, .total, dialog[open], dialog[open] *')]
            .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1).map(el => el.className || el.tagName)"""
        assert tagged.evaluate(over) == [], width
        bar, first, listed = (tagged.locator(name).first.bounding_box() for name in (".search", ".results .item", ".mailbox section"))
        assert first["y"] >= bar["y"] + bar["height"] - 1 and listed["y"] + listed["height"] - first["y"] > 250
        tagged.locator(".more").click()
        expect(tagged.locator("#filterDialog [type=submit]")).to_be_in_viewport(ratio=1)
        assert tagged.evaluate(over) == [], width


def linked(page, title, text, waiting, done):  # noqa: F811
    """그 메일의 줄에 업무 번호(text)가 있고, 미등록과 등록 완료의 수가 맞다."""
    expect(items(page).filter(has_text=title)).to_contain_text(text)
    for state, count in (("미등록", waiting), ("등록 완료", done)):
        expect(page.locator(f'.filter[value="{state}"]')).to_have_text(f"{state} {count}")


def state(page, name):  # noqa: F811
    page.locator(f'.filter[value="{name}"]').click()


def clear(page):  # noqa: F811
    page.locator(".search .all").click()
    expect(items(page)).to_have_count(3)


def number(db):
    return db.execute("SELECT number FROM quote WHERE id=1").fetchone()[0]


def test_linked_elsewhere(tagged, db):  # noqa: F811
    """열어 둔 메일함의 메일을 다른 곳에서 견적에 이으면, 새로고침하지 않아도 조건을 켜고 끌 때 번호와 수가 새것이다."""
    tagged.visit("mail")
    linked(tagged, "<새> 문의", "—", 2, 1)
    link_mail(db, {"estimate": 1, "mail": 2, "action": "link"})
    state(tagged, "등록 완료")
    linked(tagged, "<새> 문의", number(db), 1, 2)
    expect(items(tagged)).to_have_count(2)
    clear(tagged)
    linked(tagged, "<새> 문의", number(db), 1, 2)


def test_unlinked_elsewhere(tagged, db):  # noqa: F811
    """다른 곳에서 연결을 빼면 목록과 열어 둔 상세에서 번호가 함께 사라진다."""
    link_mail(db, {"estimate": 1, "mail": 2, "action": "link"})
    tagged.visit("mail/2")
    works = tagged.locator(".linkedEstimates")
    expect(works).to_contain_text(number(db))
    linked(tagged, "<새> 문의", number(db), 1, 2)
    db.execute("DELETE FROM quote_mail WHERE mid=2")
    state(tagged, "미등록")
    linked(tagged, "<새> 문의", "—", 2, 1)
    expect(works).to_contain_text("아직 없습니다.")
    clear(tagged)
    linked(tagged, "<새> 문의", "—", 2, 1)


def test_linked_while_chosen(tagged, db):  # noqa: F811
    """조건을 켜 둔 동안 연결이 바뀌었으면 조건을 풀 때 새로 읽는다. 확인하지 못하면 가진 목록을 그대로 두고 알리지 않는다."""
    tagged.visit("mail?state=미등록")
    linked(tagged, "바깥 문의", "—", 2, 1)
    link_mail(db, {"estimate": 1, "mail": 3, "action": "link"})
    clear(tagged)
    linked(tagged, "바깥 문의", number(db), 1, 2)
    state(tagged, "등록 완료")
    expect(items(tagged)).to_have_count(2)
    db.execute("DELETE FROM quote_mail WHERE mid=3")
    tagged.route("**/messages/staff/search?*", lambda route: route.abort())
    with tagged.expect_event("requestfailed"):
        clear(tagged)
    settle(tagged)
    linked(tagged, "바깥 문의", number(db), 1, 2)
    expect(tagged.locator(".results [role=alert]")).to_have_count(0)


def test_linked_again(tagged, db):  # noqa: F811
    """이미 등록 완료인 메일에 업무가 하나 더 이어지면 수는 같고 목록과 상세의 번호가 는다."""
    tagged.visit("mail/1")
    linked(tagged, "견적 요청", number(db), 2, 1)
    with db.transaction():
        order = create_order(db, new_order(model("보드")))
        link_mail(db, {"order": order, "mail": 1, "action": "link"})
    added = db.execute("SELECT number FROM sales_order WHERE id=%s", (order,)).fetchone()[0]
    state(tagged, "등록 완료")
    linked(tagged, "견적 요청", added, 2, 1)
    expect(tagged.locator(".linkedOrders")).to_contain_text(added)


def test_linked_while_writing(tagged, db):  # noqa: F811
    """고른 거래 고객사와 초점, 적던 답장은 남고 연결된 업무만 새것이 된다. 고른 것이 없으면 등록하는 칸도 새것이고, 읽던 자리는 그대로다."""
    long = letter(db, "긴 글", body="줄\n" * 200)
    tagged.visit("mail/2")
    customer, works = tagged.locator("#customer"), tagged.locator(".linkedEstimates")
    customer.select_option("1")
    customer.focus()
    link_mail(db, {"estimate": 1, "mail": 2, "action": "link"})
    # 단추로 초점을 옮기지 않고 조건만 바꾼다.
    tagged.locator('.filter[value="등록 완료"]').dispatch_event("click")
    expect(works).to_contain_text(number(db))
    expect(customer).to_have_value("1")
    expect(customer).to_be_focused()

    tagged.visit(f"mail/{long}")
    expect(customer).to_be_visible()
    detail = tagged.locator(".mailbox .detail")
    top = detail.evaluate("el=>el.scrollTop=300")
    link_mail(db, {"order": 1, "mail": long, "action": "link"})
    state(tagged, "등록 완료")
    expect(tagged.locator(".linkedOrders")).to_have_count(1)
    expect(customer).to_have_count(0)
    assert detail.evaluate("el=>el.scrollTop") == top == 300

    tagged.visit("reply/1")
    tagged.locator(".draft [name=body]").fill("적던 답장")
    link_mail(db, {"estimate": 1, "mail": 3, "action": "link"})
    state(tagged, "등록 완료")
    expect(items(tagged).filter(has_text="바깥 문의")).to_contain_text(number(db))
    expect(tagged.locator(".draft [name=body]")).to_have_value("적던 답장")


def opened(page, mid):  # noqa: F811
    """메일함에서 그 메일을 연다. 메일과 업무를 새로 읽는다."""
    page.evaluate("mid => {location.hash = 'mail/' + mid}", mid)


def test_linked_between_answers(tagged, db):  # noqa: F811
    """메일의 답과 업무의 답 사이에 연결이 바뀌면 둘을 다시 읽어 목록과 상세가 같은 연결을 보인다. 어느 답이 늦어도 같다."""
    works = tagged.locator(".linkedEstimates")
    tagged.visit("mail")
    held = hold(tagged, "**/messages/staff/overview", "GET")
    with tagged.expect_response("**/products"):
        opened(tagged, 2)
    wait_for(tagged, held)
    link_mail(db, {"estimate": 1, "mail": 2, "action": "link"})
    held[0].continue_()
    expect(works).to_contain_text(number(db))
    linked(tagged, "<새> 문의", number(db), 1, 2)

    tagged.unroute_all()
    tagged.visit("mail")
    held = hold(tagged, "**/products", "GET")
    with tagged.expect_response("**/messages/staff/overview"):
        opened(tagged, 2)
    wait_for(tagged, held)
    db.execute("DELETE FROM quote_mail WHERE mid=2")
    held[0].continue_()
    expect(works).to_contain_text("아직 없습니다.")
    linked(tagged, "<새> 문의", "—", 2, 1)


def test_linked_every_time(tagged, db):  # noqa: F811
    """읽을 때마다 연결이 바뀌면 세 번에서 멈춘다. 어긋난 것을 알고 있으므로 조건을 고르면 새로 읽어 맞춘다."""
    works, pair, times = tagged.locator(".linkedEstimates"), {}, []
    tagged.visit("mail")

    def between(route):
        """메일의 답을 받은 뒤 연결을 바꾸고 업무를 읽게 한다."""
        pair[route.request.url.rpartition("/")[2]] = route
        if len(pair) < 2:
            return
        overview, products = pair.pop("overview"), pair.pop("products")
        answer = overview.fetch()
        times.append(answer)
        if len(times) % 2:
            link_mail(db, {"estimate": 1, "mail": 2, "action": "link"})
        else:
            db.execute("DELETE FROM quote_mail WHERE mid=2")
        products.fulfill(response=products.fetch())
        overview.fulfill(response=answer)

    tagged.route("**/products", between)
    tagged.route("**/messages/staff/overview", between)
    opened(tagged, 2)
    expect(works).to_contain_text(number(db))
    linked(tagged, "<새> 문의", "—", 2, 1)
    assert len(times) == 3
    tagged.unroute_all()
    state(tagged, "등록 완료")
    linked(tagged, "<새> 문의", number(db), 1, 2)
    clear(tagged)
    linked(tagged, "<새> 문의", number(db), 1, 2)
    expect(works).to_contain_text(number(db))


def test_nothing_changed(tagged):  # noqa: F811
    """연결이 그대로면 조건을 켜고 꺼도 조회만 하고 자료를 새로 읽지 않는다."""
    tagged.visit("mail")
    asked = []
    tagged.on("request", lambda request: asked.append(request.url.rpartition("/")[2].split("?")[0]))
    state(tagged, "등록 완료")
    expect(items(tagged)).to_have_count(1)
    with tagged.expect_response("**/messages/staff/search?box=mail"):
        clear(tagged)
    settle(tagged)
    assert asked == ["search", "search"]


def test_find_by_tag(tagged, db):  # noqa: F811
    """견적서에 메일을 이을 때도 태그 이름으로 찾는다. 다시 읽기가 늦게 끝나도 태그 창에서 옮긴 초점이 남는다."""
    change_mail_tag(db, {"action": "add", "mail": 3, "tag": 3})
    tagged.visit("quote/1")
    tagged.get_by_role("button", name="메일 찾기").click()
    tagged.locator("#finder [name=words]").fill("#납기문의")
    expect(tagged.locator("#finder .hit")).to_have_count(1)
    expect(tagged.locator("#finder .hit")).to_contain_text("바깥 문의")

    tagged.visit("mail/2")
    held = hold(tagged, "**/overview", "GET")
    tagged.locator(".addTag").click()
    tagged.get_by_role("button", name="발주요청 태그 붙이기").click()
    expect(tagged.locator("#finder .hit em")).to_have_text("붙음")
    following = tagged.get_by_role("button", name="납기문의 태그 붙이기")
    following.focus()
    with tagged.expect_response("**/overview"):
        held[0].continue_()
    settle(tagged)
    expect(following).to_be_focused()
