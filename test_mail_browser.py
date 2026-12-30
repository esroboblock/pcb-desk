"""메일 화면. 메일함에서 찾아 읽고, 업무로 넘어가고, 첨부를 보고, 지우고, 다른 탭이 보낸 메일을 받는 흐름."""
import base64

import pytest

import app
from conftest import handoff_data
import identity
import mail_sync

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import hold, settle  # noqa: E402
from test_mail_sync import CHANNEL, LETTER, external, sent_letter, submit  # noqa: E402,F401
from test_order import model, new_order  # noqa: E402
from test_preview import xlsx  # noqa: E402
from test_product_dialog import page  # noqa: E402,F401
from test_virtual_mail import draft, enabled, read  # noqa: E402,F401

pytestmark = pytest.mark.browser
both = pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
FILES = [("그림.png", PNG), ("깨진.png", PNG[:20]), ("목록.txt", "제어 10".encode()), ("설치.exe", b"MZ"), ("도면.bin", b"\0"),
         ("사양.xlsx", xlsx('<c r="A1" t="str"><v>제어</v></c><c r="C2" t="str"><v>끝</v></c>', sheets=2, after='<mergeCell ref="A1:B1"/>'))]


@pytest.fixture
def desk(page, web, db):  # noqa: F811
    """메일 1은 고객사 1의 견적요청이 되었고 견적서 1과 발주 1에도 이어져 있다. 메일 2는 아직 등록하지 않은 고객사 1의 메일이다.

    메일 3은 첨부가 여섯인 바깥 메일이다. 물음에는 page.agree대로 답하고 뜬 글과 화면 오류를 모아 둔다.
    """
    db.execute("INSERT INTO mail(sender,sender_company_id,title,body,type) VALUES ('둘째 담당',1,'<새> 문의','센서 5개','수정')")
    app.create_estimate(db, handoff_data(db, 1))
    with db.transaction():
        app.create_order(db, new_order(model("제어", 1, 10), mails=[1]))
    assert mail_sync.register(db, **dict(LETTER, title="바깥 문의", files=FILES)) == 3
    page.agree, page.asked = True, []

    def answer(dialog):
        page.asked.append(dialog.message)
        dialog.accept() if page.agree else dialog.dismiss()

    page.on("dialog", answer)
    watch(page)

    def visit(route):
        page.goto("about:blank")
        page.goto(f"{web}/#{route}")
        expect(page.locator("#app h1, .mailbar").first).to_be_visible()

    page.visit, page.base = visit, web
    yield page
    assert not page.errors


def watch(tab):
    tab.errors = []
    tab.on("pageerror", lambda error: tab.errors.append(str(error)))
    tab.set_default_timeout(8000)


def new_tab(page):  # noqa: F811
    with page.expect_popup() as popup:
        page.evaluate("void open('about:blank')")
    watch(popup.value)
    return popup.value


def listen(page):  # noqa: F811
    """다른 탭의 알림을 기다릴 준비를 한다. 화면보다 나중에 듣기 시작하므로 heard가 끝나면 화면도 이미 받았다."""
    page.evaluate("""()=>{
      window.heard=false
      const sent=new BroadcastChannel('mail:'+new URL('./',location.href).pathname)
      sent.onmessage=()=>{window.heard=true;sent.close()}
    }""")


def heard(page):  # noqa: F811
    page.wait_for_function("heard")
    settle(page)


def permit(monkeypatch, *permissions):
    monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(identity.DEFAULT_USER.actor_id, "사용자", set(permissions)))


def items(page):  # noqa: F811
    return page.locator(".results .item")


@both
def test_find_and_read(desk):
    """직원의 목록은 서버에서 찾고 본문을 따로 읽지 않는다. 찾기와 거르기는 주소에 남고, 다른 메일을 열어도 찾던 목록이 그대로다."""
    read = []
    desk.on("request", lambda request: read.append(request.url.split("/messages/")[-1]))
    desk.visit("mail")
    expect(desk.locator(".detail")).to_have_text("메일을 선택하세요.")
    expect(items(desk)).to_have_count(3)
    expect(desk.locator(".filter")).to_have_text(["전체 3", "미등록 2", "등록 완료 1"])
    expect(items(desk).filter(has_text="바깥 문의").get_by_label("첨부")).to_have_text("📎")
    expect(items(desk).get_by_text("안 읽음")).to_have_count(3)
    desk.locator(".search input").fill("센서")
    expect(items(desk)).to_have_count(1)
    items(desk).click()
    expect(desk.locator("article")).to_have_text("센서 5개")
    expect(desk.locator(".detail h2")).to_have_text("<새> 문의")
    expect(desk.locator(".detail")).to_contain_text("구분　수정")
    expect(desk.locator('.detail > a[href="#customers/1"]')).to_contain_text("테스트 전자")
    expect(items(desk)).not_to_contain_text("안 읽음")
    expect(desk.locator(".search input")).to_have_value("센서")
    desk.locator(".search input").fill("")
    desk.locator('.filter[value="등록 완료"]').click()
    expect(items(desk)).to_have_count(1)
    expect(items(desk)).to_contain_text("견적 요청")
    expect(desk.locator("article")).to_have_text("센서 5개")
    desk.reload()
    expect(items(desk)).to_have_count(1)
    assert "staff/bodies" not in read


@both
def test_to_the_work(desk, db):
    """이은 견적과 수주로 간다. 접수한 메일에서는 접수 칸이 접혀 있고, 이미 이은 발주가 있으면 새로 올리는 대신 그 발주로 간다. 고른 고객사는 발주로 넘어간다."""
    number, = db.execute("SELECT number FROM quote").fetchone()
    assert number is None
    number = "초안 #1"
    desk.visit("mail/1")
    links = desk.locator(".linkedWork a")
    expect(links).to_have_count(2)
    assert [link.get_attribute("href") for link in links.all()] == ["#quote/1", "#orders/1"]
    expect(links.first).to_contain_text(number)
    desk.get_by_role("button", name="견적·수주 접수").click()
    expect(desk.locator("#register")).to_be_hidden()
    expect(desk.locator("#receive")).to_be_hidden()
    expect(desk.locator('.mailEntry a[href="#orders/1"]')).to_be_visible()
    links.first.click()
    expect(desk.locator('#linkedMails [data-mail="1"]')).to_contain_text("원본 메일")

    desk.visit("mail/2")
    expect(desk.locator(".linkedWork")).to_contain_text("아직 없습니다.")
    desk.locator("#register").click()
    settle(desk)
    assert desk.asked == [] and desk.locator("#customer").evaluate("select => select.matches(':invalid')")
    desk.locator("#customer").select_option("2")
    desk.locator("#receive").click()
    expect(desk.locator("#orderOwner b")).to_have_text("고객사　다른 고객")
    desk.go_back()
    desk.locator("#customer").select_option("1")
    desk.locator("#register").click()
    expect(desk.locator('.detail a[href="#quote/2"]')).to_be_visible()
    expect(desk.locator("#customer")).to_be_hidden()
    expect(desk.locator("#receive")).to_be_enabled()
    assert db.execute("SELECT customer_id FROM quote WHERE id=2").fetchone() == (1,)


@pytest.mark.parametrize("rights", [(), ("quotes",), ("orders",), ("mail",)], ids=" ".join)
def test_permissions(external, desk, monkeypatch, rights):  # noqa: F811
    """권한이 없으면 누를 수 없고, 삭제는 영향만 조회한다."""
    permit(monkeypatch, *rights)
    desk.visit("mail/3")
    expect(desk.locator("article")).to_have_text("본문")
    for selector, enabled in (("#customer", {"quotes", "orders"} & set(rights)), ("#register", "quotes" in rights), ("#receive", "orders" in rights)):
        expect(desk.locator(selector)).to_be_enabled(enabled=bool(enabled))
    writer = int("mail" in rights)
    expect(desk.locator('a[href="#write"]')).to_have_count(writer)
    expect(desk.locator('a[href="#reply/3"]')).to_have_count(writer)
    expect(desk.locator(".mailbar small")).to_have_text("외부 발송 요청" if writer else "메일 조회 전용")
    expect(desk.locator(".deleteRecord")).to_have_text("메일 삭제" if writer else "메일 삭제 영향 조회")
    desk.locator(".deleteRecord").click()
    expect(desk.locator("#deleteDialog .confirmDelete")).to_have_count(writer)
    if not writer:
        desk.visit("reply/3")
        expect(desk.locator(".detail")).to_have_text("메일 조회 전용")
        desk.visit("write")
        expect(desk.locator(".detail")).to_have_text("메일 조회 전용")


@both
def test_attachments(desk):
    """그림, 글자, 엑셀은 창과 새 탭에서 본다. 실행 파일은 받지도 못하고, 모르는 종류는 내려받기만 한다."""
    desk.visit("mail/3")
    row = {name: desk.locator(".file").filter(has_text=name) for name, _ in FILES}
    viewer = desk.locator("dialog.viewer")
    expect(row["설치.exe"].locator("[role=note]")).to_have_text("실행 파일이라 받거나 볼 수 없습니다.")
    expect(row["설치.exe"].locator("a,button")).to_have_count(0)
    expect(row["도면.bin"].locator("button")).to_have_count(0)
    expect(row["도면.bin"].locator("a[download]")).to_have_count(1)

    row["그림.png"].locator("button").click()
    expect(viewer.locator("h2")).to_have_text("그림.png")
    expect(viewer.locator("img")).to_have_js_property("complete", True)
    assert viewer.locator("img").evaluate("img => img.naturalWidth")
    desk.keyboard.press("Escape")
    expect(viewer).to_be_hidden()
    row["깨진.png"].locator("button").click()
    expect(viewer.locator(".shown")).to_contain_text("그림이 깨져 볼 수 없습니다.")
    viewer.get_by_role("button", name="닫기").click()

    row["사양.xlsx"].locator("button").click()
    tabs = viewer.locator(".sheetTabs button")
    expect(tabs).to_have_count(2)
    expect(tabs.first).to_have_attribute("aria-pressed", "true")
    expect(viewer.locator("tbody tr").first.locator("td")).to_have_text(["제어", ""])
    expect(viewer.locator("tbody td").first).to_have_attribute("colspan", "2")
    expect(viewer.locator("thead th")).to_have_text(["", "A", "B", "C"])
    tabs.last.click()
    expect(tabs.first).to_have_attribute("aria-pressed", "false")
    desk.evaluate("location.hash='mail/2'")
    expect(desk.locator("article")).to_have_text("센서 5개")
    expect(viewer).to_be_hidden()

    desk.go_back()
    row["설치.exe"].wait_for()
    row["목록.txt"].locator("button").click()
    with desk.expect_popup() as popup:
        viewer.get_by_text("새 탭에서 열기").click()
    tab = popup.value
    expect(tab.locator(".shown pre")).to_have_text("제어 10")
    expect(tab).to_have_title("목록.txt")
    tab.get_by_text("메일에서 보기").click()
    expect(tab.locator("article")).to_have_text("본문")
    expect(tab).not_to_have_title("목록.txt")


def test_attachment_keeps_what_was_typed(desk, db):
    """견적서에서 이은 메일의 첨부를 봐도 적던 메모와 펼친 메일이 그대로다."""
    app.link_mail(db, dict(estimate=1, mail=3, action="link", note=""))
    desk.visit("quote/1")
    entry = desk.locator('[data-mail="3"]')
    entry.locator("summary").click()
    note = entry.locator(".mailNote input")
    note.press_sequentially("적는 중")
    entry.locator("[data-view]").first.click()
    expect(desk.locator("dialog.viewer img")).to_be_visible()
    desk.keyboard.press("Escape")
    expect(desk.locator("dialog.viewer")).to_be_hidden()
    expect(note).to_have_value("적는 중")
    expect(entry.locator("article")).to_have_text("본문")


@both
def test_delete(desk, db):
    """이어진 업무가 있으면 까닭과 길을 보이고 지우지 않는다. 바깥 메일은 원문을 두고 메일함에서만 뺀다."""
    dialog = desk.locator("#deleteDialog")
    desk.visit("mail/1")
    desk.locator(".deleteRecord").click()
    expect(dialog.locator("h2")).to_have_text("메일 삭제 불가")
    expect(dialog.locator(".dependencies a")).to_have_count(2)
    expect(dialog.locator(".confirmDelete")).to_have_count(0)
    dialog.locator('.dependencies a[href="#orders/1"]').click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    expect(dialog).to_be_hidden()
    for mid, title in ((2, "<새> 문의"), (3, "바깥 문의")):
        desk.visit(f"mail/{mid}?q=문의")
        desk.locator(".deleteRecord").click()
        expect(dialog.locator("b")).to_have_text(title)
        dialog.locator(".confirmDelete").click()
        expect(items(desk)).to_have_count(3 - mid)
        expect(dialog).to_be_hidden()
        assert desk.evaluate("decodeURI(location.hash)") == "#mail?q=문의"
    assert db.execute("SELECT id FROM mail ORDER BY id").fetchall() == [(1,), (3,)] and desk.asked == []
    assert db.execute("SELECT mid FROM mailbox_entry WHERE mailbox='staff'").fetchall() == [(1,)]


@both
def test_mail_sent_from_another_tab(external, desk, db):  # noqa: F811
    """다른 탭이 보내면 메일함을 새로 읽는다. 답장을 적거나 고객사를 고른 화면은 그대로 둔다."""
    writer = new_tab(desk)

    def send(title):
        listen(desk)
        writer.goto("about:blank")
        writer.goto(f"{desk.base}/#write")
        writer.locator(".draft [name=to]").fill("buyer@example.test")
        writer.locator(".draft [name=title]").fill(title)
        writer.locator(".draft button").click()
        expect(writer.locator(".dispatch")).to_contain_text(title)
        heard(desk)

    read = []
    desk.visit("reply/3")
    draft = desk.locator(".draft")
    expect(draft.locator("[name=title]")).to_have_value("Re: 바깥 문의")
    expect(draft.locator("[name=to]")).to_have_value("visitor@example.test")
    draft.locator("textarea").fill("적던 답장")
    draft.locator("[name=work]").select_option("order_id/1")
    desk.on("request", lambda request: read.append(request.url))
    send("첫 발신")
    expect(draft.locator("textarea")).to_have_value("적던 답장")
    expect(draft.locator("[name=work]")).to_have_value("order_id/1")

    desk.visit("mail/2")
    desk.locator("#customer").select_option("2")
    read.clear()
    send("둘째 발신")
    expect(desk.locator("#customer")).to_have_value("2")
    assert read == []

    desk.visit("sent")
    expect(desk.locator(".dispatch p")).to_have_count(2)
    send("셋째 발신")
    expect(desk.locator(".dispatch p")).to_have_count(3)
    assert writer.errors == [] and db.execute("SELECT count(*) FROM mail_dispatch").fetchone() == (3,)


def test_choose_the_original(external, desk, db, web):  # noqa: F811
    """원본을 고르면 요청과 다른 것을 알려 주고, 물음에 답해야 잇는다. 이으면 보낸 메일에 결과가 보인다."""
    keys = [submit(web, title=title, order_id=1) for title in ("문의", "다른 제목")]
    jobs = {}
    for _ in keys:
        with mail_sync.claim(*CHANNEL) as job:
            mail_sync.finish(job["request_id"], 1, "unknown", result="확인 필요")
        jobs[job["request_id"]] = job
    mid = mail_sync.register(db, **dict(sent_letter(jobs[keys[0]]), original_id=None))
    desk.visit(f"sent/{mid}")
    pick, link = desk.get_by_label("발송 요청 선택"), desk.get_by_role("button", name="원본 연결")
    expect(pick.locator("option")).to_have_count(3)
    expect(link).to_be_disabled()
    # 고르지 않았으면 다른 탭의 알림에 새 목록을 보이고, 고른 동안에는 그대로 둔다.
    writer = new_tab(desk)
    writer.goto(f"{desk.base}/#customers")

    def told(title):
        mail_sync.register(db, **dict(sent_letter(jobs[keys[0]]), original_id=None, title=title, uid=title))
        listen(desk)
        writer.evaluate("new BroadcastChannel('mail:'+new URL('./',location.href).pathname).postMessage('refresh')")
        heard(desk)

    told("새 발신")
    expect(items(desk).filter(has_text="새 발신")).to_have_count(1)
    pick.select_option(keys[1])
    expect(desk.locator(".detail")).to_contain_text("요청과 다른 항목 · 제목")
    told("또 다른 발신")
    expect(pick).to_have_value(keys[1])
    pick.select_option(keys[0])
    expect(desk.locator(".detail")).to_contain_text("주소·제목·본문·첨부 일치")
    expect(desk.locator('.detail a[href="#orders/1"]')).to_be_visible()
    desk.agree = False
    link.click()
    assert db.execute("SELECT count(*) FROM mail_dispatch WHERE mid IS NOT NULL").fetchone() == (0,)
    desk.agree = True
    link.click()
    expect(desk.locator(".detail")).to_contain_text(f"결과 미확인 · 확인 필요 · {keys[0]}")
    expect(pick).to_have_count(0)
    assert len(desk.asked) == 2 and desk.asked[0].startswith("이 원본을 ‘문의’ 요청에 연결할까요?")
    assert db.execute("SELECT request_id::text FROM mail_dispatch WHERE mid=%s", (mid,)).fetchone() == (keys[0],)


@pytest.fixture
def virtual(enabled, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MAIL_MODE", "virtual")


def people(host):
    """주소 줄마다 구분, 이름, 주소, 소속."""
    return host.locator(".person:visible").evaluate_all("rows => rows.map(row => [...row.children].map(el => el.textContent))")


@both
def test_people(virtual, desk, db):
    """한 줄에 한 주소를 이름과 함께 보이고, 이름을 모르면 비운다. 우리 주소에는 사내 주소라고 보인다. 이름의 HTML과 긴 글은 글자로만 보인다. 가상 고객에게는 소속이 없다."""
    long = "a" * 60 + "@" + ("b" * 60 + ".") * 3 + "example"
    odd = "<b>굵게</b>\u202e" + "긴이름" * 60
    mid = mail_sync.register(db, **{**LETTER, "uid": "people", "original_id": "<people@example.test>", "title": "주소", "sender": "박민수", "recipients": ["Desk@Example.test", "sales@example.test"],
                                    "recipient_names": ["영업팀", ""], "cc": ["Kim@Buyer.example", long], "cc_names": ["김영수", odd], "files": ()})
    desk.visit(f"mail/{mid}")
    detail = desk.locator(".detail")
    expect(detail.locator(".person")).to_have_count(5)
    assert people(detail) == [["보낸 사람", "박민수", "visitor@example.test", "＋ 연락처"], ["받는 사람", "영업팀", "Desk@Example.test", "사내 주소"], ["", "", "sales@example.test", "＋ 연락처"],
                              ["참조", "김영수", "Kim@Buyer.example", "＋ 연락처"], ["", odd[:200].rstrip(), long, "＋ 연락처"]]
    assert detail.locator(".addressOwner").nth(3).evaluate("el => ({...el.dataset})") == {"address": "kim@buyer.example", "name": "김영수", "edit": ""}
    for width in (1024, 1440):
        desk.set_viewport_size({"width": width, "height": 800})
        assert detail.evaluate("el => el.scrollWidth <= el.clientWidth")
        assert detail.locator(".person").last.bounding_box()["height"] < 40

    # 이름도 주소도 모르는 옛 메일. 받는 사람이 많으면 다섯 줄까지 보인다.
    db.execute("UPDATE mail SET sender_address=NULL,recipients='{}',cc='{}' WHERE id=2")
    desk.visit("mail/2")
    expect(detail.locator(".person")).to_have_count(2)
    assert people(detail) == [["보낸 사람", "둘째 담당", ""], ["받는 사람", "", "—"]]
    db.execute("UPDATE mail SET recipients=%s WHERE id=2", ([f"p{n}@example.test" for n in range(7)],))
    desk.visit("mail/2")
    detail.get_by_role("button", name="외 3명 보기").press("Enter")
    assert len(people(detail)) == 8 and desk.evaluate("document.activeElement.textContent").strip().startswith("p4@example.test")
    # 견적서의 연결된 메일에도 같이 보인다.
    db.execute("UPDATE mail SET recipients=%s WHERE id=1", (["desk@example.test"],))
    desk.visit("quote/1")
    desk.locator("#linkedMails summary").first.click()
    expect(desk.locator("#linkedMails .addressOwner").last).to_have_text("사내 주소")

    guest = new_tab(desk)
    guest.goto(f"{desk.base}/guest?box=a@example.test#write")
    guest.locator(".draft [name=title]").fill("가상 문의")
    guest.locator(".draft button").click()
    expect(guest.locator(".detail .person")).to_have_count(2)
    assert people(guest.locator(".detail"))[1] == ["받는 사람", "", "desk@example.test"]
    expect(guest.locator(".addressOwner, .person a")).to_have_count(0)
    assert guest.errors == [] and desk.errors == []


@both
def test_virtual_customer(virtual, desk):
    """가상 고객은 이름과 주소를 적어 메일함을 연다. 직원 화면과 서로 새 메일을 알리고, 적은 고객은 다음에 고를 수 있다."""
    guest = new_tab(desk)
    guest.goto(f"{desk.base}/guest")
    expect(guest.locator("#app")).to_be_empty()
    guest.get_by_label("가상 고객 선택").select_option("b@example.test")
    expect(guest.locator("[name=person]")).to_have_value("가상 고객 B")
    guest.locator("[name=person]").fill("새 고객")
    guest.locator("[name=address]").fill("NEW@example.test")
    guest.get_by_role("button", name="메일함 열기").click()
    expect(guest.locator(".mailbar b")).to_have_text("새 고객 · new@example.test")
    expect(guest.locator(".results")).to_have_text("메일이 없습니다.")
    expect(guest.locator(".filter, .saved, .savedName")).to_have_count(0)

    desk.visit("mail")
    guest.locator('a[href="#write"]').click()
    expect(guest.locator(".draft [name=to]")).not_to_be_editable()
    expect(guest.locator(".draft [name=work]")).to_have_count(0)
    guest.locator(".draft [name=title]").fill("가상 문의")
    guest.locator(".draft button").click()
    expect(guest.locator(".detail")).to_contain_text("가상 발송 · 외부 전송 없음")
    expect(guest.locator(".detail footer")).to_have_count(0)
    expect(items(desk).first).to_contain_text("가상 문의")

    guest.locator('a[href="#write"]').click()
    guest.locator(".draft textarea").fill("적던 글")
    listen(guest)
    items(desk).first.click()
    desk.locator('a[href^="#reply/"]').click()
    desk.locator(".draft textarea").fill("<b>답</b>")
    desk.locator(".draft button").click()
    heard(guest)
    expect(guest.locator(".draft textarea")).to_have_value("적던 글")
    guest.once("dialog", lambda dialog: dialog.accept())
    guest.locator('a[href="#mail"]').click()
    expect(items(guest)).to_have_count(1)
    expect(items(guest).locator("small")).to_have_text("안 읽음")
    items(guest).click()
    expect(guest.locator("article")).to_have_text("<b>답</b>")
    guest.locator('.detail a[href^="#sent/"]').first.click()
    expect(guest.locator(".detail h2")).to_have_text("가상 문의")
    guest.goto(f"{desk.base}/guest")
    expect(guest.get_by_label("가상 고객 선택").locator("option")).to_have_text(
        ["합성 고객 선택", "새 고객 · new@example.test", "가상 고객 A · a@example.test", "가상 고객 B · b@example.test"])
    assert guest.errors == []


@both
def test_work_numbers(desk, db):
    """목록에 이어진 업무의 번호가 모두 보인다. 기존 견적에 추가 자료로 이으면 미등록의 수가 줄고, 빼면 돌아온다."""
    quote, order = (db.execute(f"SELECT number FROM {table} WHERE id=1").fetchone()[0] for table in ("quote", "sales_order"))
    quote = quote or "초안 #1"
    line, filters = (lambda title: items(desk).filter(has_text=title).locator(".works")), desk.locator(".filter")

    def linked(works, *counts):
        for address in ("mail", "mail?state=미등록"):
            desk.visit(address)
            expect(filters).to_have_text([f"전체 {sum(counts)}", f"미등록 {counts[0]}", f"등록 완료 {counts[1]}"])
        expect(items(desk)).to_have_count(counts[0])
        filters.first.click()
        expect(line("견적 요청")).to_have_text(f"{quote}, {order}")
        expect(line("<새> 문의")).to_have_text(works)
        expect(line("바깥 문의")).to_have_text("—")

    linked("—", 2, 1)
    app.link_mail(db, {"estimate": 1, "mail": 2, "action": "link"})
    linked(quote, 1, 2)
    db.execute("DELETE FROM quote_mail WHERE mid=2")
    linked("—", 2, 1)


def test_ordered_customer(external, desk, db):  # noqa: F811
    """발주로만 등록한 메일을 수주의 고객사 이름으로 찾고, 고객사 목록의 수와 상세의 연결된 메일에서도 본다."""
    count = desk.locator('#list tr:has(a[href="#customers/2"]) td').nth(1)
    desk.visit("customers")
    expect(count).to_have_text("0건")
    with db.transaction():
        for name in ("가", "나"):
            app.link_mail(db, {"order": app.create_order(db, new_order(model(name), customer=2)), "mail": 3, "action": "link"})
    desk.visit("customers")
    expect(count).to_have_text("1건")
    desk.locator('#list a[href="#customers/2"]').click()
    expect(desk.locator("#app h3").nth(1)).to_have_text("연결된 메일 1")
    desk.locator('#app a[href="#mail/3"]').click()
    expect(desk.locator(".detail h2")).to_have_text("바깥 문의")
    desk.visit("mail")
    desk.locator(".search input").fill("다른 고객")
    expect(items(desk)).to_have_count(1)
    expect(items(desk)).to_contain_text("바깥 문의")


def write(page):  # noqa: F811
    """메일 쓰기의 고칠 수 있는 칸을 모두 채우고 첨부를 고른다."""
    form = page.locator(".draft")
    for field, value in (("to", "buyer@example.test"), ("cc", "other@example.test"), ("title", "적던 제목"), ("body", "적던 글")):
        if form.locator(f"[name={field}]").is_editable():
            form.locator(f"[name={field}]").fill(value)
    if form.locator("[name=work]").count():
        form.locator("[name=work]").select_option("order_id/1")
    form.locator("[name=files]").set_input_files({"name": "도면.txt", "mimeType": "text/plain", "buffer": b"1"})


def written(page):  # noqa: F811
    return page.locator(".draft").evaluate("""form => [location.hash, ...['to','cc','title','body','work'].map(name => form.elements[name]?.value),
        ...Array.from(form.elements.files.files, file => file.name)]""")


UNLOAD = "!dispatchEvent(new Event('beforeunload',{cancelable:true}))"
LEAVE = "저장하지 않은 내용이 있습니다. 저장하지 않고 나갈까요?"
SENDING = "보내는 중입니다. 나가도 발송은 계속됩니다. 나갈까요?"


def refuse(page, link):  # noqa: F811
    """링크를 누르고 물음에 나가지 않겠다고 답한다. 물은 말을 돌려준다."""
    before, page.agree = written(page), False
    with page.expect_event("dialog") as asked:
        link.click()
    settle(page)
    page.agree = True
    assert written(page) == before
    return asked.value.message


@both
def test_leave_a_draft(external, desk):  # noqa: F811
    """메일을 적다가 옮기거나 새로고침하면 먼저 묻는다. 나가지 않으면 적은 것과 첨부가 모두 남고, 적은 것이 없으면 묻지 않는다."""
    for route in ("reply/3", "write"):
        desk.visit(route)
        opened = written(desk)
        write(desk)
        assert len(written(desk)) == 7 and written(desk)[5] == "order_id/1"
        for link in (items(desk).first, desk.locator("#orderNav"), desk.locator('.mailbar a[href^="#sent"]')):
            assert refuse(desk, link) == LEAVE
        assert desk.evaluate(UNLOAD)
        desk.locator("#orderNav").click()
        expect(desk.locator("#app h1")).to_contain_text("수주")
        assert desk.asked[-1] == LEAVE and not desk.evaluate(UNLOAD)
        desk.go_back()
        expect(desk.locator(".draft")).to_be_visible()
        assert written(desk) == opened
        # 적지 않았거나 다시 지웠으면 묻지 않는다. 고른 첨부만 있어도 적은 것이다.
        desk.asked.clear()
        body, files = desk.locator(".draft textarea"), desk.locator(".draft [name=files]")
        body.fill("적던 글")
        body.fill("")
        files.set_input_files({"name": "도면.txt", "mimeType": "text/plain", "buffer": b"1"})
        assert desk.evaluate(UNLOAD)
        files.set_input_files([])
        assert not desk.evaluate(UNLOAD)
        desk.locator("#orderNav").click()
        expect(desk.locator("#app h1")).to_contain_text("수주")
        assert desk.asked == []


def test_leave_while_sending(external, desk, db):  # noqa: F811
    """보내는 중이면 발송은 계속된다고 알리고 묻는다. 보내지 못하면 다시 적은 것이 있는 화면이고, 보냈으면 묻지 않고 보낸 메일로 간다."""
    desk.visit("write")
    write(desk)
    button = desk.locator(".draft button")
    held = hold(desk, "**/messages/staff")
    button.click()
    expect(button).to_be_disabled()
    assert refuse(desk, desk.locator("#orderNav")) == SENDING
    held[0].fulfill(status=500, json={"message": "보내지 못했습니다."})
    expect(button).to_be_enabled()
    assert refuse(desk, desk.locator("#orderNav")) == LEAVE
    desk.asked.clear()
    button.click()
    expect(desk.locator(".dispatch")).to_contain_text("적던 제목")
    assert desk.asked == [] and db.execute("SELECT count(*) FROM mail_dispatch").fetchone() == (1,)
    # 보내는 중에 옮기기로 하면 옮겨 간 화면에 그대로 있다.
    desk.visit("write")
    write(desk)
    held = hold(desk, "**/messages/staff")
    button.click()
    expect(button).to_be_disabled()
    desk.locator("#orderNav").click()
    expect(desk.locator("#app h1")).to_contain_text("수주")
    with desk.expect_response("**/messages/staff"):
        held[0].continue_()
    settle(desk)
    assert desk.asked == [SENDING] and desk.url.endswith("#orders")


def test_guest_leaves_a_draft(virtual, desk):
    """가상 고객이 메일을 적다가 옮겨도 먼저 묻는다. 적지 않았거나 보냈으면 묻지 않는다."""
    guest = new_tab(desk)
    guest.agree, guest.asked = True, []

    def answer(dialog):
        guest.asked.append(dialog.message)
        dialog.accept() if guest.agree else dialog.dismiss()

    guest.on("dialog", answer)
    guest.goto(f"{desk.base}/guest?box=a@example.test#write")
    box = guest.locator('.mailbar a[href="#mail"]')
    write(guest)
    assert refuse(guest, box) == LEAVE and guest.evaluate(UNLOAD)
    box.click()
    expect(guest.locator(".draft")).to_have_count(0)
    assert guest.url.endswith("#mail") and not guest.evaluate(UNLOAD)
    guest.asked.clear()
    guest.go_back()
    expect(guest.locator(".draft textarea")).to_have_value("")
    box.click()
    expect(guest.locator(".draft")).to_have_count(0)
    guest.locator('a[href="#write"]').click()
    write(guest)
    guest.locator(".draft button").click()
    expect(guest.locator("article")).to_have_text("적던 글")
    box.click()
    expect(guest.locator(".results")).to_have_text("메일이 없습니다.")
    assert guest.asked == [] and guest.errors == []


def test_guest_finds(virtual, desk):
    """가상 고객의 목록은 화면에서 찾는다. 본문을 읽지 못하면 알리고 제목과 보낸 사람으로는 찾는다. 조건 단추는 없다."""
    url = desk.base + "/messages/a@example.test"
    for title in ("첫 문의", "둘째 문의", "인사"):
        read(url, draft(title=title, body="센서", files=[]))
    guest, asked = new_tab(desk), []
    guest.on("request", lambda request: asked.append(request.url))
    guest.goto(f"{desk.base}/guest?box=a@example.test#sent")
    guest.locator(".search input").fill("센서 첫")
    expect(items(guest)).to_have_count(1)
    guest.reload()
    expect(items(guest)).to_have_count(1)
    guest.route("**/bodies", lambda route: route.fulfill(status=500, json={}))
    guest.reload()
    expect(guest.locator(".results [role=alert]")).to_have_text("본문을 불러오지 못해 본문에서는 찾지 못했습니다.")
    guest.locator(".search input").fill("문의")
    expect(items(guest)).to_have_count(2)
    expect(guest.locator(".more, .chips, .total")).to_have_count(0)
    assert not [url for url in asked if "/search?" in url] and guest.errors == []


def test_guest_send_waits(virtual, desk):
    """가상 고객이 보낸 답을 기다리는 동안 단추는 직원 화면의 막힌 단추와 같은 모양이고, 실패하면 적은 글을 두고 돌아온다."""
    look = "button => {const {backgroundColor, color, cursor} = getComputedStyle(button); return [backgroundColor, color, cursor]}"
    guest = new_tab(desk)
    guest.goto(f"{desk.base}/guest?box=a@example.test#write")
    guest.locator(".draft [name=title]").fill("가상 문의")
    guest.locator(".draft textarea").fill("적던 글")
    button, alert = guest.locator(".draft button"), guest.locator(".draft [role=alert]")
    ready = button.evaluate(look)
    held = hold(guest, "**/messages/**")
    button.click()
    expect(button).to_be_disabled()
    desk.visit("write")
    blocked = desk.locator(".draft button").evaluate("button => {button.disabled = true; return (" + look + ")(button)}")
    assert button.evaluate(look) == blocked and blocked[2] == "default"
    assert all(now != before for now, before in zip(blocked, ready))
    held[0].fulfill(status=500, json={"message": "보내지 못했습니다."})
    expect(alert).to_have_text("보내지 못했습니다.")
    expect(button).to_be_enabled()
    guest.locator(".draft h2").hover()
    assert button.evaluate(look) == ready
    expect(guest.locator(".draft textarea")).to_have_value("적던 글")
    assert guest.errors == []
