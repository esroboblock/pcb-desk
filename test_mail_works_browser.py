"""메일 상세의 관련 업무. 이어진 업무와 같은 업무의 다른 메일을 보고, 새로 접수하거나 기존 업무에 잇는 흐름."""
import pytest

import app

expect = pytest.importorskip("playwright.sync_api").expect

from backend.mail.tags import add_tag, change_mail_tag  # noqa: E402
from test_late_reply import hold, settle  # noqa: E402
from test_mail_browser import LEAVE, both, desk, items, permit  # noqa: E402,F401
from test_order import model, new_order  # noqa: E402
from test_product_dialog import page  # noqa: E402,F401

pytestmark = pytest.mark.browser


def works(page):  # noqa: F811
    return page.locator(".linkedWork [data-work]")


def finder(page, mid=None):  # noqa: F811
    if mid:
        page.visit(f"mail/{mid}")
    page.get_by_role("button", name="기존 업무 연결").click()
    expect(page.locator("#finder [name=words]")).to_be_focused()
    return page.locator("#finder")


def pick(found, key):
    found.locator(f'[value="{key}"]').check()


def submit(found):
    return found.get_by_role("button", name="연결", exact=True)


def letter(db, title, **more):
    row = {"sender": "담당자", "title": title, "body": "본문", **more}
    return db.execute(f"INSERT INTO mail({','.join(row)}) VALUES ({','.join(['%s'] * len(row))}) RETURNING id", list(row.values())).fetchone()[0]


def link(db, mid, note="", **to):
    app.link_mail(db, {**to, "action": "link", "mail": mid, "note": note})


def numbers(db):
    return [db.execute(f"SELECT coalesce(number,'초안 #'||id) FROM {table} WHERE id=1").fetchone()[0] for table in ("quote", "sales_order")]


@both
def test_missing_mail_to_the_quote(desk, db):  # noqa: F811
    """미등록과 태그로 좁혀 메일을 열고 견적에 이으면 목록에서 빠진다. 연 상세는 남고, 견적 화면에 메모와 함께 보인다."""
    tag = add_tag(db, {"name": "추가자료", "description": ""})
    for mid in (1, 2):
        change_mail_tag(db, {"action": "add", "mail": mid, "tag": tag})
    number, _ = numbers(db)
    desk.visit(f"mail?tags={tag}&state=미등록")
    expect(items(desk)).to_have_count(1)
    items(desk).click()
    expect(desk.locator(".linkedWork")).to_have_text("아직 없습니다.")
    expect(desk.locator("#register")).to_be_visible()
    found = finder(desk)
    expect(submit(found)).to_be_disabled()
    pick(found, "quote/1")
    found.locator("[name=note]").fill(" 도면 추가 ")
    submit(found).click()
    expect(found).to_be_hidden()
    expect(items(desk)).to_have_count(0)
    expect(desk.locator(".filter")).to_have_text(["전체 2", "미등록 0", "등록 완료 2"])
    expect(desk.locator("article")).to_have_text("센서 5개")
    expect(works(desk)).to_have_count(1)
    expect(works(desk)).to_contain_text(number)
    expect(works(desk)).to_contain_text("메모　도면 추가")
    expect(desk.locator("#register")).to_be_hidden()
    assert db.execute("SELECT mid,note FROM quote_mail ORDER BY mid").fetchall() == [(1, ""), (2, "도면 추가")]
    works(desk).locator('a[href="#quote/1"]').click()
    expect(desk.locator('#linkedMails [data-mail="2"] .mailNote input')).to_have_value("도면 추가")
    assert desk.asked == []


def test_other_mails_of_each_work(desk, db):  # noqa: F811
    """견적과 수주에 모두 이은 메일에는 업무마다 다른 메일이 따로 보인다. 최근 다섯 통만 보이고 나머지는 펼친다."""
    many = [letter(db, f"추가 {n}", time=f"2026-12-0{n} 10:00:00") for n in range(1, 7)]
    for mid in many:
        link(db, mid, estimate=1)
    ordered = letter(db, "<b>납기</b> 확인", time="2026-12-20 10:00:00")
    link(db, ordered, "급함", order=1)
    desk.visit("mail/1")
    expect(works(desk)).to_have_count(2)
    quote, order = works(desk).first, works(desk).last
    expect(quote).to_contain_text("최초 접수 메일")
    expect(quote.locator(".mates > b")).to_have_text("같은 견적에 연결된 다른 메일 6")
    expect(quote.locator("[data-mate]")).to_have_text([f"추가 {n} ↗" for n in range(6, 1, -1)])
    expect(order.locator(".mates > b")).to_have_text("같은 수주에 연결된 다른 메일 1")
    expect(order.locator("[data-mate]")).to_have_text("<b>납기</b> 확인 ↗")
    expect(order.locator(".mate")).to_contain_text("메모　급함")
    quote.get_by_role("button", name="외 1통 보기").click()
    expect(quote.locator("[data-mate]")).to_have_count(6)
    expect(quote.locator("[data-mate]").last).to_be_focused()
    order.locator("[data-mate]").click()
    expect(desk.locator(".detail h2")).to_have_text("<b>납기</b> 확인")
    # 이쪽에서는 접수한 메일이 다른 메일이다.
    expect(works(desk)).to_have_count(1)
    expect(works(desk).locator("[data-mate]")).to_have_text("견적 요청 ↗")


def test_find_a_work(desk, db):  # noqa: F811
    """보낸 고객사의 업무가 먼저 보이고 번호, 고객사, 제품으로 찾는다. 이미 이었거나 취소한 견적은 까닭과 함께 막는다."""
    other = letter(db, "다른 고객 문의")
    app.create_quote(db, other, 2)
    gone = letter(db, "취소할 문의")
    app.create_quote(db, gone, 1)
    db.execute("UPDATE quote SET canceled=true WHERE mid=%s", (gone,))
    with db.transaction():
        app.create_order(db, new_order(model("보드", 1, 10)))
    number, order = numbers(db)
    found = finder(desk, 2)
    hits = found.locator(".hit")
    expect(hits).to_have_count(5)
    expect(hits.last).to_contain_text("다른 고객")
    expect(found.get_by_text("보낸 고객사")).to_have_count(4)
    expect(hits.filter(has_text="취소한 견적에는 연결할 수 없습니다").locator("input")).to_be_disabled()
    pick(found, "quote/1")
    expect(submit(found)).to_be_enabled()
    found.get_by_role("button", name="수주", exact=True).click()
    expect(hits).to_have_count(2)
    # 보이지 않게 된 업무로는 잇지 않는다.
    expect(submit(found)).to_be_disabled()
    words = found.locator("[name=words]")
    words.fill("보드")
    expect(hits).to_have_count(1)
    words.fill(order)
    expect(hits).to_have_count(1)
    found.get_by_role("button", name="전체", exact=True).click()
    words.fill("다른 고객")
    expect(hits).to_have_count(1)
    words.fill("없는 말")
    expect(found.locator(".found")).to_have_text("'없는 말'이 든 업무가 없습니다.")
    words.fill("제어")
    expect(hits.first).to_contain_text("제어")
    # 원본으로 접수한 견적과 이은 수주는 이미 이은 것이다.
    desk.keyboard.press("Escape")
    found = finder(desk, 1)
    for key in ("quote/1", "order/1"):
        row = found.locator(".hit").filter(has=desk.locator(f'[value="{key}"]'))
        expect(row).to_contain_text("이미 연결됨")
        expect(row.locator("input")).to_be_disabled()


def test_changed_meanwhile(desk, db):  # noqa: F811
    """그사이 취소했거나 먼저 이었으면 까닭을 창 안에 보이고 고른 업무와 메모를 남긴다. 답이 없으면 확인하라고 알린다."""
    found = finder(desk, 2)
    problem, note = found.locator("[role=alert]"), found.locator("[name=note]")
    pick(found, "quote/1")
    note.fill("적은 메모")
    db.execute("UPDATE quote SET canceled=true WHERE id=1")
    submit(found).click()
    expect(problem).to_contain_text("취소한 견적")
    expect(found.locator('[value="quote/1"]')).to_be_checked()
    expect(found.locator('[value="quote/1"]')).to_be_disabled()
    expect(note).to_have_value("적은 메모")
    pick(found, "order/1")
    link(db, 2, "먼저", order=1)
    submit(found).click()
    expect(problem).to_contain_text("이미 연결한 메일입니다.")
    expect(note).to_have_value("적은 메모")
    expect(works(desk)).to_contain_text("메모　먼저")
    db.execute("DELETE FROM order_mail WHERE mid=2")
    db.execute("UPDATE quote SET canceled=false WHERE id=1")
    found = finder(desk, 2)
    pick(found, "order/1")
    held = hold(desk, "**/order-mails")
    submit(found).click()
    expect(submit(found)).to_be_disabled()
    held[0].abort()
    expect(problem).to_contain_text("연결했는지 확인하지 못했습니다.")
    expect(submit(found)).to_be_enabled()


@pytest.mark.parametrize("rights,kinds", [((), None), (("quotes",), "quote"), (("estimates",), "quote"), (("orders",), "order")])
def test_only_what_is_allowed(desk, db, monkeypatch, rights, kinds):  # noqa: F811
    """권한이 있는 업무만 찾아 잇는다. 없는 쪽의 접수는 까닭과 함께 막는다."""
    permit(monkeypatch, *rights)
    desk.visit("mail/2")
    for selector, area in (("#register", "quotes"), ("#receive", "orders")):
        button = desk.locator(selector)
        expect(button).to_be_enabled(enabled=area in rights)
        assert ("권한이 없습니다" in (button.get_attribute("title") or "")) == (area not in rights)
    opener = desk.get_by_role("button", name="기존 업무 연결")
    expect(opener).to_be_enabled(enabled=bool(kinds))
    if not kinds:
        return
    found = finder(desk)
    expect(found.locator(".kinds")).to_have_count(0)
    expect(found.locator(".hit")).to_have_count(1)
    pick(found, f"{kinds}/1")
    submit(found).click()
    expect(works(desk)).to_have_count(1)
    assert db.execute(f"SELECT count(*) FROM {'quote_mail' if kinds == 'quote' else 'order_mail'} WHERE mid=2").fetchone() == (1,)


@both
def test_ask_before_leaving(desk, db):  # noqa: F811
    """고객사를 고른 채 다른 메일로 옮기면 먼저 묻는다. 저절로 골라 둔 것과 발주 화면으로 가져가는 것은 묻지 않는다."""
    desk.visit("mail/2")
    customer, toggle = desk.locator("#customer"), desk.get_by_role("button", name="견적·수주 접수")
    customer.select_option("2")
    toggle.click()
    expect(customer).to_be_hidden()
    desk.agree = False
    items(desk).filter(has_text="바깥 문의").click()
    settle(desk)
    assert desk.asked == [LEAVE]
    expect(desk.locator(".detail h2")).to_have_text("<새> 문의")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(customer).to_have_value("2")
    desk.asked.clear()
    desk.locator("#receive").click()
    expect(desk.locator("#orderOwner b")).to_have_text("고객사　다른 고객")
    assert desk.asked == []
    # 저장된 담당자라 골라 둔 고객사다.
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,'김담당','kim@example.test')")
    known = letter(db, "아는 담당자", sender_address="kim@example.test")
    desk.visit(f"mail/{known}")
    expect(customer).to_have_value("1")
    items(desk).filter(has_text="바깥 문의").click()
    expect(desk.locator(".detail h2")).to_have_text("바깥 문의")
    assert desk.asked == []


@both
def test_quote_in_analysis(desk, db):  # noqa: F811
    """분석 중인 견적에도 잇고 그 화면에서 메모와 함께 보고 뺀다. 원본 메일은 고를 수 없고, 접수한 메일은 다시 등록하지 않는다."""
    first = letter(db, "새 요청")
    app.create_quote(db, first, 1)
    qid, = db.execute("SELECT id FROM quote WHERE mid=%s", (first,)).fetchone()
    found = finder(desk, first)
    expect(found.locator(f'[value="quote/{qid}"]')).to_be_disabled()
    desk.keyboard.press("Escape")
    desk.get_by_role("button", name="견적·수주 접수").click()
    expect(desk.locator(".mailEntry")).to_contain_text("이미 견적요청으로 접수한 메일이라 다시 등록할 수 없습니다.")
    expect(desk.locator("#receive")).to_be_visible()
    found = finder(desk, 2)
    pick(found, f"quote/{qid}")
    found.locator("[name=note]").fill("추가 도면")
    submit(found).click()
    expect(works(desk).locator("[data-mate]")).to_have_text("새 요청 ↗")
    works(desk).locator(f'a[href="#quote/{qid}"]').click()
    expect(desk.locator("#app h1")).to_have_text("제품 분석 상세")
    entry = desk.locator('#linkedMails [data-mail="2"]')
    expect(desk.locator("#linkedMails [data-mail]")).to_have_count(1)
    expect(entry.locator(".mailNote input")).to_have_value("추가 도면")
    desk.get_by_role("button", name="메일 찾기").click()
    expect(desk.locator("#finder .hit")).to_have_count(2)
    expect(desk.locator("#finder")).not_to_contain_text("새 요청")
    desk.keyboard.press("Escape")
    entry.get_by_role("button", name="빼기").click()
    expect(entry).to_have_count(0)
    assert db.execute("SELECT count(*) FROM quote_mail WHERE quote_id=%s", (qid,)).fetchone() == (0,)


def test_issued_quote(desk, db, monkeypatch):  # noqa: F811
    """발행한 견적에서도 메일을 빼고 견적은 그대로다. 견적요청 권한만 있어도 된다. 취소한 견적에서는 바꾸지 못한다."""
    db.execute("""UPDATE quote SET stage='발행 완료',drafting=false WHERE id=1""")
    db.execute("INSERT INTO quote_revision(quote_id,revision,sheet) SELECT id,1,sheet FROM quote WHERE id=1")
    link(db, 2, "도면", estimate=1)
    before = db.execute("SELECT to_jsonb(q) FROM quote q WHERE id=1").fetchone()
    permit(monkeypatch, "quotes")
    desk.visit("quote/1")
    entry = desk.locator('#linkedMails [data-mail="2"]')
    entry.get_by_role("button", name="빼기").click()
    expect(entry).to_have_count(0)
    assert db.execute("SELECT mid FROM quote_mail").fetchall() == [(1,)]
    assert db.execute("SELECT to_jsonb(q) FROM quote q WHERE id=1").fetchone() == before
    db.execute("DELETE FROM quote_revision")
    db.execute("UPDATE quote SET canceled=true,stage='작성 중',drafting=true WHERE id=1")
    desk.visit("quote/1")
    expect(desk.locator("#linkedMails [data-mail]")).to_have_count(1)
    expect(desk.locator("#linkedMails button")).to_have_count(0)


def test_both_boxes(desk, db):  # noqa: F811
    """받은 메일과 보낸 메일을 함께 찾은 목록에서 연 받은 메일에도 관련 업무가 나온다. 이으면 그 목록에 남은 채 줄의 번호가 바뀌고, 같은 업무의 다른 메일도 그 목록에서 열린다."""
    db.execute("UPDATE mail SET sender_address='kim@buyer.example' WHERE id IN (1,2)")
    number, _ = numbers(db)
    desk.visit("all/2?addr=kim@buyer.example")
    line = items(desk).filter(has_text="문의")
    expect(items(desk)).to_have_count(2)
    expect(line).to_have_count(1)
    expect(line).not_to_contain_text(number)
    expect(desk.locator(".linkedWork")).to_have_text("아직 없습니다.")
    found = finder(desk)
    pick(found, "quote/1")
    submit(found).click()
    expect(found).to_be_hidden()
    expect(works(desk)).to_contain_text(number)
    expect(line).to_contain_text(number)
    expect(items(desk)).to_have_count(2)
    assert desk.evaluate("location.hash.split('?')[0]") == "#all/2"
    works(desk).locator('[data-mate="1"]').click()
    expect(desk.locator(".detail h2")).to_have_text("견적 요청")
    assert desk.evaluate("location.hash.split('?')[0]") == "#all/1" and "addr=kim" in desk.url
    expect(items(desk)).to_have_count(2)


def entry(page, register, receive, customer):  # noqa: F811
    """접수 칸에 보이는 것: 두 단추와 고객사를 고르는 칸."""
    for selector, shown in (("#register", register), ("#receive", receive), ("#customer", customer)):
        expect(page.locator(selector)).to_be_visible(visible=shown)


@both
@pytest.mark.parametrize("chosen", [False, True])
def test_entry_of_an_ordered_mail(desk, db, chosen):  # noqa: F811
    """수주에 이은 메일은 견적요청으로도 발주로도 새로 접수할 수 없다. 이은 직후에도 다시 열어도 까닭과 그 발주로 가는 길이 보인다. 연결을 빼면 고른 고객사와 단추가 돌아온다."""
    _, order = numbers(db)
    toggle, note = desk.get_by_role("button", name="견적·수주 접수"), desk.locator(".mailEntry")

    def refused():
        entry(desk, False, False, False)
        expect(note).to_contain_text("수주에 이은 메일이라 견적요청으로 새로 등록할 수 없습니다.")
        expect(note).to_contain_text("[기존 업무 연결]")
        expect(note.locator('a[href="#orders/1"]')).to_contain_text(order)

    def join(key):
        found = finder(desk)
        pick(found, key)
        submit(found).click()
        expect(found).to_be_hidden()

    desk.visit("mail/2")
    entry(desk, True, True, True)
    if chosen:
        desk.locator("#customer").select_option("2")
    join("order/1")
    expect(works(desk)).to_have_count(1)
    if not chosen:
        # 고른 것이 없으면 이어진 업무가 생길 때 칸을 접는다.
        expect(note).to_be_hidden()
        toggle.click()
    refused()
    # 다른 곳에서 수주의 연결을 뺐다. 견적에 추가 자료로만 이은 메일은 새로 접수할 수 있다.
    db.execute("DELETE FROM order_mail WHERE mid=2")
    join("quote/1")
    expect(works(desk).locator('a[href="#quote/1"]')).to_be_visible()
    if not chosen and note.is_hidden():
        toggle.click()
    entry(desk, True, True, True)
    expect(desk.locator("#customer")).to_have_value("2" if chosen else "")
    # 다시 이어 숨긴 값은 옮길 때 묻지 않는다. 자료를 새로 읽어도 그 발주의 링크에 둔 초점은 남는다.
    join("order/1")
    expect(works(desk)).to_have_count(2)
    if note.is_hidden():
        toggle.click()
    refused()
    link(db, 3, order=1)
    desk.locator(".conditions [type=search]").fill("문의")
    note.locator("a").focus()
    expect(works(desk).locator('[data-mate="3"]')).to_be_visible()
    expect(note.locator("a")).to_be_focused()
    items(desk).filter(has_text="바깥 문의").click()
    expect(desk.locator(".detail h2")).to_have_text("바깥 문의")
    assert desk.asked == []
    desk.visit("mail/2")
    toggle.click()
    refused()


@both
def test_received_by_another(desk, db):  # noqa: F811
    """다른 사람이 먼저 다른 고객사로 접수했으면 까닭을 알리고 그 견적을 보인다. 고른 고객사는 남아 발주로 가져갈 수 있다."""
    desk.visit("mail/2")
    desk.locator("#customer").select_option("2")
    app.create_quote(db, 2, 1)
    number, = db.execute("SELECT number FROM quote WHERE mid=2").fetchone()
    assert number is None
    number = "초안 #2"
    desk.locator("#register").click()
    expect(works(desk)).to_contain_text(number)
    said, = desk.asked
    assert number in said and "테스트 전자" in said
    entry(desk, False, True, True)
    expect(desk.locator("#customer")).to_have_value("2")
    expect(desk.locator(".mailEntry")).to_contain_text("이미 견적요청으로 접수한 메일이라 다시 등록할 수 없습니다.")
    expect(desk.locator(".entryNote")).to_be_focused()
    expect(items(desk).filter(has_text="문의").filter(has_text=number)).to_have_count(1)
    assert db.execute("SELECT customer_id FROM quote WHERE mid=2").fetchall() == [(1,)]
    # 새로 열면 고르게 하지 않는다.
    desk.asked.clear()
    desk.agree = True
    desk.reload()
    desk.get_by_role("button", name="견적·수주 접수").click()
    entry(desk, False, True, False)


def test_same_receipt_again(desk, db):  # noqa: F811
    """저장은 됐는데 답을 받지 못해 같은 내용으로 다시 보내면 알림 없이 접수된 것으로 보인다."""
    desk.visit("mail/2")
    desk.locator("#customer").select_option("1")
    app.create_quote(db, 2, 1)
    desk.locator("#register").click()
    expect(works(desk)).to_contain_text("최초 접수 메일")
    expect(desk.locator("#register")).to_be_hidden()
    assert desk.asked == []


@both
def test_customer_mails(desk, db):  # noqa: F811
    """고객사 목록의 메일 수와 상세의 연결된 메일은 메일함에서 고객사 이름으로 찾은 것과 같다. 추가 자료로만 이은 메일도 나오고, 두 업무로 이어도 한 번이며, 업무를 취소해도 남고, 연결을 빼면 사라진다."""
    letter(db, "이어지지 않은 메일")
    both_ids = lambda place, selector: desk.locator(f'{place} a[href^="#mail/"]{selector}').evaluate_all(  # noqa: E731
        "links => links.map(a => Number(a.hash.split('/')[1].split('?')[0])).sort()")

    def shown(*ids):
        desk.visit("customers")
        expect(desk.locator("#app tr", has=desk.get_by_role("link", name="테스트 전자", exact=True)).locator("td").nth(1)).to_have_text(f"{len(ids)}건")
        desk.visit("customers/1")
        expect(desk.locator("#app h3", has_text="연결된 메일")).to_have_text(f"연결된 메일 {len(ids)}")
        assert both_ids("#app table", "") == list(ids)
        desk.visit("mail?q=테스트 전자")
        expect(items(desk)).to_have_count(len(ids))
        assert both_ids(".results", ".item") == list(ids)

    shown(1, 2)
    link(db, 3, estimate=1)
    shown(1, 2, 3)
    link(db, 3, order=1)
    shown(1, 2, 3)
    db.execute("DELETE FROM order_mail WHERE mid=3")
    db.execute("UPDATE quote SET canceled=true,cancel_reason='일정 변경' WHERE id=1")
    shown(1, 2, 3)
    db.execute("DELETE FROM quote_mail WHERE mid=3")
    shown(1, 2)
