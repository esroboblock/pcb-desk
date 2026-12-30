"""직원 메일함에서 조건을 골라 보는 화면: 조건 단추와 작은 창, 주소, 쪽 넘기기, 거절과 연결 실패, 다시 묻기, 태그 창의 초점."""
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


def chosen(page):  # noqa: F811
    """조건 줄에서 값을 고른 단추. 글이 고른 값이다."""
    return page.locator(".condition.on")


def condition(page, name):  # noqa: F811
    return page.locator(f'.condition[value="{name}"]')


def panel(page):  # noqa: F811
    """조건 단추 아래에 뜨는 작은 창."""
    return page.locator("#conditionPanel")


def choose(page, name, option):  # noqa: F811
    condition(page, name).click()
    panel(page).get_by_role("button", name=option, exact=True).click()


def conditions(page):  # noqa: F811
    """주소에 남은 조건."""
    return {name: value for name, (value,) in parse_qs(page.url.partition("?")[2]).items()}


def titles(page):  # noqa: F811
    return page.locator(".results .headline b")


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
    # 조건이 없으면 서버에 묻지 않고 다 보인다. 물었을 때와 같은 메일이 보인다.
    asked = []
    tagged.on("request", lambda request: asked.append(request.url))
    tagged.visit("mail")
    whole = search(db, {"direction": "received"}, addresses=[], now=NOW)
    expect(items(tagged)).to_have_count(len(whole["ids"]))
    assert set(items(tagged).evaluate_all("rows => rows.map(row => row.hash)")) == {f"#mail/{mid}" for mid in whole["ids"]}
    expect(tagged.locator(".filter b")).to_have_text([str(len(whole["ids"])), *(str(count) for count in whole["counts"].values())])
    assert not [url for url in asked if "/search?" in url]


def test_choose(tagged, today, db):  # noqa: F811
    """키보드로 작은 창에서 고른다. 고른 것은 단추와 주소에 남고 새로고침, 메일 열기, 뒤로 가기에도 그대로다. 적용하지 않고 닫으면 바뀌지 않는다."""
    for title, tags in (("A", (1, 3)), ("B", (1,)), ("C", (1, 2)), ("D", ())):
        mid = letter(db, title, received_at=NOW - timedelta(hours=1))
        for tag in tags:
            db.execute("INSERT INTO mail_tag(mail_id,tag_id) VALUES (%s,%s)", (mid, tag))
    letter(db, "E", received_at=NOW - timedelta(days=1), sender="다른 사람")
    tagged.visit("mail")
    period, tag, window = condition(tagged, "period"), condition(tagged, "tags"), panel(tagged)
    apply = window.get_by_role("button", name="적용")
    period.focus()
    tagged.keyboard.press("Enter")
    expect(period).to_have_attribute("aria-expanded", "true")
    expect(window.get_by_role("button", name="전체")).to_be_focused()
    tagged.keyboard.press("ArrowDown")
    tagged.keyboard.press("ArrowDown")
    tagged.keyboard.press("Enter")
    expect(window).to_be_hidden()
    expect(period).to_be_focused()
    expect(period).to_have_attribute("aria-label", "기간: 보고 업무일")
    expect(items(tagged)).to_have_count(4)
    tagged.keyboard.press("Tab")
    tagged.keyboard.press("Enter")
    # 사용하지 않는 태그도 붙은 메일이 있으면 고를 수 있다.
    expect(window.locator(".hit b")).to_have_text(["#납기문의", "#발주요청", "#옛 분류 · 사용 안 함"])
    expect(window.get_by_label("태그 찾기")).to_be_focused()
    tagged.keyboard.type("발주")
    expect(window.locator(".hit:visible")).to_have_count(1)
    tagged.keyboard.press("Enter")
    for name in ("발주요청 포함", "납기문의 포함", "옛 분류 제외"):
        window.get_by_label("태그 찾기").fill("")
        window.get_by_role("button", name=name).focus()
        tagged.keyboard.press("Space")
    window.get_by_label("하나 이상 포함").focus()
    tagged.keyboard.press("Space")
    assert conditions(tagged) == {"period": "report"}
    apply.focus()
    tagged.keyboard.press("Enter")
    expect(titles(tagged)).to_have_text(["B", "A"])
    expect(tag).to_be_focused()
    expect(chosen(tagged)).to_have_text(["보고 업무일", "#발주요청 외 2"])
    expect(tag).to_have_attribute("aria-label", "태그: 하나 이상 #발주요청, #납기문의 · 제외 #옛 분류")
    expect(tagged.locator(".total [role=status]")).to_have_text("8통 가운데 2통 · 12/21(월) 17:00 ~ 12/22(화) 17:00")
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

    # 창에는 지금 조건이 골라져 있다. 태그 없음을 고르면 포함과 제외가 풀리고, 그냥 닫으면 아무것도 바뀌지 않는다.
    tag.click()
    expect(window.locator("[aria-pressed=true]")).to_have_count(3)
    window.get_by_label("태그 없음").check()
    expect(window.locator("[aria-pressed=true]")).to_have_count(0)
    tagged.keyboard.press("Escape")
    expect(tag).to_be_focused()
    assert conditions(tagged) == wanted
    tag.click()
    window.get_by_role("button", name="발주요청 포함").click()
    apply.click()
    expect(titles(tagged)).to_have_text(["A"])
    assert conditions(tagged) == {"period": "report", "tags": "3", "without": "2"}
    tag.click()
    window.get_by_label("태그 없음").check()
    apply.click()
    expect(titles(tagged)).to_have_text(["D"])
    choose(tagged, "period", "직접 지정")
    apply.click()
    expect(window).to_be_visible()
    window.get_by_label("시작일").fill("2026-12-21")
    window.get_by_label("종료일").fill("2026-12-22")
    apply.click()
    expect(titles(tagged)).to_have_text(["D", "E"])
    expect(chosen(tagged)).to_have_text(["12/21 ~ 12/22", "태그 없음"])
    # 시각을 모르는 옛 메일은 기간을 고르면 빠진다. 메일 2에는 태그가 없다.
    expect(tagged.locator(".total [role=status]")).to_have_text("8통 가운데 2통 · 날짜가 없는 메일 1통은 빠졌습니다.")
    tagged.locator(".search .all").click()
    expect(items(tagged)).to_have_count(8)
    expect(chosen(tagged)).to_have_count(0)
    expect(tagged.locator(".search .all")).to_be_disabled()
    assert conditions(tagged) == {} and tagged.locator(".search input").evaluate("el => el === document.activeElement")


def test_each_condition(tagged, today, db):  # noqa: F811
    """값이 정해진 조건은 고르면 바로 찾고 새로고침해도 같다. 전체를 고르면 그 조건만 빠진다. 목록 머리의 등록 여부와도 함께 바뀐다."""
    letter(db, "오늘 온 참조", received_at=NOW, recipients=["other@example.test"], cc=["desk@example.test"])
    db.execute("UPDATE mail SET reply_to=2 WHERE id=%s", (letter(db, "답장", sent=True),))
    tagged.visit("mail?q=문의")
    for name, option, wanted in (("period", "오늘", {"period": "today"}), ("receipt", "직접 수신", {"receipt": "direct"}), ("receipt", "참조로만 수신", {"receipt": "cc"}),
                                 ("state", "미등록", {"state": "미등록"}), ("state", "등록 완료", {"state": "등록 완료"}), ("replied", "회신 확인", {"replied": "yes"}), ("replied", "회신 미확인", {"replied": "no"})):
        choose(tagged, name, option)
        expect(condition(tagged, name)).to_have_text(option)
        expect(condition(tagged, name)).to_be_focused()
        expect(tagged.locator(".results")).not_to_have_attribute("aria-busy", "true")
        assert conditions(tagged) == {"q": "문의", **wanted}
        found = titles(tagged).all_text_contents()
        expect(tagged.locator(".filter[aria-pressed=true]")).to_have_text(f"{option if name == 'state' else '전체'} {len(found)}")
        tagged.reload()
        expect(titles(tagged)).to_have_text(found)
        expect(chosen(tagged)).to_have_text([option])
        choose(tagged, name, "전체")
        expect(chosen(tagged)).to_have_count(0)
        assert conditions(tagged) == {"q": "문의"}
    tagged.locator('.filter[value="등록 완료"]').click()
    expect(condition(tagged, "state")).to_have_text("등록 완료")


def test_rows(tagged, db):  # noqa: F811
    """한 줄에 고객사(없으면 이름, 주소)와 제목, 시각, 태그, 업무 번호가 있다. 안 읽은 메일은 점과 굵은 글자로 구분하고 읽으면 사라진다."""
    tagged.clock.set_fixed_time("2026-12-22T00:00:00Z")
    db.execute("UPDATE mail SET received_at='2026-12-22 08:05+09' WHERE id=1")
    db.execute("UPDATE mail SET received_at='2026-12-21 23:59+09' WHERE id=2")
    letter(db, "작년", sender="작년 담당", received_at=datetime(2025, 12, 28, 9, tzinfo=KST), files=[("도면.txt", b"a")])
    letter(db, "주소뿐", sender="", received_at=datetime(2026, 1, 3, 9, 7, tzinfo=KST))
    db.execute("INSERT INTO mail(sender,title,time) VALUES ('옛 담당','시각 모름','어제')")
    letter(db, "보낸 하나", sent=True, recipients=["a@example.test", "b@example.test", "c@example.test"])
    letter(db, "보낸 둘", sent=True, recipients=["a@example.test"])
    tagged.visit("mail")
    row = lambda title: items(tagged).filter(has=tagged.get_by_text(title, exact=True))  # noqa: E731
    for title, who, time in (("견적 요청", "테스트 전자", "08:05"), ("<새> 문의", "테스트 전자", "12.21 23:59"), ("작년", "작년 담당", "2025.12.28"),
                             ("주소뿐", "visitor@example.test", "01.03 09:07"), ("시각 모름", "옛 담당", "어제")):
        expect(row(title).locator(".who")).to_have_text(who)
        expect(row(title).locator("time")).to_have_text(time)
    expect(row("<새> 문의").locator("time")).to_have_attribute("title", "2026-12-21 23:59:00")
    expect(row("<새> 문의").locator(".who")).to_have_attribute("title", "테스트 전자 · 둘째 담당")
    expect(row("작년").get_by_label("첨부")).to_have_count(1)
    expect(row("주소뿐").get_by_label("첨부")).to_have_count(0)
    weight = "el => getComputedStyle(el).fontWeight"
    expect(row("작년").get_by_text("안 읽음")).to_have_count(1)
    assert [row("작년").locator(part).evaluate(weight) for part in (".who", ".headline b")] == ["700", "700"]
    row("작년").click()
    expect(row("작년").get_by_text("안 읽음")).to_have_count(0)
    assert [row("작년").locator(part).evaluate(weight) for part in (".who", ".headline b")] == ["400", "400"]
    tagged.locator(".mailbar a", has_text="보낸 메일").click()
    expect(tagged.locator(".results .who")).to_have_text(["a@example.test", "a@example.test 외 2"])
    expect(tagged.locator(".results .who").last).to_have_attribute("title", "a@example.test, b@example.test, c@example.test")
    expect(tagged.locator(".results").get_by_text("안 읽음")).to_have_count(0)


def test_order(tagged, db):  # noqa: F811
    """시각순으로 보이고, 시각이 같거나 없으면 번호순이다. 고른 정렬은 새로고침과 초기화, 다른 메일함에도 남고 주소에는 없다."""
    for title, hours in (("늦게", 0), ("일찍", 5), ("같은 앞", 2), ("같은 뒤", 2)):
        letter(db, title, received_at=NOW - timedelta(hours=hours))
    newest = ["바깥 문의", "늦게", "같은 뒤", "같은 앞", "일찍", "<새> 문의", "견적 요청"]
    db.execute("UPDATE mail SET received_at=%s WHERE id=3", (NOW + timedelta(hours=1),))
    tagged.visit("mail")
    order = tagged.get_by_label("정렬")
    expect(titles(tagged)).to_have_text(newest)
    order.select_option("오래된순")
    expect(titles(tagged)).to_have_text(newest[::-1])
    assert conditions(tagged) == {}
    tagged.locator(".search input").fill("같은")
    expect(titles(tagged)).to_have_text(["같은 앞", "같은 뒤"])
    tagged.locator(".search .all").click()
    tagged.reload()
    expect(titles(tagged)).to_have_text(newest[::-1])
    tagged.visit("sent")
    tagged.visit("mail")
    expect(order).to_have_value("oldest")
    order.select_option("최신순")
    expect(titles(tagged)).to_have_text(newest)
    # 저장된 값을 읽을 수 없으면 최신순이다.
    tagged.evaluate("localStorage.setItem('desk.mail.order','없는 차례')")
    tagged.reload()
    expect(titles(tagged)).to_have_text(newest)


def test_panel(tagged):  # noqa: F811
    """작은 창은 단추 아래에 화면 안으로 뜬다. 단추를 다시 누르거나 바깥을 누르면 닫히고, 같은 목록을 다시 그려도 열려 있고 다른 화면으로 가면 닫힌다."""
    tagged.set_viewport_size({"width": 1024, "height": 700})
    tagged.visit("mail")
    window = panel(tagged)
    for name in ("replied", "tags", "period"):
        condition(tagged, name).click()
        expect(window).to_have_attribute("aria-label", {"replied": "회신 여부", "tags": "태그", "period": "기간"}[name])
        expect(window).to_be_in_viewport(ratio=1)
        assert window.bounding_box()["y"] >= condition(tagged, name).bounding_box()["y"] + condition(tagged, name).bounding_box()["height"]
        expect(tagged.locator('.condition[aria-expanded="true"]')).to_have_count(1)
    condition(tagged, "period").click()
    expect(window).to_be_hidden()
    condition(tagged, "tags").click()
    window.get_by_role("button", name="발주요청 포함").click()
    tagged.evaluate("window.onhashchange()")
    settle(tagged)
    expect(window.get_by_role("button", name="발주요청 포함")).to_have_attribute("aria-pressed", "true")
    tagged.locator(".mailbar time").click()
    expect(window).to_be_hidden()
    expect(condition(tagged, "tags")).to_be_focused()
    expect(condition(tagged, "tags")).to_have_attribute("aria-expanded", "false")
    condition(tagged, "tags").click()
    tagged.evaluate("location.hash = 'tags'")
    expect(tagged.locator(".tagTable")).to_be_visible()
    expect(window).to_be_hidden()


def test_search_now(tagged):  # noqa: F811
    """[검색]이나 Enter를 누르면 치는 동안 기다리던 것을 두고 바로 한 번만 찾는다."""
    asked = []
    tagged.on("request", lambda request: asked.append(request.url) if "/search?q=" in request.url else None)
    tagged.visit("mail")
    for press in (lambda: tagged.keyboard.press("Enter"), lambda: tagged.get_by_role("button", name="검색", exact=True).click()):
        asked.clear()
        tagged.locator(".search input").fill("")
        tagged.locator(".search input").fill("바깥")
        press()
        expect(titles(tagged)).to_have_text(["바깥 문의"])
        tagged.wait_for_timeout(300)
        assert len(asked) == 1


def test_report_day(tagged, db, monkeypatch):  # noqa: F811
    """지난 보고일을 골라 그 보고의 메일을 다시 본다. 쉬는 날이나 공휴일을 모르는 해를 고르면 다른 조건을 둔 채 보고일만 고친다."""
    monkeypatch.setattr(workdays, "now", lambda: datetime(2026, 12, 29, 9, tzinfo=KST))
    tagged.clock.set_fixed_time("2026-12-29T00:00:00Z")
    second = timedelta(seconds=1)
    for title, moment in (("앞", datetime(2026, 12, 24, 17, tzinfo=KST) - second), ("처음", datetime(2026, 12, 24, 17, tzinfo=KST)),
                          ("끝", datetime(2026, 12, 28, 17, tzinfo=KST) - second), ("뒤", datetime(2026, 12, 28, 17, tzinfo=KST))):
        for mid in (letter(db, title, received_at=moment), letter(db, "보낸 " + title, sent=True, sent_at=moment, received_at=None)):
            change_mail_tag(db, {"action": "add", "mail": mid, "tag": 1})
    period, window, alert = condition(tagged, "period"), panel(tagged), tagged.locator(".results [role=alert]")
    day, apply = window.get_by_label("보고일", exact=True), window.get_by_role("button", name="적용")
    tagged.visit("mail?tags=1")
    period.click()
    expect(day).to_be_hidden()
    window.get_by_role("button", name="보고일 지정").click()
    expect(day).to_be_focused()
    expect(window.get_by_label("시작일")).to_be_hidden()
    apply.click()
    expect(window).to_be_visible()
    day.fill("2026-12-25")
    apply.click()
    expect(alert).to_have_text("쉬는 날은 보고일로 고를 수 없습니다: 2026-12-25(금). 다음 근무일은 2026-12-28(월)입니다.")
    expect(items(tagged)).to_have_count(0)
    expect(chosen(tagged)).to_have_text(["보고일 12/25(금)", "#발주요청"])
    period.click()
    expect(day).to_have_value("2026-12-25")
    tagged.keyboard.press("Escape")
    expect(tagged.locator(".results button")).to_have_text(["12/28(월) 보고 보기", "모두 보기"])
    tagged.locator(".results button").first.click()

    def kept(*found):
        expect(titles(tagged)).to_have_text(found)
        expect(chosen(tagged)).to_have_text(["보고일 12/28(월)", "#발주요청"])
        expect(tagged.locator(".total [role=status]")).to_contain_text("· 12/24(목) 17:00 ~ 12/28(월) 17:00")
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
    period.click()
    expect(day).to_have_value("2026-12-28")
    day.fill("2027-01-04")
    apply.click()
    expect(period).to_have_text("보고일 2027/1/4(월)")
    expect(tagged.locator(".total [role=status]")).to_contain_text("· 12/31(목) 17:00 ~ 1/4(월) 17:00")
    choose(tagged, "period", "전체")
    expect(titles(tagged)).to_have_text(["뒤", "끝", "처음", "앞", "견적 요청"])
    assert conditions(tagged) == {"tags": "1"}
    tagged.visit("mail?period=report&day=2028-03-02&tags=1")
    expect(alert).to_contain_text("2028년의 공휴일을 몰라")
    expect(tagged.locator(".results button")).to_have_text(["모두 보기"])
    period.click()
    day.fill("2026-12-29")
    apply.click()
    expect(titles(tagged)).to_have_text(["뒤"])
    assert conditions(tagged) == {"tags": "1", "period": "report", "day": "2026-12-29"}


def test_sent(tagged, db):  # noqa: F811
    """보낸 메일로 옮기면 받은 메일에만 쓰는 조건은 빠지고 나머지는 남는다. 돌아와도 빠진 것은 살아나지 않는다."""
    letter(db, "보낸 문의", sent=True)
    tagged.visit("mail?q=문의&receipt=direct&replied=no")
    expect(chosen(tagged)).to_have_text(["직접 수신", "회신 미확인"])
    tagged.locator(".mailbar a", has_text="보낸 메일").click()
    expect(titles(tagged)).to_have_text(["보낸 문의"])
    expect(tagged.locator(".search input")).to_have_value("문의")
    expect(tagged.locator(".condition")).to_have_text(["기간", "태그", "등록 여부"])
    tagged.locator(".mailbar a", has_text="받은 메일").click()
    expect(items(tagged)).to_have_count(3)
    assert conditions(tagged) == {"q": "문의"}
    expect(chosen(tagged)).to_have_count(0)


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
        expect(chosen(tagged)).to_have_text(["#납기문의", "회신 미확인"])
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
    choose(tagged, "replied", "전체")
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
        for button in tagged.locator(".condition").all():
            expect(button).to_be_disabled()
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
    condition(tagged, "tags").click()
    window = panel(tagged)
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
    """이름과 제목이 길고 긴 태그를 여럿 골라도 1024, 1366, 1440, 1920에서 옆으로 밀리지 않고 목록이 보이며, 창의 [적용]도 보인다."""
    many = [add_tag(db, {"name": f"{'가나다라마바사아자차' * 3}"[:-1] + str(n), "description": "긴 설명 " * 40}) for n in range(9)]
    for tag in many:
        change_mail_tag(db, {"action": "add", "mail": 2, "tag": tag})
    db.execute("UPDATE mail SET received_at=%s,title=title||repeat('긴제목',60) WHERE id=2", (NOW,))
    db.execute("UPDATE customer SET name=repeat('긴고객사',20) WHERE id=1")
    for width in (1024, 1366, 1440, 1920):
        tagged.set_viewport_size({"width": width, "height": 700})
        tagged.visit("mail/2?q=문의&period=report&day=2026-12-22&receipt=direct&replied=no&tags=" + ",".join(map(str, many)))
        expect(chosen(tagged)).to_have_count(4)
        over = """() => [document.documentElement, ...document.querySelectorAll('.mailbox section, .item, .marks, .search, .mailbar, .total, .picks, #conditionPanel, #conditionPanel *')]
            .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1).map(el => el.className || el.tagName)"""
        assert tagged.evaluate(over) == [], width
        bar, first, listed = (tagged.locator(name).first.bounding_box() for name in (".search", ".results .item", ".mailbox section"))
        assert first["y"] >= bar["y"] + bar["height"] - 1 and listed["y"] + listed["height"] - first["y"] > 250
        condition(tagged, "tags").click()
        expect(panel(tagged).get_by_role("button", name="적용")).to_be_in_viewport(ratio=1)
        assert tagged.evaluate(over) == [], width


def test_divider(tagged, db):  # noqa: F811
    """목록과 상세 사이의 막대를 끌거나 화살표로 너비를 바꾸고, 두 번 누르면 반으로 돌아간다. 고른 너비는 새로고침해도 남고 틀린 값은 버린다."""
    db.execute("INSERT INTO mail(sender,title,body) SELECT '담당자','문의 '||n,repeat('긴 글',2000) FROM generate_series(1,60) n")
    tagged.set_viewport_size({"width": 1440, "height": 900})
    tagged.visit("mail/10")
    bar, both = tagged.get_by_role("separator", name="목록 너비"), tagged.locator(".mailbox>section")

    def width(value, kept):
        """막대의 값과 실제 너비의 비율(%), 브라우저에 남은 값."""
        expect(bar).to_have_attribute("aria-valuenow", str(value))
        first, second = both.evaluate_all("els => els.map(el => el.getBoundingClientRect().width)")
        assert abs(first / (first + second) * 100 - value) < .6
        assert tagged.evaluate("localStorage.getItem('desk.mail.width')") == kept

    def drag(distance):
        box = bar.bounding_box()
        tagged.mouse.move(box["x"] + 3, box["y"] + 100)
        tagged.mouse.down()
        tagged.mouse.move(box["x"] + 3 + distance, box["y"] + 100, steps=4)
        tagged.mouse.up()

    width(50, None)
    bar.focus()
    for key, value in (("ArrowLeft", 48), ("ArrowRight", 50), ("Home", 28), ("ArrowLeft", 28), ("End", 65), ("ArrowRight", 65)):
        tagged.keyboard.press(key)
        width(value, str(value))
    tagged.reload()
    width(65, "65")
    bar.dblclick()
    width(50, "50")
    unit = sum(both.evaluate_all("els => els.map(el => el.getBoundingClientRect().width)")) / 100
    drag(-10 * unit)
    width(40, "40")
    drag(-2000)
    width(28, "28")
    drag(3000)
    width(65, "65")
    for wrong in ("넓게", "", "0", "90", "NaN"):
        tagged.evaluate("value => localStorage.setItem('desk.mail.width', value)", wrong)
        tagged.reload()
        width(50, wrong)

    # 어느 너비에서도 페이지는 움직이지 않고 두 칸이 따로 움직인다. 좁은 화면에는 막대가 없다.
    for size in (1024, 1366, 1440, 1920):
        tagged.set_viewport_size({"width": size, "height": 800})
        for key in ("Home", "End"):
            bar.press(key)
            assert tagged.evaluate("""() => {
              const page = document.documentElement, [list, detail] = document.querySelectorAll('.mailbox>section')
              list.scrollTop = 200; detail.scrollTop = 100
              return [page.scrollWidth <= innerWidth, page.scrollHeight <= innerHeight, list.scrollTop, detail.scrollTop,
                [list, detail].every(el => el.scrollWidth <= el.clientWidth)]
            }""") == [True, True, 200, 100, True], (size, key)
    tagged.set_viewport_size({"width": 1000, "height": 800})
    expect(bar).to_be_hidden()


def test_come_back(tagged, db):  # noqa: F811
    """다른 화면에 갔다가 뒤로 가거나 메뉴의 [받은 메일]로 돌아오면 조건, 쪽, 고른 메일, 두 칸의 스크롤이 그대로다."""
    db.execute("INSERT INTO mail(sender,title,body) SELECT '박대리','문의 '||n,repeat('긴 글',3000) FROM generate_series(1,130) n")
    db.execute("INSERT INTO mail_tag(mail_id,tag_id) SELECT max(id),1 FROM mail")
    tagged.set_viewport_size({"width": 1440, "height": 900})
    span, menu = tagged.locator(".pages small"), tagged.locator("#mail")
    places = "() => [...document.querySelectorAll('.mailbox>section')].map(el => el.scrollTop)"
    scroll = "tops => document.querySelectorAll('.mailbox>section').forEach((el, n) => {el.scrollTop = tops[n]})"

    def leave(route="customers"):
        tagged.evaluate("route => {location.hash = route}", route)
        expect(tagged.locator(".mailbox")).to_have_count(0)

    def back(title, shown, tops):
        expect(tagged.locator(".detail h2")).to_have_text(title)
        expect(tagged.locator(".deleteRecord")).to_be_visible()
        expect(span).to_have_text(shown)
        settle(tagged)
        assert tagged.evaluate(places) == tops

    for start, total in (("mail", 133), ("mail?q=박대리", 130)):
        tagged.visit(start)
        # 고른 메일과 다른 쪽을 보고 있어도 그대로다.
        items(tagged).nth(3).click()
        title = tagged.locator(".active .headline b").inner_text()
        expect(tagged.locator(".detail h2")).to_have_text(title)
        address = tagged.url
        tagged.locator(".pages button").last.click()
        expect(span).to_have_text(f"51–100 / {total}통")
        for go in (tagged.go_back, menu.click, tagged.go_back):
            tagged.evaluate(scroll, [700, 300])
            leave()
            go()
            back(title, f"51–100 / {total}통", [700, 300])
            assert tagged.url == address
        if start != "mail":
            continue
        # 답장을 쓰다 그만두고 와도 읽던 자리다. 답장에서 바로 떠나면 메뉴는 메일로 온다. 눌러 위로 올라가지 않게 신호만 보낸다.
        for go in (tagged.go_back, lambda: (leave(), menu.click())):
            tagged.get_by_text("답장", exact=True).dispatch_event("click")
            expect(tagged.locator(".draft")).to_be_visible()
            go()
            back(title, f"51–100 / {total}통", [700, 300])

    # 다른 메일을 바로 열면 그 메일이 있는 쪽이고 처음부터 보인다.
    leave()
    tagged.evaluate("location.hash = 'mail/1?q=견적'")
    expect(tagged.locator(".detail h2")).to_have_text("견적 요청")
    leave()
    tagged.evaluate("location.hash = 'mail/20'")
    expect(tagged.locator(".active")).to_be_visible()
    expect(span).to_have_text("101–133 / 133통")
    assert tagged.evaluate(places)[1] == 0

    # 보낸 메일을 보다 갔으면 보낸 메일로 온다.
    tagged.visit("sent")
    leave("estimates")
    menu.click()
    expect(tagged.locator(".mailbar a.chosen")).to_have_text("보낸 메일")


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_by_address(tagged, db):  # noqa: F811
    """주소를 누르면 그 주소가 든 받은 메일과 보낸 메일을 함께 찾는다. 열고 돌아오거나 새로고침해도 남고, 주소를 빼면 나머지 조건은 둔 채 받은 메일로 돌아온다."""
    got = letter(db, "참조로 온 메일", cc=["Kim@Buyer.example"], received_at=NOW)
    sent = letter(db, "보낸 메일의 답", sent=True, recipients=["kim@buyer.example", "x@buyer.example"], sent_at=NOW - timedelta(hours=1))
    letter(db, "비슷한 주소", cc=["akim@buyer.example", "kim@buyer.example.com"])
    change_mail_tag(db, {"action": "add", "mail": got, "tag": 1})
    tagged.visit(f"mail/{got}?q=참조&receipt=direct")
    tagged.get_by_role("link", name="Kim@Buyer.example").click()
    tagged.wait_for_url("**/#all?addr=kim%40buyer.example")
    expect(titles(tagged)).to_have_text(["참조로 온 메일", "보낸 메일의 답"])
    expect(items(tagged).locator(".marks > small:last-child")).to_have_text(["받은 메일", "보낸 메일"])
    expect(items(tagged).nth(1).locator(".who")).to_have_text("kim@buyer.example 외 1")
    expect(tagged.locator(".mailbar .chosen")).to_have_count(0)
    pick = tagged.get_by_role("button", name="주소 kim@buyer.example 빼기")
    expect(pick).to_have_text("주소 kim@buyer.example")
    for name in ("receipt", "replied"):
        expect(condition(tagged, name)).to_be_disabled()
        assert "받은 메일에만" in condition(tagged, name).get_attribute("title")

    # 어느 쪽을 열어도 목록이 그대로이고, 상세는 그 메일의 것이다.
    items(tagged).nth(1).click()
    expect(tagged.locator(".detail h2")).to_have_text("보낸 메일의 답")
    expect(tagged.locator(".mailEntry, .deleteRecord")).to_have_count(0)
    assert f"#all/{sent}?addr=" in tagged.url
    tagged.reload()
    expect(tagged.locator(".detail h2")).to_have_text("보낸 메일의 답")
    expect(items(tagged)).to_have_count(2)
    items(tagged).nth(0).click()
    expect(tagged.locator(".mailEntry, .deleteRecord")).to_have_count(2)
    expect(tagged.locator('.tagName[data-tag="1"]')).to_have_attribute("href", "#all?tags=1")
    # 메뉴로 다른 화면에 다녀와도 그 자리다.
    tagged.locator("#quotes").click()
    expect(tagged.locator(".mailbox")).to_have_count(0)
    tagged.locator("#mail").click()
    expect(tagged.locator(".detail h2")).to_have_text("참조로 온 메일")
    expect(items(tagged)).to_have_count(2)

    # 다른 조건과 함께 쓰고, 주소를 빼면 그 조건은 남는다.
    tagged.locator('.filter[value="미등록"]').click()
    expect(items(tagged)).to_have_count(2)
    pick.press("Enter")
    expect(tagged.locator(".mailbar .chosen").first).to_have_text("받은 메일")
    assert tagged.url.partition("#")[2].startswith("mail?") and conditions(tagged) == {"state": "미등록"}
    expect(tagged.locator(".conditions [type=search]")).to_be_focused()
    expect(pick).to_have_count(0)
    tagged.go_back()
    expect(items(tagged)).to_have_count(2)
    # 받은 메일만 보려고 옮기면 주소가 남고, 거기서 빼면 그 자리에 있는다.
    tagged.locator('.mailbar a[href^="#mail"]').click()
    expect(titles(tagged)).to_have_text(["참조로 온 메일"])
    expect(condition(tagged, "receipt")).to_be_enabled()
    pick.click()
    assert conditions(tagged) == {"state": "미등록"}
    tagged.visit("all?addr=kim@buyer.example")
    tagged.locator(".conditions .all").click()
    expect(tagged.locator(".mailbar .chosen").first).to_have_text("받은 메일")
    assert tagged.url.endswith("#mail")
    tagged.visit("all?addr=nobody@buyer.example")
    expect(tagged.locator(".results")).to_have_text("고른 조건에 맞는 메일이 없습니다.")

    # 지우면 목록에 남는다.
    tagged.visit(f"all/{got}?addr=kim@buyer.example")
    tagged.locator(".deleteRecord").click()
    tagged.locator(".confirmDelete").click()
    expect(titles(tagged)).to_have_text(["보낸 메일의 답"])
    assert tagged.url.endswith("#all?addr=kim%40buyer.example") and tagged.errors == []


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
@pytest.mark.parametrize("box,name", [("mail", "받은 메일"), ("sent", "보낸 메일")])
def test_back_to_the_box(tagged, db, box, name):  # noqa: F811
    """주소를 빼거나 초기화하면 주소를 누른 메일함으로 돌아간다. 조건을 더하고, 메일을 열고, 다른 주소를 누르고, 새로고침해도 그 메일함을 잊지 않는다."""
    got = letter(db, "받은 문의", sender_address="User+1@Example.test", cc=["other@example.test"], received_at=NOW)
    sent = letter(db, "보낸 답", sent=True, recipients=["User+1@Example.test"], cc=["other@example.test"], sent_at=NOW)
    own, title = {"mail": (got, "받은 문의"), "sent": (sent, "보낸 답")}[box]
    change_mail_tag(db, {"action": "add", "mail": own, "tag": 1})
    asked = []
    tagged.on("request", lambda request: asked.append(request.url) if "/search?" in request.url else None)
    search, pick = tagged.locator(".conditions [type=search]"), tagged.locator(".addressPick")

    def start():
        tagged.visit(f"{box}/{own}")
        tagged.locator(".people").get_by_role("link", name="User+1@Example.test").click()
        expect(items(tagged)).to_have_count(2)

    def returned(left):
        expect(tagged.locator(".mailbar .chosen").first).to_have_text(name)
        expect(titles(tagged).filter(has_text=title)).to_have_count(1)
        expect(search).to_be_focused()
        assert tagged.url.partition("#")[2].partition("?")[0] == box and conditions(tagged) == left

    start()
    pick.click()
    returned({})
    # 조건을 더한 뒤 다른 메일함의 메일을 열고, 거기서 다른 주소를 눌러도 처음 메일함이다.
    start()
    items(tagged).filter(has_text="보낸 답" if box == "mail" else "받은 문의").click()
    tagged.locator(".people").get_by_role("link", name="other@example.test").click()
    expect(pick).to_have_text("주소 other@example.test")
    tagged.locator('.filter[value="미등록"]').click()
    expect(tagged.locator(".results")).not_to_have_attribute("aria-busy", "true")
    items(tagged).filter(has_text=title).click()
    expect(tagged.locator(".detail h2")).to_have_text(title)
    tagged.reload()
    expect(tagged.locator(".detail h2")).to_have_text(title)
    expect(tagged.locator('.tagName[data-tag="1"]')).to_have_attribute("href", "#all?tags=1" + ("&origin=sent" if box == "sent" else ""))
    pick.click()
    returned({"state": "미등록"})
    # 직접 정한 기간의 시작일과 함께 써도 어느 쪽도 바뀌지 않는다.
    start()
    choose(tagged, "period", "직접 지정")
    panel(tagged).locator("[name=from]").fill("2026-12-01")
    panel(tagged).locator("[name=to]").fill("2026-12-31")
    panel(tagged).get_by_role("button", name="적용").click()
    expect(tagged.locator(".total")).to_contain_text("통 가운데 2통")
    tagged.locator(".conditions .all").click()
    returned({})
    assert asked and not any("origin" in url for url in asked) and tagged.errors == []


def test_not_an_address(tagged, db):  # noqa: F811
    """서버가 주소로 받지 않을 값은 링크가 아니라 글자로 보인다."""
    mid = letter(db, "이상한 주소", cc=["buyer+1@example.test"])
    db.execute("UPDATE mail SET cc=%s WHERE id=%s", (["a@@b.example", "not-an-address", "a@b", "buyer+1@example.test"], mid))
    tagged.visit(f"mail/{mid}")
    people = tagged.locator(".people .address")
    for text, count in (("a@@b.example", 0), ("not-an-address", 0), ("a@b", 1), ("buyer+1@example.test", 1)):
        expect(people.get_by_text(text, exact=True)).to_have_count(1)
        expect(tagged.locator(".people a").get_by_text(text, exact=True)).to_have_count(count)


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
    return db.execute("SELECT number FROM quote WHERE id=1").fetchone()[0] or "초안 #1"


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
    works = tagged.locator(".linkedWork")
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
    expect(tagged.locator(".linkedWork")).to_contain_text(added)


def test_linked_while_writing(tagged, db):  # noqa: F811
    """고른 거래 고객사와 초점, 적던 답장은 남고 연결된 업무만 새것이 된다. 고른 것이 없으면 등록하는 칸도 새것이고, 읽던 자리는 그대로다."""
    long = letter(db, "긴 글", body="줄\n" * 200)
    tagged.visit("mail/2")
    customer, works = tagged.locator("#customer"), tagged.locator(".linkedWork")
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
    expect(tagged.locator('.linkedWork a[href="#orders/1"]')).to_be_visible()
    expect(customer).to_be_hidden()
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
    works = tagged.locator(".linkedWork")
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
    works, pair, times = tagged.locator(".linkedWork"), {}, []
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


def withheld(page):  # noqa: F811
    """목록과 탭의 수, 찾은 수, 쪽 넘김을 모두 보이지 않는다."""
    expect(items(page)).to_have_count(0)
    expect(page.locator(".filter b")).to_have_text(["", "", ""])
    expect(page.locator(".total [role=status]")).to_be_empty()
    expect(page.locator(".pages")).to_be_hidden()


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
@pytest.mark.parametrize("width", [1440, 900, 700])
def test_notice_where_the_list_was_read(tagged, db, width):  # noqa: F811
    """목록을 맨 아래까지 내려 읽던 중에 맞추지 못해도 안내와 [다시 불러오기]가 화면 안에 보인다. 다시 부르면 그사이 이어진 메일이 미등록에서 빠진다."""
    mids, asked = [letter(db, f"문의 {n}", body="본문\n" * 100) for n in range(34)], []
    tagged.set_viewport_size({"width": width, "height": 800})
    tagged.visit(f"mail/{mids[-1]}?state=미등록")
    expect(items(tagged)).to_have_count(36)
    tagged.locator("#customer").select_option("2")
    tagged.locator("#customer").focus()
    # 좁은 화면에서는 페이지도 내려가 목록의 끝만 보인다.
    items(tagged).last.evaluate("el => el.scrollIntoView({block: 'start'})")
    settle(tagged)
    assert tagged.evaluate("document.querySelector('.mailbox section').scrollTop") > 500
    assert tagged.evaluate("scrollY > 200") == (width < 1024)

    def between(route):
        if len(asked) < 4:
            link_mail(db, {"estimate": 1, "mail": mids[len(asked)], "action": "link"})
        asked.append(1)
        route.fallback()

    tagged.route("**/search?**", between)
    # 누르느라 화면을 옮기지 않게 한다.
    tagged.locator('.filter[value="미등록"]').evaluate("el => el.click()")
    alert, again = tagged.locator(".results [role=alert]"), tagged.get_by_role("button", name="다시 불러오기")
    expect(alert).to_be_visible()
    withheld(tagged)
    settle(tagged)
    for part in (alert, again):
        expect(part).to_be_in_viewport(ratio=1)
        assert part.evaluate("el => {const {left, top, width, height} = el.getBoundingClientRect(); return el.contains(document.elementFromPoint(left + width / 2, top + height / 2))}")
    expect(tagged.locator("#customer")).to_be_focused()
    expect(tagged.locator("#customer")).to_have_value("2")
    again.click()
    expect(items(tagged)).to_have_count(32)
    expect(tagged.locator('.filter[value="미등록"]')).to_have_text("미등록 32")
    expect(tagged.locator('.filter[value="등록 완료"]')).to_have_text("등록 완료 5")
    shown = titles(tagged).all_text_contents()
    assert not {f"문의 {n}" for n in range(4)} & set(shown) and "문의 4" in shown
    expect(tagged.locator("#customer")).to_have_value("2")
    assert tagged.errors == []


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
@pytest.mark.parametrize("known", [False, True], ids=["first", "again"])
@pytest.mark.parametrize("act", ["new", "link"])
def test_changing_every_time(tagged, db, act, known):  # noqa: F811
    """찾을 때마다 메일이 오거나 이어지면 어긋난 답도 앞의 목록과 수도 보이지 않고 알린다. [다시 불러오기]를 누르면 맞는다."""
    mids = [letter(db, f"문의 {n}") for n in range(4)]
    name, before = ("미등록", 6) if act == "new" else ("등록 완료", 1)
    results, tab, asked = tagged.locator(".results"), tagged.locator(f'.filter[value="{name}"]'), []
    tagged.visit(f"mail/{mids[-1]}")
    if known:
        tab.click()
        expect(tagged.locator(".total [role=status]")).to_have_text(f"7통 가운데 {before}통")
    if act == "new":
        tagged.locator("#customer").select_option("2")

    def between(route):
        """첫 검색과 새로 읽은 뒤의 검색 세 번 바로 앞에서만 바꾼다."""
        if len(asked) < 4:
            if act == "new":
                letter(db, f"새 메일 {len(asked)}")
            else:
                link_mail(db, {"estimate": 1, "mail": mids[len(asked)], "action": "link"})
        asked.append(route.request.url)
        route.fallback()

    tagged.route("**/search?**", between)
    tab.click()
    expect(results.locator("[role=alert]")).to_have_text("목록이 계속 바뀌어 최신 상태로 맞추지 못했습니다.")
    withheld(tagged)
    assert results.get_attribute("aria-busy") is None
    tagged.wait_for_timeout(300)
    settle(tagged)
    assert len(asked) == 4
    results.get_by_role("button", name="다시 불러오기").click()
    expect(items(tagged)).to_have_count(before + 4)
    expect(results.locator("[role=alert]")).to_have_count(0)
    expect(tagged.locator(".search input")).to_be_focused()
    if act == "new":
        linked(tagged, "새 메일 3", "—", 10, 1)
        expect(tagged.locator("#customer")).to_have_value("2")
    else:
        linked(tagged, "문의 3", number(db), 2, 5)
        expect(tagged.locator(".linkedWork")).to_contain_text(number(db))
    assert tagged.errors == []


def test_notice_while_reading_the_letter(tagged, db):  # noqa: F811
    """좁은 화면에서 목록이 보이지 않게 내려 상세를 읽던 중이면 맞추지 못해도 페이지를 목록으로 끌어올리지 않는다."""
    mid, asked = letter(db, "긴 문의", body="본문\n" * 200), []
    tagged.set_viewport_size({"width": 700, "height": 800})
    tagged.visit(f"mail/{mid}?state=미등록")
    expect(items(tagged)).to_have_count(3)
    tagged.evaluate("scrollTo(0, 2000)")
    settle(tagged)
    assert tagged.evaluate("scrollY") == 2000

    def between(route):
        letter(db, f"새 메일 {len(asked)}")
        asked.append(1)
        route.fallback()

    tagged.route("**/search?**", between)
    tagged.locator('.filter[value="미등록"]').evaluate("el => el.click()")
    expect(tagged.locator(".results [role=alert]")).to_have_count(1)
    settle(tagged)
    assert tagged.evaluate("scrollY") == 2000


def test_notice_leaves_with_the_conditions(tagged, db):  # noqa: F811
    """맞추지 못한 뒤에도 조건은 저장할 수 있고, 다른 조건의 답이 맞거나 조건을 풀면 안내가 사라진다."""
    alert, asked = tagged.locator(".results [role=alert]"), []

    def between(route):
        letter(db, f"새 메일 {len(asked)}")
        asked.append(1)
        route.fallback()

    for leave in (lambda: state(tagged, "등록 완료"), lambda: tagged.locator(".search .all").click()):
        tagged.visit("mail")
        tagged.route("**/search?**", between)
        state(tagged, "미등록")
        expect(alert).to_be_visible()
        expect(tagged.locator(".search .keep")).to_be_enabled()
        tagged.unroute_all()
        leave()
        expect(alert).to_have_count(0)
        expect(items(tagged).first).to_be_visible()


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
    tagged.locator("#tagPanel").get_by_role("checkbox", name="발주요청").check()
    expect(tagged.locator(".mailTags .tag")).to_have_text(["#발주요청×"])
    following = tagged.locator("#tagPanel").get_by_role("checkbox", name="납기문의")
    following.focus()
    with tagged.expect_response("**/overview"):
        held[0].continue_()
    settle(tagged)
    expect(following).to_be_focused()
