"""PC와 큰 화면의 폭. 표는 넓게, 글과 입력 양식은 정한 폭까지만 넓어지고 창 크기를 바꿔도 하던 일이 남는다. 기준은 docs/design-system.md 6~8절이다."""
import pytest

import samples
from virtual_mail import STAFF

expect = pytest.importorskip("playwright.sync_api").expect

from test_mail_browser import virtual  # noqa: E402,F401
from test_product_dialog import page  # noqa: E402,F401
from test_virtual_mail import draft, enabled, read  # noqa: E402,F401

pytestmark = pytest.mark.browser
# 1263px은 1280px 창에서 세로 스크롤 막대를 뺀 폭이다.
WIDTHS = (1023, 1024, 1025, 1263, 1366, 1439, 1440, 1441, 1919, 1920, 1921, 2560, 3840)
LISTS = ("mail", "tags", "quotes", "estimates", "orders", "specs", "customers", "products")
MEASURE = """() => {
    const app = document.querySelector('#app'), seen = el => el.getClientRects().length > 0
    const across = (selector, skip) => Math.max(0, ...[...app.querySelectorAll(selector)].filter(el => seen(el) && !el.closest(skip)).map(el => el.getBoundingClientRect().width))
    const page = document.documentElement, left = el => Math.round(el.getBoundingClientRect().left)
    return {
        over: page.scrollWidth - page.clientWidth,
        cut: [...app.querySelectorAll('section,.itemTable,.sheetScroll')].filter(el => seen(el) && el.scrollWidth > el.clientWidth + 1).map(el => el.className || el.tagName),
        text: across('article', 'none'), form: across('input,textarea', '.sheet,.specPaper'),
        aligned: left(app) === left(document.querySelector('nav,body > a')), wide: app.getBoundingClientRect().width,
        buttons: [...app.querySelectorAll('button')].filter(seen).map(el => el.textContent.trim()),
    }
}"""


@pytest.fixture
def desk(page, web, db):  # noqa: F811
    with db.transaction():
        samples.insert(db)

    def visit(route, start="#"):
        page.goto("about:blank")
        page.goto(f"{web}/{start}{route}")
        expect(page.locator("#app h1, .mailbar").first).to_be_visible()

    page.visit, page.base = visit, web
    return page


@pytest.fixture
def long_mail(virtual, desk):  # noqa: F811
    """가상 고객이 보낸 긴 메일. 이 고객의 메일함에 메일이 열둘 있다."""
    url = desk.base + "/messages/a@example.test"
    for n in range(11):
        read(url, draft(title=f"문의 {n}", files=[]))
    return read(url, draft(title="긴 문의", body="센서 보드 견적을 부탁드립니다.\n" * 80, files=[]))


def test_every_width(long_mail, desk, db):
    """폭마다 페이지가 옆으로 밀리지 않고, 글과 입력칸은 정한 폭을 넘지 않는다. 1280px 창부터 목록과 견적서 표가 다 보인다."""
    drafted = db.execute("SELECT max(id) FROM estimate").fetchone()[0]
    mail = db.execute("SELECT mid FROM mailbox_entry WHERE mailbox='staff' AND NOT sent ORDER BY mid DESC LIMIT 1").fetchone()[0]
    wrong = []
    guest = "guest?box=a@example.test#"
    for route, start in (*((name, "#") for name in (*LISTS, f"mail/{mail}", "write", "orders/1", "orders/new", "products/1", f"estimates/{drafted}", "process", "specs/1")),
                         (f"sent/{long_mail}", guest), ("write", guest)):
        desk.visit(route, start)
        desk.wait_for_load_state("networkidle")
        buttons = None
        for width in WIDTHS:
            desk.set_viewport_size({"width": width, "height": 900})
            now = desk.evaluate(MEASURE)
            buttons = buttons or now["buttons"]
            full = route == "process" or route.startswith("estimates/")
            checks = {
                "페이지가 옆으로 밀림": now["over"] > 0,
                "단추가 달라짐": now["buttons"] != buttons,
                "표가 가려짐": width >= 1263 and now["cut"],
                "글이 넓음": width >= 1024 and now["text"] > 800,
                "입력칸이 넓음": width >= 1024 and now["form"] > 760,
                "화면 폭": width >= 1024 and now["wide"] != (width - 64 if full else min(width - 64, 1600)),
                "메뉴와 어긋남": not full and not now["aligned"],
            }
            wrong += [(start + route, width, name, now["cut"]) for name, bad in checks.items() if bad]
    assert not wrong


def test_resize_keeps_work(desk, db):
    """창 크기를 바꿔도 적던 값과 고른 칸이 남고, 고른 칸의 테두리가 칸을 따라간다."""
    desk.visit(f"estimates/{db.execute('SELECT max(id) FROM estimate').fetchone()[0]}")
    notice, cell = desk.locator("#sheetForm [name=notice]"), desk.locator(".grid tbody tr").nth(1).locator("[data-key=model]")
    notice.fill("적던 안내")
    cell.click()
    for width in (3840, 1920, 1280, 1000, 1440):
        desk.set_viewport_size({"width": width, "height": 900})
        expect(notice).to_have_value("적던 안내")
        desk.wait_for_function("""cell => {
            const a = cell.getBoundingClientRect(), b = document.querySelector('.gridRange').getBoundingClientRect()
            return ['left', 'top', 'right', 'bottom'].every(side => Math.abs(a[side] - b[side]) <= 2)
        }""", arg=cell.element_handle())


def test_low_window(desk):
    """낮은 창에서도 메일 목록과 본문이 따로 움직이고, 저장하는 단추까지 갈 수 있다."""
    desk.set_viewport_size({"width": 1366, "height": 500})
    desk.visit("mail")
    desk.locator(".mailbox .item").first.click()
    listed, opened = desk.locator("main > section").first, desk.locator("main > section.detail")
    expect(opened.locator("article")).to_be_visible()
    opened.hover()
    desk.mouse.wheel(0, 300)
    desk.wait_for_function("el => el.scrollTop > 0", arg=opened.element_handle())
    assert listed.evaluate("el => el.scrollTop") == 0
    desk.visit("products")
    desk.locator(".newProduct").click()
    save = desk.locator("#productDialog .productActions button").last
    save.scroll_into_view_if_needed()
    expect(save).to_be_in_viewport(ratio=1)


def test_guest_reads_apart(long_mail, desk):
    """가상 고객 메일함에서도 긴 본문을 끝까지 내려 읽는 동안 목록과 페이지가 움직이지 않는다."""
    for width, height in ((1024, 768), (1366, 768), (1920, 1080)):
        desk.set_viewport_size({"width": width, "height": height})
        desk.visit(f"sent/{long_mail}", "guest?box=a@example.test#")
        listed, opened = desk.locator("main > section").first, desk.locator("main > section.detail")
        opened.locator("article").wait_for()
        opened.hover()
        desk.mouse.wheel(0, 20000)
        desk.wait_for_function("el => el.scrollTop > 0 && el.scrollTop + el.clientHeight >= el.scrollHeight - 1", arg=opened.element_handle())
        desk.mouse.wheel(0, 500)
        expect(desk.locator(".item.active")).to_be_in_viewport(ratio=1)
        assert (listed.evaluate("el => el.scrollTop"), desk.evaluate("scrollY")) == (0, 0)
        listed.hover()
        desk.mouse.wheel(0, 200)
        desk.wait_for_function("el => el.scrollTop > 0", arg=listed.element_handle())
