"""취소 사유를 적는 창과 보는 창. 견적요청과 수주의 모델이 같은 창을 쓴다."""
import pytest

import app
from conftest import handoff_data
import identity

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import hold, reads, settle  # noqa: E402
from test_order import change  # noqa: E402
from test_product_dialog import give_reason, page  # noqa: E402,F401
from test_spec_page import order, wait_for  # noqa: E402

pytestmark = pytest.mark.browser
both = pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
LONG = "첫 줄\n  <b>둘째</b> & \"따옴표\" <img src=x onerror=\"document.title='실행'\">\n\n" + "LongWord" * 15
REFUSED = "다른 곳에서 먼저 바꿨습니다."
# 어디에서 누르는지, 취소할 것과 이미 취소한 것의 번호, 창의 제목, 보내는 주소, 결과를 모를 때의 글
QUOTE = ("quotes", "state", (1, 3), 2, "견적요청 취소", "quote-status", "새로고침해 견적요청 상태를 확인해 주세요.")
MODEL = ("orders/1", "model", (1, 3), 2, "모델 취소", "order-status", "새로고침해 모델의 상태를 확인해 주세요.")
kinds = pytest.mark.parametrize("kind", [QUOTE, MODEL], ids=["견적요청", "모델"])


@pytest.fixture
def desk(page, web, db):  # noqa: F811
    """견적요청 셋과 모델이 셋인 발주 하나가 있고 둘째는 모두 취소되어 있다. 견적요청 2는 사유를 적기 전에 취소한 것이다."""
    for mid, in db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','둘째 요청'), ('담당자','셋째 요청') RETURNING id").fetchall():
        app.create_quote(db, mid, 1)
    db.execute("UPDATE quote SET canceled=true WHERE id=2")
    order(db, 1, ("첫 보드", 10, None, {}), ("<i>둘째</i> 보드", 20, None, {}), ("셋째 보드", 30, None, {}))
    change(db, 2, "취소", LONG)
    page.asked, page.errors, page.agree = [], [], True

    def answer(dialog):
        page.asked.append(dialog.message)
        dialog.accept() if page.agree else dialog.dismiss()

    page.on("dialog", answer)
    page.on("pageerror", lambda error: page.errors.append(str(error)))
    page.set_default_timeout(8000)

    def visit(route):
        page.goto("about:blank")
        page.goto(f"{web}/#{route}")
        expect(page.locator("#app h1, .mailbar").first).to_be_visible()

    page.visit = visit
    yield page
    assert not page.errors


def box(desk):
    return desk.locator("#cancelDialog")


def number(db, qid):
    return db.execute("SELECT number FROM quote WHERE id=%s", (qid,)).fetchone()[0] or f"초안 #{qid}"


def start(desk, button, rid):
    """`…`에서 [취소]를 고른다."""
    more = desk.locator(f'[data-{button}="{rid}"]')
    more.scroll_into_view_if_needed()
    settle(desk)  # 화면이 움직이면 메뉴가 닫히므로 다 움직인 뒤에 누른다.
    more.click()
    desk.get_by_role("menuitem", name="취소").click()


def state(desk, button, rid):
    return desk.locator(".state", has=desk.locator(f'[data-{button}="{rid}"]')).locator("em")


def written(db):
    """취소한 것과 그 사유."""
    return (db.execute("SELECT id,cancel_reason FROM quote WHERE canceled ORDER BY id").fetchall(),
            db.execute("SELECT id,cancel_reason FROM order_model WHERE status='취소' ORDER BY id").fetchall())


@both
@pytest.mark.parametrize("who", ["담당자", "독자"])
def test_read_reason(desk, db, monkeypatch, who):
    """취소한 것의 상태를 누르면 사유가 보인다. 조회 전용이어도 볼 수 있고, 닫으면 누른 자리로 돌아온다."""
    if who == "독자":
        monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(identity.DEFAULT_USER.actor_id, "독자", set()))
    db.execute("UPDATE quote SET canceled=true,cancel_reason=%s WHERE id=3", (LONG,))
    sent = []
    desk.on("request", lambda request: sent.append(request.url) if request.method != "GET" else None)
    quotes = {2: (number(db, 2), "적어 둔 사유가 없습니다."), 3: (number(db, 3), LONG)}
    model = "<i>둘째</i> 보드", LONG
    for route, why, (name, reason) in (("quotes", "quote/2", quotes[2]), ("quotes", "quote/3", quotes[3]), ("quote/3", "quote/3", quotes[3]),
                                       ("orders", "model/2", model), ("orders/1", "model/2", model)):
        desk.visit(route)
        badge, dialog = desk.locator(f'[data-why="{why}"]'), box(desk)
        expect(badge).to_have_text("취소")
        expect(badge).to_have_accessible_name(f"{name} 취소 사유 보기")
        # 취소하지 않은 것은 글자일 뿐이다.
        expect(desk.locator("[data-why] em:not(.canceled)")).to_have_count(0)
        for key in ("Enter", "Space", None):
            if key:
                badge.focus()
                desk.keyboard.press(key)
            else:
                badge.click()
            expect(dialog).to_be_visible()
            expect(dialog.locator("h2")).to_have_text("취소 사유")
            expect(dialog.locator("form > b")).to_have_text(name)
            assert dialog.locator("p").inner_text() == reason and dialog.locator("p").locator("*").count() == 0
            expect(dialog.locator("[name=reason]")).to_be_hidden()
            expect(dialog.locator("button:visible")).to_have_text(["닫기"])
            assert dialog.locator("p").evaluate("el=>el.scrollWidth<=el.clientWidth") and dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
            desk.keyboard.press("Escape") if key == "Enter" else dialog.get_by_role("button", name="닫기").click()
            expect(dialog).to_be_hidden()
            expect(badge).to_be_focused()
        expect(desk.locator("#stateMenu")).to_be_hidden()
    assert desk.title().startswith("QuoteDesk") and not sent and not desk.asked


def test_reason_is_plain_elsewhere(desk, db):
    """메일, 고객사, 제품 상세에 이어진 요청의 상태는 누를 수 없는 글자다."""
    app.update_item(db, {"action": "add", "quote": 3, "product": 1})
    db.execute("UPDATE quote SET canceled=true,cancel_reason='중복' WHERE id=3")
    mid, = db.execute("SELECT mid FROM quote WHERE id=3").fetchone()
    for route in (f"mail/{mid}", "customers/1", "products/1"):
        desk.visit(route)
        expect(desk.locator("#app em.canceled").first).to_have_text("취소")
        expect(desk.locator("[data-why]")).to_have_count(0)


@both
@kinds
def test_cancel_and_resume(desk, db, kind):
    """사유를 적어야 취소되고, 재개하면 사유가 사라져 다시 취소할 때 새로 적는다."""
    route, button, (rid, _), _, title, url, _ = kind
    dialog, reason, sent = box(desk), box(desk).locator("[name=reason]"), []
    name = number(db, rid) if button == "state" else "첫 보드"
    why = desk.locator(f'[data-why="{"quote" if button == "state" else "model"}/{rid}"]')
    desk.on("request", lambda request: sent.append(request.post_data_json) if request.url.endswith(url) else None)
    before = written(db)
    desk.visit(route)
    start(desk, button, rid)
    expect(dialog.locator("h2")).to_have_text(title)
    expect(dialog.locator("form > b")).to_have_text(name)
    expect(dialog.locator("button:visible")).to_have_text(["닫기", title])
    expect(dialog.locator("p")).to_be_hidden()
    expect(reason).to_be_focused()
    # 비워 두면 보내지 않고, 빈칸만 적으면 서버가 거절한다. 적던 글은 남는다.
    dialog.get_by_role("button", name=title).click()
    assert reason.evaluate("el=>el.validity.valueMissing") and not sent
    give_reason(desk, "  ")
    expect(dialog.locator("[role=status]")).to_have_text("취소 사유를 적어 주세요.")
    expect(reason).to_have_value("  ")
    reason.fill("가" * 299)
    reason.press_sequentially("나나나")
    expect(reason).to_have_value("가" * 299 + "나")
    # 닫으면 아무 일도 없고, 다시 열면 빈 창이다.
    dialog.get_by_role("button", name="닫기").click()
    expect(desk.locator(f'[data-{button}="{rid}"]')).to_be_focused()
    assert written(db) == before
    for text in ("첫 사유\n둘째 줄", "다시 적은 사유"):
        start(desk, button, rid)
        expect(reason).to_have_value("")
        expect(dialog.locator("[role=status]")).to_be_empty()
        count = len(sent)
        # 두 번 눌러도 한 번만 보낸다.
        reason.fill(text)
        dialog.get_by_role("button", name=title).dblclick(no_wait_after=True)
        expect(dialog).to_be_hidden()
        expect(state(desk, button, rid)).to_have_text("취소")
        expect(desk.locator(f'[data-{button}="{rid}"]')).to_be_focused()
        assert len(sent) == count + 1
        why.click()
        assert dialog.locator("p").inner_text() == text
        desk.keyboard.press("Escape")
        desk.locator(f'[data-{button}="{rid}"]').click()
        desk.get_by_role("menuitem", name="재개").click()
        expect(state(desk, button, rid)).not_to_have_text("취소")
        expect(why).to_have_count(0)
        assert written(db) == before
    assert not desk.asked


@both
def test_canceled_somewhere_else(desk, db):
    """다른 화면에서 먼저 취소했거나 견적서를 만들었으면 창에 까닭을 보이고 먼저 적은 사유와 적던 사유를 모두 남긴다."""
    desk.visit("quote/1")
    dialog = box(desk)
    start(desk, "state", 1)
    app.set_canceled(db, {"quote": 1, "canceled": True, "reason": "먼저 적은 사유"})
    give_reason(desk, "나중 사유")
    expect(dialog.locator("[role=status]")).to_have_text("이미 취소한 견적요청입니다. 새로고침해 확인해 주세요.")
    expect(dialog.locator("[name=reason]")).to_have_value("나중 사유")
    assert written(db)[0] == [(1, "먼저 적은 사유"), (2, "")]
    desk.reload()
    desk.locator('[data-why="quote/1"]').click()
    expect(dialog.locator("p")).to_have_text("먼저 적은 사유")
    desk.visit("quote/3")
    start(desk, "state", 3)
    app.update_item(db, {"action": "add", "quote": 3, "product": 1})
    app.create_estimate(db, handoff_data(db, 3))
    give_reason(desk)
    expect(dialog.locator("[role=status]")).to_have_text("이미 영업에 인계한 견적입니다. 영업 단계에서 처리해 주세요.")
    assert len(written(db)[0]) == 2 and not desk.asked


@kinds
@pytest.mark.parametrize("answer", ["취소", "거절", "끊김"])
@pytest.mark.parametrize("then", ["다른 것 취소", "사유 보기", "다른 화면", "창을 연 채 다른 화면"])
def test_late_answer(desk, db, kind, answer, then):
    """취소의 답을 기다리는 동안 닫고 연 창과 옮겨 간 화면은 그대로다. 취소하지 못했으면 알림창으로 알린다."""
    route, button, (rid, other), old, title, url, unsure = kind
    away = MODEL if kind is QUOTE else QUOTE
    dialog, reason = box(desk), box(desk).locator("[name=reason]")
    desk.visit(route)
    held = hold(desk, f"**/{url}")
    start(desk, button, rid)
    give_reason(desk, "보낸 사유")
    wait_for(desk, held)
    if then != "창을 연 채 다른 화면":
        dialog.get_by_role("button", name="닫기").click()
        expect(dialog).to_be_hidden()
    if "다른 화면" in then:
        desk.evaluate(f"location.hash='{away[0]}'")
        expect(desk.locator(f'[data-{away[1]}="{other}"]')).to_be_visible()
        expect(dialog).to_be_hidden()
        settle(desk)
    if then == "사유 보기":
        desk.locator(f'[data-why="{"quote" if kind is QUOTE else "model"}/{old}"]').click()
        shown = dialog.locator("p").inner_text()
    else:
        start(desk, away[1] if "다른 화면" in then else button, other)
        reason.fill("다른 사유")
        # 앞의 답이 오기 전에는 보낼 수 없다.
        expect(dialog.locator("button").last).to_be_disabled()
    if answer == "취소":
        with reads(desk):
            held[0].continue_()
    else:
        with desk.expect_event("dialog"):
            held[0].fulfill(status=409, json={"message": REFUSED}) if answer == "거절" else held[0].abort()
    settle(desk)
    assert desk.asked == {"취소": [], "거절": [REFUSED], "끊김": [unsure]}[answer]
    expect(dialog).to_be_visible()
    expect(dialog.locator("[role=status]")).to_be_empty()
    if then == "사유 보기":
        expect(dialog.locator("h2")).to_have_text("취소 사유")
        assert dialog.locator("p").inner_text() == shown
        expect(dialog.locator("button:visible")).to_have_text(["닫기"])
    else:
        expect(dialog.locator("h2")).to_have_text(away[4] if "다른 화면" in then else title)
        expect(reason).to_have_value("다른 사유")
        expect(dialog.locator("button").last).to_be_enabled()
    dialog.get_by_role("button", name="닫기").click()
    if "다른 화면" in then:
        desk.evaluate(f"location.hash='{route}'")
    canceled = answer == "취소"
    expect(state(desk, button, rid)).to_have_text("취소" if canceled else "분석 중" if kind is QUOTE and rid == 1 else "접수" if kind is QUOTE else "대기")
    assert ((rid, "보낸 사유") in written(db)[kind is MODEL]) == canceled and len(desk.asked) == (not canceled)


def test_memo_is_asked_first(desk, db):
    """적던 업무 메모가 있으면 창을 열기 전에 묻는다. 그만두거나 창을 닫으면 메모는 그대로다."""
    desk.visit("quote/1")
    memo = desk.locator("#memoText")
    memo.fill("적던 메모")
    desk.agree = False
    start(desk, "state", 1)
    assert desk.asked == ["저장하지 않은 업무 메모는 사라집니다. 계속할까요?"]
    expect(box(desk)).to_be_hidden()
    expect(memo).to_have_value("적던 메모")
    desk.agree = True
    start(desk, "state", 1)
    expect(box(desk)).to_be_visible()
    box(desk).get_by_role("button", name="닫기").click()
    expect(memo).to_have_value("적던 메모")
    # 사유를 보는 것은 메모를 버리지 않으므로 묻지 않는다.
    desk.visit("orders/1")
    memo.fill("발주 메모")
    count = len(desk.asked)
    desk.locator('[data-why="model/2"]').click()
    desk.keyboard.press("Escape")
    expect(memo).to_have_value("발주 메모")
    assert len(desk.asked) == count


def test_no_silk_method(desk, db):
    """제품 창과 사양 표에 SILK 방식이 없다. SILK의 색은 그대로 적고 보인다."""
    desk.visit("orders/1")
    desk.locator("#orderForm .newProduct").click()
    dialog = desk.locator("#productDialog")
    dialog.locator(".moreSpecs summary").click()
    expect(dialog.locator("[name=via]")).to_be_visible()
    expect(dialog).not_to_contain_text("SILK 방식")
    dialog.locator("[name=name]").fill("새 보드")
    dialog.locator("[name=silk_top]").fill("흰색")
    dialog.locator("[type=submit]").click()
    row = desk.locator("#orderForm tr", has_text="새 보드")
    row.locator(".specToggle").click()
    specs = desk.locator("#orderForm .specs")
    expect(specs).to_contain_text("비아공법")
    expect(specs).to_contain_text("흰색")
    expect(specs).not_to_contain_text("SILK 방식")
    row.locator("[name=quantity]").fill("3")
    desk.locator("#orderForm footer button").click()
    expect(desk.locator("#orderForm footer [role=status]")).to_have_text("저장했습니다.")
    assert db.execute("SELECT spec->>'silk_top',spec ? 'silk_method' FROM order_model WHERE spec->>'name'='새 보드'").fetchone() == ("흰색", False)
