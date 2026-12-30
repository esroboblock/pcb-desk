"""제품 분석에서 왼쪽에 메일, 오른쪽에 제품 등록을 나란히 두는 창: 메일 바꾸기와 읽던 자리, 새 탭, 이어서 등록, 초기화, 저장 실패."""
import pytest

import app
import mail_sync

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import finish, hold, hold_reads, reading, settle  # noqa: E402
from test_mail_browser import both, watch  # noqa: E402
from test_mail_sync import LETTER  # noqa: E402
from test_order import model, new_order  # noqa: E402
from test_product_dialog import page  # noqa: E402,F401
from test_spec_page import wait_for  # noqa: E402

pytestmark = pytest.mark.browser
UNSURE = "저장 결과를 확인하지 못했습니다. 뒤의 요청 제품에 없더라도 아직 처리 중일 수 있으니, 잠시 뒤 확인하고 다시 등록해 주세요."


@pytest.fixture
def desk(page, web, db):  # noqa: F811
    """견적요청 1은 메일 1로 접수했고 메일 2를 추가 자료로 이었다. 발주 1은 메일 2를 이은 신규 모델 하나, 발주 2는 메일이 없는 신규 모델 하나다."""
    db.execute("UPDATE mail SET title='제어 <견적>',body=%s WHERE id=1", ("원본 본문\n" * 120,))
    assert mail_sync.register(db, **dict(LETTER, title="추가 도면", body="추가 본문\n" * 120, files=[("목록.txt", "제어 10".encode())])) == 2
    app.link_mail(db, {"estimate": 1, "mail": 2, "action": "link"})
    with db.transaction():
        app.create_order(db, new_order(model("새 모델"), mails=[2]))
        app.create_order(db, new_order(model("메일 없는 모델")))
    page.asked = []
    page.on("dialog", lambda dialog: (page.asked.append(dialog.message), dialog.accept()))
    watch(page)
    page.set_viewport_size({"width": 1366, "height": 768})

    def visit(route):
        page.goto("about:blank")
        page.goto(f"{web}/#{route}")
        expect(page.locator("#app h1, .mailbar").first).to_be_visible()

    page.visit = visit
    yield page
    assert not page.errors


def window(desk):
    return desk.locator("#productDialog")


def field(desk, name):
    return window(desk).locator(f"[name={name}]")


def said(desk):
    return window(desk).locator("form [role=status]")


def body(desk):
    return window(desk).locator(".besideLetter")


def send(desk):
    window(desk).locator("[type=submit]").click()


def products(desk):
    return desk.locator("#products tbody [data-open]")


def scroll(desk, top=None):
    """메일을 그 자리로 내리거나, 지금 자리를 돌려준다."""
    if top is not None:
        body(desk).evaluate("(el, top) => el.scrollTop = top", top)
        settle(desk)
    return body(desk).evaluate("el => el.scrollTop")


def start(desk):
    """견적요청에서 [＋ 제품 등록]을 연다."""
    desk.visit("quote/1")
    desk.locator("#products .newProduct").click()
    expect(body(desk).locator("article")).to_contain_text("원본 본문")


@both
def test_read_and_write(desk):
    """원본이 먼저 보이고 이은 메일로 바꿔 본다. 메일마다 읽던 자리가 남고, 링크는 새 탭으로 열며, 그동안 적던 값은 그대로다."""
    start(desk)
    expect(field(desk, "name")).to_be_focused()
    pick = window(desk).get_by_label("메일 고르기")
    expect(pick.locator("option")).to_have_text(["원본 메일 · 제어 <견적>", "연결 메일 · 추가 도면"])
    field(desk, "name").fill("적던 보드")
    assert scroll(desk, 300) == 300
    pick.select_option("2")
    expect(body(desk).locator("article")).to_contain_text("추가 본문")
    assert scroll(desk) == 0 and scroll(desk, 150) == 150
    pick.select_option("1")
    expect(body(desk).locator("article")).to_contain_text("원본 본문")
    settle(desk)
    assert scroll(desk) == 300
    pick.select_option("2")
    settle(desk)
    assert scroll(desk) == 150 and window(desk).locator(".formBody").evaluate("el => el.scrollTop") == 0

    for name, address in (("visitor@example.test", "#all?addr=visitor"), ("메일에서 보기 ↗", "#mail/2")):
        with desk.expect_popup() as popup:
            body(desk).get_by_role("link", name=name).first.click()
        assert address in popup.value.url
        popup.value.close()
    body(desk).locator("[data-view]").click()
    expect(desk.locator("dialog.viewer pre")).to_have_text("제어 10")
    desk.keyboard.press("Escape")
    expect(desk.locator("dialog.viewer")).to_be_hidden()
    expect(field(desk, "name")).to_have_value("적던 보드")

    scroll(desk, 150)
    # 창을 닫았다 열어도 같은 견적요청이면 보던 메일과 자리가 남고, 다른 업무에서는 처음부터 보인다.
    window(desk).get_by_role("button", name="취소").click()
    desk.locator('[data-open="1"]').click()
    expect(pick).to_have_value("2")
    settle(desk)
    assert scroll(desk) == 150
    desk.keyboard.press("Escape")
    expect(window(desk)).to_be_hidden()
    desk.evaluate("location.hash = 'quotes/o1'")
    # 앞 견적요청의 표에도 [data-open="1"]이 있으므로 발주가 그려진 뒤에 누른다.
    expect(desk.locator("#app h2").first).to_contain_text("SO-")
    desk.locator('[data-open="1"]').click()
    expect(window(desk)).to_be_visible()
    expect(window(desk).locator(".besideTop")).to_have_text("연결 메일 · 추가 도면")
    expect(pick).to_have_count(0)
    settle(desk)
    assert scroll(desk) == 0


@both
def test_order_model(desk, db):
    """발주의 신규 모델은 이은 메일을 보며 사양을 채우고, 저장하면 지금처럼 닫힌다. 메일이 없는 발주는 메일 없는 창이다."""
    desk.visit("quotes/o1")
    desk.locator('[data-open="1"]').click()
    expect(body(desk).locator("article")).to_contain_text("추가 본문")
    field(desk, "width").fill("50")
    field(desk, "height").fill("40")
    send(desk)
    expect(window(desk)).to_be_hidden()
    expect(desk.locator("#products [role=status]")).to_have_text("제품을 저장했습니다.")
    assert db.execute("SELECT spec->>'width' FROM order_model WHERE id=1").fetchone() == ("50",)

    desk.visit("quotes/o2")
    desk.locator('[data-open="2"]').click()
    expect(window(desk).locator(".besideMail")).to_have_count(0)
    assert window(desk).bounding_box()["width"] == 640
    field(desk, "material").fill("로저스")
    window(desk).get_by_role("button", name="초기화").click()
    expect(field(desk, "material")).to_have_value("FR-4")
    # 다른 화면에서 연 창에는 메일도 [초기화]도 없다.
    desk.visit("products")
    desk.locator("#app .newProduct").click()
    expect(window(desk)).to_be_visible()
    expect(window(desk).locator(".besideMail, .reset")).to_have_count(0)
    assert window(desk).bounding_box()["width"] == 640


@both
def test_one_after_another(desk, db):
    """창을 닫지 않고 두 제품을 이어서 등록한다. 뒤의 표에 바로 들어가고 메일의 자리, 적은 값, 적던 메모가 남는다. 빠르게 두 번 눌러도 하나다."""
    desk.visit("quote/1")
    before = products(desk).count()
    desk.locator("#memoText").fill("적던 메모")
    desk.locator("#products .newProduct").click()
    expect(body(desk).locator("article")).to_be_visible()
    scroll(desk, 300)
    field(desk, "name").fill("첫 보드")
    field(desk, "material").fill("로저스")
    window(desk).locator("[type=submit]").dblclick()
    expect(said(desk)).to_have_text("등록되었습니다.")
    expect(said(desk)).to_be_in_viewport(ratio=1)
    expect(products(desk)).to_have_count(before + 1)
    expect(desk.locator("#products > [role=status]")).to_have_text("제품을 등록하고 요청에 추가했습니다.")
    expect(field(desk, "name")).to_be_focused()
    assert field(desk, "name").evaluate("el => el.value.slice(el.selectionStart, el.selectionEnd)") == "첫 보드"
    expect(window(desk).locator(".sameName")).to_contain_text("같은 이름의 제품이 있습니다.")
    # 알림 상자가 눌려 글이 잘리지 않는다.
    assert window(desk).locator(".sameName").evaluate("el => el.scrollHeight - el.clientHeight") <= 0
    expect(field(desk, "material")).to_have_value("로저스")
    settle(desk)
    assert scroll(desk) == 300

    desk.keyboard.type("둘째 보드")
    expect(said(desk)).to_be_empty()
    expect(window(desk).locator(".sameName")).to_be_empty()
    desk.keyboard.press("Enter")
    expect(said(desk)).to_have_text("등록되었습니다.")
    expect(products(desk)).to_have_count(before + 2)
    settle(desk)
    assert scroll(desk) == 300
    window(desk).get_by_role("button", name="취소").click()
    expect(products(desk).filter(has_text="보드")).to_have_count(2)
    expect(desk.locator("#memoText")).to_have_value("적던 메모")
    assert db.execute("SELECT name,material FROM product WHERE name LIKE '%% 보드' ORDER BY id DESC LIMIT 2").fetchall() == [("둘째 보드", "로저스"), ("첫 보드", "로저스")]
    assert desk.asked == []


def opened(desk, copy):
    """새 등록이나 복사 창을 열고, 보낸 저장과 저장 단추에 온 클릭의 detail을 모은다."""
    desk.visit("quote/1")
    desk.locator('[data-copy="1"]' if copy else "#products .newProduct").click()
    expect(body(desk).locator("article")).to_be_visible()
    sent = []
    desk.on("request", lambda request: sent.append(request) if request.url.endswith("/quote-items") else None)
    desk.evaluate("""() => {
        window.clicks = []
        document.addEventListener('click', event => {if (event.target.matches('#productDialog [type=submit]')) clicks.push(event.detail)}, true)
    }""")
    field(desk, "name").fill("새 보드")
    return sent


def stored(db):
    return db.execute("""SELECT (SELECT count(*) FROM product WHERE name='새 보드'),
                                (SELECT count(*) FROM quote_item WHERE quote_id=1 AND spec->>'name'='새 보드')""").fetchone()


@both
@pytest.mark.parametrize("copy", [False, True], ids=["new", "copy"])
def test_double_click_after_saved(desk, db, copy):
    """더블클릭 사이에 저장과 다시 그리기가 끝나 단추가 다시 켜져도 하나만 저장한다. 따로 누르면 같은 이름으로 하나 더 등록한다."""
    sent = opened(desk, copy)
    button = window(desk).locator("[type=submit]")
    spot = button.bounding_box()
    x, y = spot["x"] + spot["width"] / 2, spot["y"] + spot["height"] / 2
    desk.mouse.move(x, y)
    desk.mouse.down()
    desk.mouse.up()
    expect(said(desk)).to_have_text("등록되었습니다.")
    expect(button).to_be_enabled()
    desk.mouse.down(click_count=2)
    desk.mouse.up(click_count=2)
    settle(desk)
    assert desk.evaluate("clicks") == [1, 2]
    assert len(sent) == 1 and stored(db) == (1, 1)
    expect(said(desk)).to_have_text("등록되었습니다.")
    button.click()
    expect(products(desk).filter(has_text="새 보드")).to_have_count(2)
    assert len(sent) == 2 and stored(db) == (2, 2)


@both
@pytest.mark.parametrize("copy", [False, True], ids=["new", "copy"])
def test_held_enter(desk, db, copy):
    """Enter를 누르고 있어도 하나만 저장한다. 떼었다가 다시 누르면 하나 더 등록한다. 특이사항에서는 줄이 이어서 바뀐다."""
    sent = opened(desk, copy)
    field(desk, "name").focus()
    desk.keyboard.down("Enter")
    expect(said(desk)).to_have_text("등록되었습니다.")
    expect(field(desk, "name")).to_be_focused()
    for _ in range(3):
        desk.keyboard.down("Enter")
    window(desk).locator("[type=submit]").focus()
    desk.keyboard.down("Enter")
    settle(desk)
    desk.keyboard.up("Enter")
    assert len(sent) == 1 and stored(db) == (1, 1)
    field(desk, "name").press("Enter")
    expect(products(desk).filter(has_text="새 보드")).to_have_count(2)
    assert len(sent) == 2 and stored(db) == (2, 2)
    field(desk, "note").fill("")
    field(desk, "note").focus()
    desk.keyboard.down("Enter")
    desk.keyboard.down("Enter")
    desk.keyboard.up("Enter")
    expect(field(desk, "note")).to_have_value("\n\n")


def test_long_title(desk, db):
    """메일이 한 통이고 제목이 아주 길어도 두 줄까지만 보여 본문을 읽을 자리가 남는다."""
    title = "아주 긴 제목 " * 120
    db.execute("UPDATE mail SET title=%s WHERE id=2", (title,))
    desk.set_viewport_size({"width": 900, "height": 700})
    desk.visit("quotes/o1")
    desk.locator('[data-open="1"]').click()
    expect(body(desk).locator("article")).to_be_visible()
    heading = window(desk).locator(".besideTop b")
    assert heading.bounding_box()["height"] < 60 and body(desk).bounding_box()["height"] > 120
    assert title.strip() in heading.get_attribute("title")


@both
def test_reset(desk):
    """[초기화]는 양식만 처음 연 때로 되돌린다. 등록, 복사, 수정에서 모두 그렇고 등록한 제품과 메일의 자리는 그대로다."""
    start(desk)
    first = window(desk).locator("form").evaluate("form => JSON.stringify([...new FormData(form)])")
    back = window(desk).get_by_role("button", name="초기화")
    scroll(desk, 300)
    field(desk, "name").fill("새 보드")
    field(desk, "type").select_option("수정")
    field(desk, "array_none").check()
    window(desk).locator(".moreSpecs summary").click()
    field(desk, "drill_holes").fill("1")
    send(desk)
    expect(said(desk)).to_have_text("등록되었습니다.")
    back.click()
    assert window(desk).locator("form").evaluate("form => JSON.stringify([...new FormData(form)])") == first
    expect(said(desk)).to_be_empty()
    expect(window(desk).locator(".sameName")).to_be_empty()
    expect(field(desk, "drill_holes")).to_be_hidden()
    expect(field(desk, "name")).to_be_focused()
    expect(products(desk).filter(has_text="새 보드")).to_have_count(1)
    assert scroll(desk) == 300
    window(desk).get_by_role("button", name="취소").click()
    # 되돌린 뒤에도 그대로 저장된다.
    row = desk.locator("#products tbody tr", has_text="새 보드")
    row.locator("[data-open]").click()
    field(desk, "name").fill("바꾼 이름")
    back.click()
    expect(field(desk, "name")).to_have_value("새 보드")
    expect(field(desk, "type")).to_have_value("수정")
    field(desk, "thickness").fill("2")
    send(desk)
    expect(window(desk)).to_be_hidden()
    expect(row).to_contain_text("두께 2 mm")
    row.locator(".copy").click()
    field(desk, "name").fill("복사한 이름")
    back.click()
    expect(field(desk, "name")).to_have_value("새 보드")
    expect(field(desk, "thickness")).to_have_value("2")
    expect(field(desk, "type")).to_have_value("신규")


@both
def test_not_saved(desk, db):
    """거절되면 까닭을 보이고 메일의 자리와 적은 값이 남아 다시 저장할 수 있다."""
    start(desk)
    scroll(desk, 300)
    field(desk, "name").fill("새 보드")
    desk.route("**/quote-items", lambda route: route.fulfill(status=409, json={"message": "지금은 저장할 수 없습니다."}))
    send(desk)
    expect(said(desk)).to_have_text("지금은 저장할 수 없습니다.")
    expect(field(desk, "name")).to_have_value("새 보드")
    assert scroll(desk) == 300
    desk.unroute_all()
    send(desk)
    expect(said(desk)).to_have_text("등록되었습니다.")
    assert db.execute("SELECT count(*) FROM product WHERE name='새 보드'").fetchone() == (1,)


@both
@pytest.mark.parametrize("reached", [True, False], ids=["stored", "lost"])
def test_no_answer(desk, db, reached):
    """답을 받지 못하면 뒤의 표를 새로 그리고 알린다. 등록됐으면 같은 이름 알림이 보인다. 스스로 다시 보내지 않는다."""
    start(desk)
    count, sent = products(desk).count(), []
    scroll(desk, 300)
    field(desk, "name").fill("새 보드")
    field(desk, "min_drill").evaluate("el => {el.closest('details').open = true; el.scrollIntoView()}")

    def cut(route):
        sent.append(1)
        if reached:
            route.fetch()
        route.abort()

    desk.route("**/quote-items", cut)
    send(desk)
    expect(said(desk)).to_have_text(UNSURE)
    expect(window(desk).locator("[type=submit]")).to_be_enabled()
    expect(products(desk)).to_have_count(count + reached)
    same = window(desk).locator(".sameName")
    if reached:
        expect(same.locator(".hit")).to_have_count(1)
        expect(same).to_be_in_viewport()
    else:
        expect(same).to_be_empty()
    expect(field(desk, "name")).to_have_value("새 보드")
    settle(desk)
    assert scroll(desk) == 300 and sent == [1]


@both
@pytest.mark.parametrize("answered", [True, False])
def test_not_read_again(desk, db, answered):
    """저장한 뒤 자료를 다시 읽지 못하면 단추를 켜지 않아 하나 더 만들지 않는다. [초기화]로도 풀리지 않는다."""
    start(desk)
    field(desk, "name").fill("새 보드")
    desk.route("**/products", lambda route: route.fulfill(status=503))
    if not answered:
        desk.route("**/quote-items", lambda route: (route.fetch(), route.abort()))
    send(desk)
    expect(said(desk)).to_have_text("저장했습니다. 최신 내용을 불러오지 못했으니 새로고침해 확인해 주세요." if answered else "새로고침 후 저장 여부를 확인해 주세요.")
    expect(window(desk).locator("[type=submit]")).to_be_disabled()
    expect(window(desk).get_by_role("button", name="초기화")).to_be_disabled()
    field(desk, "name").press("Enter")
    settle(desk)
    assert db.execute("SELECT count(*) FROM product WHERE name='새 보드'").fetchone() == (1,)
    window(desk).get_by_role("button", name="취소").click()
    expect(window(desk)).to_be_hidden()


@both
def test_window_stays_only_for_this_save(desk):
    """창은 이 저장이 다시 그리는 동안에만 남는다. 그사이 다른 화면으로 가면 닫히고, 끝난 뒤 다른 까닭으로 그려도 닫힌다."""
    start(desk)
    field(desk, "name").fill("새 보드")
    hold_reads(desk)
    send(desk)
    reading(desk)
    desk.evaluate("location.hash = 'orders/1'")
    finish(desk, 4)
    expect(desk.locator("h1")).to_have_text("발주 상세")
    expect(window(desk)).to_be_hidden()
    assert desk.asked == ["‘새 보드’ 제품을 등록하고 요청에 추가했습니다."]

    start(desk)
    field(desk, "name").fill("다른 보드")
    send(desk)
    expect(said(desk)).to_have_text("등록되었습니다.")
    desk.evaluate("window.onhashchange()")
    expect(window(desk)).to_be_hidden()


@both
def test_busy_while_saving(desk):
    """답을 기다리는 동안 메일을 보거나 다음 것을 적고 있으면 초점을 옮기지 않는다. [초기화]는 누를 수 없다."""
    start(desk)
    field(desk, "name").fill("새 보드")
    held = hold(desk, "**/quote-items")
    send(desk)
    wait_for(desk, held)
    expect(window(desk).get_by_role("button", name="초기화")).to_be_disabled()
    body(desk).focus()
    held.pop().continue_()
    expect(said(desk)).to_have_text("등록되었습니다.")
    expect(body(desk)).to_be_focused()
    send(desk)
    wait_for(desk, held)
    field(desk, "name").fill("다음 보드")
    field(desk, "note").fill("적는 중")
    held.pop().continue_()
    expect(said(desk)).to_have_text("등록되었습니다.")
    expect(field(desk, "note")).to_be_focused()
    expect(field(desk, "name")).to_have_value("다음 보드")


@both
def test_letter_not_read(desk):
    """메일을 읽지 못하면 왼쪽에만 알리고 등록은 된다. 다시 시도하면 적던 값을 두고 메일이 보인다."""
    desk.visit("quote/1")
    desk.route("**/messages/staff/1", lambda route: route.fulfill(status=503))
    desk.locator("#products .newProduct").click()
    expect(body(desk).locator("[role=alert]")).to_be_visible()
    field(desk, "name").fill("새 보드")
    send(desk)
    expect(said(desk)).to_have_text("등록되었습니다.")
    desk.unroute_all()
    body(desk).get_by_role("button", name="다시 시도").click()
    expect(body(desk).locator("article")).to_contain_text("원본 본문")
    expect(field(desk, "name")).to_have_value("새 보드")


@pytest.mark.parametrize("size", [(1366, 768), (1920, 1080), (1024, 768), (900, 700)], ids=str)
def test_fits(desk, size):
    """창이 넘치지 않고 저장 단추가 늘 보인다. 두 칸은 따로 움직이고, 어느 칸으로 가도 아래의 단추에 가리지 않는다."""
    width, height = size
    desk.set_viewport_size({"width": width, "height": height})
    start(desk)
    form, sheet_body = window(desk).locator("form"), window(desk).locator(".formBody")
    for part in (window(desk), form, sheet_body, body(desk)):
        assert part.evaluate("el => el.scrollWidth - el.clientWidth") <= 0
    assert window(desk).evaluate("el => el.scrollHeight - el.clientHeight") <= 0
    box = window(desk).bounding_box()
    assert box["x"] >= 0 and box["y"] >= 0 and box["x"] + box["width"] <= width and box["y"] + box["height"] <= height
    mail, sheet = window(desk).locator(".besideMail").bounding_box(), form.bounding_box()
    assert (mail["x"] + mail["width"] <= sheet["x"] + 1) if width >= 1024 else (mail["y"] + mail["height"] <= sheet["y"] + 1)
    assert body(desk).bounding_box()["height"] > 150
    window(desk).locator(".moreSpecs summary").click()
    foot = window(desk).locator(".formFoot")
    for control in form.locator("input:enabled, select:enabled:not([tabindex]), textarea").all():
        control.focus()
        expect(window(desk).locator("[type=submit]")).to_be_in_viewport(ratio=1)
        spot = control.bounding_box()
        # 여러 줄을 적는 칸은 브라우저가 적을 줄까지만 옮긴다.
        shown = min(spot["height"], 40)
        assert sheet["y"] <= spot["y"] + 1 and spot["y"] + shown <= foot.bounding_box()["y"] + 1
    assert sheet_body.evaluate("el => el.scrollTop") > 0 and scroll(desk) == 0


@both
def test_keyboard(desk):
    """키보드만으로 메일을 고르고 내려 읽고, 양식으로 돌아와 저장하고, Esc로 닫는다."""
    start(desk)
    desk.keyboard.press("Shift+Tab")
    while body(desk).evaluate("el => el.contains(document.activeElement) && el !== document.activeElement"):
        desk.keyboard.press("Shift+Tab")
    expect(body(desk)).to_be_focused()
    desk.keyboard.press("PageDown")
    desk.wait_for_function("document.querySelector('.besideLetter').scrollTop > 100")
    desk.keyboard.press("Shift+Tab")
    expect(window(desk).get_by_label("메일 고르기")).to_be_focused()
    desk.keyboard.press("ArrowDown")
    expect(body(desk).locator("article")).to_contain_text("추가 본문")
    for _ in range(20):
        if field(desk, "name").evaluate("el => el === document.activeElement"):
            break
        desk.keyboard.press("Tab")
    desk.keyboard.type("새 보드")
    desk.keyboard.press("Enter")
    expect(said(desk)).to_have_text("등록되었습니다.")
    desk.keyboard.press("Escape")
    expect(window(desk)).to_be_hidden()
