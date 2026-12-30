"""메일 상세의 대화와 첨부 묶음 화면: 펼치기와 읽음, 순서, 읽기 실패와 늦은 답, 다시 그리기, 전체 다운로드, 가상 고객."""
import io
import zipfile
from datetime import timedelta

import pytest

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import hold, settle  # noqa: E402
from test_mail_browser import both, desk, enabled, heard, items, listen, new_tab, virtual  # noqa: E402,F401
from test_mail_search import NOW, letter  # noqa: E402
from test_mail_search_browser import condition, panel  # noqa: E402,F401
from test_product_dialog import page  # noqa: E402,F401
from test_spec_page import wait_for  # noqa: E402

pytestmark = pytest.mark.browser
TITLES = ["견적 부탁", "RE: 견적 부탁", "RE: RE: 견적 부탁"]


@pytest.fixture
def talk(db, desk):  # noqa: F811
    """받은 메일, 우리 답장, 다시 받은 메일의 번호. 본문이 길다."""
    first, second, third = TITLES
    return [letter(db, first, original_id="<1@talk.test>", body="처음\n" * 100, received_at=NOW),
            letter(db, second, original_id="<2@talk.test>", body="답장\n" * 100, in_reply_to="<1@talk.test>", sent=True, sent_at=NOW + timedelta(hours=1), received_at=None),
            letter(db, third, original_id="<3@talk.test>", body="다시\n" * 100, in_reply_to="<2@talk.test>", received_at=NOW + timedelta(hours=2))]


def turns(page):  # noqa: F811
    return page.locator(".turn")


def toggle(page, at):  # noqa: F811
    return turns(page).nth(at).locator(".toggle")


def opened(page):  # noqa: F811
    """펼친 메일의 자리."""
    return page.locator(".toggle").evaluate_all("els => els.flatMap((el, n) => el.getAttribute('aria-expanded') === 'true' ? [n] : [])")


def test_same_thread(desk, db, talk):  # noqa: F811
    """어느 메일을 열어도 같은 대화이고 연 메일만 펼쳐져 있다. 접힌 메일의 제목은 지금 조건을 둔 채 그 메일을 연다. 한 통뿐이면 머리와 테두리가 없다."""
    kinds = ["받은 메일", "보낸 메일", "받은 메일"]
    for at, mid in enumerate(talk):
        desk.visit(f"{'sent' if at == 1 else 'mail'}/{mid}?q=견적")
        expect(desk.locator(".thread h3")).to_have_text("메일 스레드 3")
        expect(desk.locator(".toggle")).to_have_text(kinds)
        assert opened(desk) == [at]
        expect(desk.locator(".detail article")).to_have_count(1)
        expect(desk.locator(".turnTitle")).to_have_text([title for n, title in enumerate(TITLES) if n != at])
    # 상세를 다시 그리지 않고 바꾼 조건도 따라간다. 받은 메일에만 쓰는 조건은 보낸 메일로 가져가지 않는다.
    condition(desk, "receipt").click()
    panel(desk).get_by_role("button", name="직접 수신").click()
    expect(desk.locator(".condition.on")).to_have_count(1)
    turns(desk).nth(0).locator(".turnTitle").click()
    desk.wait_for_url(f"**/#mail/{talk[0]}?q=*&receipt=direct")
    expect(desk.locator(".detail h2")).to_have_text(TITLES[0])
    turns(desk).nth(1).locator(".turnTitle").click()
    desk.wait_for_url(f"**/#sent/{talk[1]}?q=*")
    assert "receipt" not in desk.url
    expect(items(desk)).to_have_count(1)
    desk.visit("mail/2")
    expect(desk.locator(".detail article")).to_be_visible()
    settle(desk)
    expect(desk.locator(".threadHead, .turnHead")).to_have_count(2)
    for hidden in desk.locator(".threadHead, .turnHead").all():
        expect(hidden).to_be_hidden()


def test_open_and_turn(desk, db, talk):  # noqa: F811
    """받은 메일을 펼치면 목록의 점도 바로 사라지고 메일을 모두 다시 읽지 않는다. 순서를 뒤집어도 펼친 것과 초점이 남고, 고른 순서는 다른 메일에도 남는다."""
    desk.visit(f"mail/{talk[0]}")
    third = items(desk).filter(has_text=TITLES[2])
    expect(third.locator(".dot")).to_have_count(1)
    expect(turns(desk).nth(2).locator(".dot")).to_have_count(1)
    asked = []
    desk.on("request", lambda request: asked.append(request.url.rpartition("/")[2]))
    toggle(desk, 2).press("Enter")
    expect(turns(desk).nth(2).locator("article")).to_contain_text("다시")
    expect(third.locator(".dot")).to_have_count(0)
    expect(turns(desk).nth(2).locator(".dot")).to_have_count(0)
    assert db.execute("SELECT is_read FROM mailbox_entry WHERE mid=%s", (talk[2],)).fetchone() == (True,)
    # 접으면 없어지고, 다시 펼치면 읽어 둔 것을 쓴다.
    toggle(desk, 2).press("Enter")
    expect(desk.locator(".detail article")).to_have_count(1)
    toggle(desk, 2).press("Enter")
    expect(desk.locator(".detail article")).to_have_count(2)
    assert asked == [str(talk[2])]
    order = desk.get_by_role("button", name="시간순")
    expect(order).to_have_text("시간순 ↑")
    order.press("Enter")
    expect(order).to_have_text("시간순 ↓")
    expect(order).to_be_focused()
    expect(turns(desk).last.locator("article")).to_contain_text("처음")
    assert opened(desk) == [0, 2]
    desk.evaluate("mid => {location.hash = 'mail/' + mid}", talk[2])
    expect(desk.locator(".detail h2")).to_have_text(TITLES[2])
    expect(desk.locator(".turnTitle")).to_have_text([TITLES[1], TITLES[0]])


def test_not_read(desk, db, talk):  # noqa: F811
    """대화를 읽지 못해도 연 메일은 보이고 다시 시도할 수 있다. 한 통을 펼치다 실패하면 그 칸에만 알린다."""
    desk.route("**/thread", lambda route: route.abort())
    desk.visit(f"mail/{talk[0]}")
    alert = desk.locator(".threadProblem")
    expect(alert).to_contain_text("대화를 불러오지 못했습니다.")
    expect(desk.locator(".detail article")).to_contain_text("처음")
    alert.get_by_role("button").press("Enter")
    settle(desk)
    expect(alert.get_by_role("button")).to_be_focused()
    desk.unroute_all()
    alert.get_by_role("button").press("Enter")
    expect(turns(desk)).to_have_count(3)
    expect(alert).to_be_hidden()
    expect(desk.get_by_role("button", name="시간순")).to_be_focused()

    desk.route(f"**/messages/staff/{talk[1]}", lambda route: route.abort())
    for at in (1, 2):
        toggle(desk, at).click()
    expect(turns(desk).nth(1).locator("[role=alert]")).to_contain_text("메일을 불러오지 못했습니다.")
    expect(desk.locator(".detail article")).to_have_count(2)
    expect(desk.locator(".detail [role=alert]:visible")).to_have_count(1)
    desk.unroute_all()
    turns(desk).nth(1).get_by_role("button", name="다시 시도").click()
    expect(turns(desk).nth(1).locator("article")).to_contain_text("답장")


@both
def test_chosen_not_read(desk, db, talk):  # noqa: F811
    """처음 고른 메일을 읽지 못해도 대화는 보이고 다른 메일을 펼칠 수 있다. 그 자리에서 다시 읽으면 답장과 태그, 삭제, 업무도 나타나고 읽던 자리가 남는다."""
    first, second, third = talk
    desk.route(f"**/messages/staff/{third}", lambda route: route.fulfill(status=503))
    desk.visit(f"mail/{third}")
    failed = turns(desk).nth(2)
    expect(desk.locator(".turnTitle")).to_have_text(TITLES[:2])
    expect(desk.locator(".detail h2")).to_have_text(TITLES[2])
    expect(failed.locator("[role=alert]")).to_contain_text("다시 시도해 주세요")
    toggle(desk, 0).click()
    expect(desk.locator(".detail article")).to_contain_text("처음")
    rest = desk.locator(".detailTop, .deleteRecord, .linkedWork, .mailEntry")
    expect(rest).to_have_count(0)
    again = failed.get_by_role("button", name="다시 시도")
    again.press("Enter")
    settle(desk)
    expect(again).to_be_visible()
    expect(toggle(desk, 2)).to_be_focused()
    desk.unroute_all()
    asked = []
    desk.on("request", lambda request: asked.append(request.url.rpartition("/")[2]))
    again.scroll_into_view_if_needed()
    height = "() => document.querySelector('.turn:last-child').getBoundingClientRect().top"
    before = desk.evaluate(height)
    assert desk.evaluate("document.querySelector('.detail').scrollTop") > 0
    again.press("Enter")
    expect(failed.locator("article")).to_contain_text("다시")
    expect(rest).to_have_count(4)
    settle(desk)
    assert abs(desk.evaluate(height) - before) < 1
    assert opened(desk) == [0, 2] and asked == [str(third)]
    expect(toggle(desk, 2)).to_be_focused()
    expect(desk.locator(".mailTags button").first).to_be_visible()

    # 한 통뿐인 메일도 같고, 대화까지 못 읽으면 따로 알린다. 그사이 지워졌으면 없다고만 알린다.
    desk.route("**/messages/staff/2", lambda route: route.abort())
    desk.route("**/messages/staff/2/thread", lambda route: route.abort())
    desk.visit("mail/2")
    expect(desk.locator(".detail [role=alert]:visible")).to_have_count(2)
    desk.unroute_all()
    desk.locator(".threadProblem button").click()
    expect(desk.locator(".threadProblem")).to_be_hidden()
    desk.locator(".turnBody button").press("Enter")
    expect(desk.locator(".detail article")).to_have_text("센서 5개")
    expect(rest).to_have_count(4)
    expect(desk.locator('.detailTop a[href="#reply/2"]')).to_have_text("답장")
    expect(desk.locator(".turnBody")).to_be_focused()
    desk.route("**/messages/staff/2", lambda route: route.fulfill(status=404))
    desk.visit("mail/2")
    expect(desk.locator(".detail")).to_have_text("메일을 확인할 수 없습니다.")


def test_late_thread(desk, db, talk):  # noqa: F811
    """늦게 온 대화는 읽던 자리를 밀지 않고, 다른 메일로 옮긴 뒤에 오면 버린다. 맨 위를 보고 있으면 제목이 그대로 보인다."""
    top = "() => document.querySelector('.detail article').getBoundingClientRect().top"
    scroll = "top => document.querySelector('.detail').scrollTop = top"
    for start in (400, 0):
        held = hold(desk, "**/thread", "GET")
        desk.visit(f"mail/{talk[2]}")
        wait_for(desk, held)
        assert desk.evaluate(scroll, start) == start
        before = desk.evaluate(top)
        held[0].continue_()
        expect(turns(desk)).to_have_count(3)
        settle(desk)
        if start:
            assert abs(desk.evaluate(top) - before) < 1
        else:
            expect(desk.locator(".detail h2")).to_be_in_viewport(ratio=1)
        desk.unroute_all()

    held = hold(desk, "**/thread", "GET")
    desk.visit(f"mail/{talk[0]}")
    wait_for(desk, held)
    with desk.expect_response("**/messages/staff/2/thread"):
        desk.evaluate("location.hash = 'mail/2'")
    expect(desk.locator(".detail h2")).to_have_text("<새> 문의")
    held[0].continue_()
    settle(desk)
    expect(turns(desk)).to_have_count(1)
    expect(desk.locator(".detail article")).to_have_text("센서 5개")


def test_draw_again(desk, db, talk):  # noqa: F811
    """다른 탭의 알림으로 같은 메일을 다시 그려도 펼친 메일과 읽던 자리가 남는다. 새 답장이 왔으면 대화에도 들어온다."""
    desk.visit(f"mail/{talk[0]}")
    toggle(desk, 1).click()
    expect(desk.locator(".detail article")).to_have_count(2)
    top = desk.evaluate("() => document.querySelector('.detail').scrollTop = 2300")
    assert top > 1000
    letter(db, "새 답장", in_reply_to="<3@talk.test>", received_at=NOW + timedelta(hours=3))
    desk.evaluate("window.onhashchange()")
    expect(turns(desk)).to_have_count(4)
    settle(desk)
    assert opened(desk) == [0, 1] and desk.evaluate("document.querySelector('.detail').scrollTop") == top
    # 상세를 다시 그리지 않고 목록만 새로 읽어도 들어온다.
    letter(db, "또 답장", in_reply_to="<3@talk.test>", received_at=NOW + timedelta(hours=4))
    desk.locator('.filter[value="미등록"]').dispatch_event("click")
    expect(turns(desk)).to_have_count(5)
    assert opened(desk) == [0, 1] and desk.evaluate("document.querySelector('.detail').scrollTop") == top


@both
@pytest.mark.parametrize("read", [True, False], ids=["read", "not-read"])
def test_late_letter_of_the_last_screen(desk, db, talk, read):  # noqa: F811
    """다시 그리기 전에 누른 [다시 시도]의 답이 늦게 와도 나머지는 한 번만 채운다. 새 화면에서 고른 고객사와 담당자가 남고, 옮길 때 묻는다."""
    person, = db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (2,'담당','person@buyer.example') RETURNING id").fetchone()
    mid, held = talk[2], []
    refuse, keep = (lambda route: route.fulfill(status=503)), held.append
    answers = [refuse, keep, *([] if read else [refuse, keep])]
    desk.route(f"**/messages/staff/{mid}", lambda route: answers.pop(0)(route) if answers else route.fallback())
    again = turns(desk).last.get_by_role("button", name="다시 시도")
    rest = [desk.locator(name) for name in (".detailTop", ".deleteRecord", ".mailEntry", ".linkedWork")]

    def once(count=1):
        for part in rest:
            expect(part).to_have_count(count)

    desk.visit(f"mail/{mid}")
    again.click()
    wait_for(desk, held)
    late = held.pop()
    listen(desk)
    other = new_tab(desk)
    other.goto(f"{desk.base}/#customers")
    other.evaluate("new BroadcastChannel('mail:'+new URL('./',location.href).pathname).postMessage('refresh')")
    heard(desk)
    if not read:
        once(0)
        again.click()
        wait_for(desk, held)
        late.continue_()
        late = held.pop()
    once()
    desk.locator("#customer").select_option("2")
    desk.locator(".contactPick select").select_option(str(person))
    body = desk.locator(".detail article").element_handle()
    with desk.expect_response(f"**/messages/staff/{mid}"):
        late.continue_()
    settle(desk)
    once()
    expect(desk.locator("#customer")).to_have_value("2")
    expect(desk.locator(".contactPick select")).to_have_value(str(person))
    assert body.evaluate("el => el.isConnected")
    desk.agree = False
    desk.evaluate("location.hash = 'mail/2'")
    settle(desk)
    assert len(desk.asked) == 1 and desk.evaluate("location.hash") == f"#mail/{mid}" and desk.errors == []


def test_all_files(desk, db, talk):  # noqa: F811
    """받을 수 있는 첨부가 둘 이상이면 한 번에 받고, 빠지는 실행 파일의 수를 알린다. 이어진 메일을 펼쳐도 같다. 좁아도 옆으로 넘치지 않는다."""
    files = [("도면.zip", b"a"), ("사양.pdf", b"b"), ("설치.exe", b"c")]
    many = letter(db, "도면 보냅니다", files=files, in_reply_to="<1@talk.test>", received_at=NOW + timedelta(hours=5))
    one = letter(db, "사양 보냅니다", files=files[1:], received_at=NOW + timedelta(hours=5))
    whole = desk.get_by_role("link", name="전체 다운로드")
    for width in (1024, 1366, 1440, 1920):
        desk.set_viewport_size({"width": width, "height": 800})
        desk.visit(f"mail/{talk[0]}")
        toggle(desk, 3).click()
        expect(turns(desk).nth(3).locator(".filesHead")).to_contain_text("첨부파일 3")
        assert desk.evaluate("""() => [document.documentElement, ...document.querySelectorAll('.detail, .detail *')]
            .filter(el => el.clientWidth && getComputedStyle(el).overflow !== 'hidden' && el.scrollWidth > el.clientWidth + 1).map(el => el.className || el.tagName)""") == [], width
    expect(turns(desk).nth(3).locator(".filesHead")).to_contain_text("실행 파일 1개는 빠집니다")
    with desk.expect_download() as download:
        whole.click()
    assert download.value.suggested_filename == "도면 보냅니다.zip"
    with zipfile.ZipFile(io.BytesIO(download.value.path().read_bytes())) as packed:
        assert sorted(packed.namelist()) == ["도면.zip", "사양.pdf"]
    desk.visit(f"mail/{many}")
    expect(whole).to_have_count(1)
    desk.visit(f"mail/{one}")
    expect(desk.locator(".filesHead")).to_have_text("첨부파일 2")
    expect(whole).to_have_count(0)


def test_guest(virtual, desk, db):  # noqa: F811
    """가상 고객도 자기 메일함의 대화를 본다. 같은 메일을 다시 그려도 펼친 것이 남는다."""
    guest = new_tab(desk)
    guest.goto(f"{desk.base}/guest?box=a@example.test#write")
    guest.locator(".draft [name=title]").fill("가상 문의")
    guest.locator(".draft [name=body]").fill("도면\n" * 100)
    guest.locator(".draft button").click()
    expect(guest.locator(".detail h2")).to_have_text("가상 문의")
    expect(guest.locator(".threadHead")).to_be_hidden()
    mid, = db.execute("SELECT mid FROM mailbox_entry JOIN mail ON id=mid WHERE mailbox='staff' AND title='가상 문의'").fetchone()
    desk.visit(f"reply/{mid}")
    desk.locator(".draft [name=body]").fill("확인했습니다")
    desk.locator(".draft button").click()
    expect(desk.locator(".thread h3")).to_have_text("메일 스레드 2")
    toggle(desk, 0).click()
    expect(desk.locator(".detail article")).to_have_count(2)
    expect(desk.get_by_text("답장", exact=True)).to_have_count(1)
    # 답장 알림을 받아 다시 그린다.
    expect(guest.locator(".thread h3")).to_have_text("메일 스레드 2")
    toggle(guest, 1).click()
    expect(guest.locator(".detail article").last).to_have_text("확인했습니다")
    top = guest.evaluate("() => document.querySelector('.detail').scrollTop = 500")
    guest.evaluate("window.onhashchange()")
    settle(guest)
    expect(guest.locator(".detail article")).to_have_count(2)
    assert guest.evaluate("document.querySelector('.detail').scrollTop") == top > 0
    assert guest.errors == []
