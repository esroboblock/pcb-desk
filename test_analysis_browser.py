"""제품 분석 화면의 발주. 발주에 올린 신규 모델을 목록에서 찾아 사양을 적고 분석을 마쳐 대기로 넘기는 흐름과 다른 곳에서 먼저 바꾼 때."""
import re

import pytest

import app
import identity
from conftest import desk_value, finish_analysis

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import hold, settle  # noqa: E402
from test_order import analyses, analysis, change, model, new_order, save  # noqa: E402
from test_product_dialog import give_reason, page  # noqa: E402,F401
from test_spec_page import wait_for  # noqa: E402

pytestmark = pytest.mark.browser
both = pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
FULL = {"material": "FR-4", "layers": 4, "thickness": 1.6, "cu_outer": "1", "width": 50, "height": 40}
FILLED = "빈칸에 처음 값을 넣었습니다: {}. 확인해 주세요."


@pytest.fixture
def desk(page, web, db):  # noqa: F811
    """발주 1은 고객사 1의 것으로 메일 2를 이었다. 모델 1은 이름만 적은 신규, 2는 사양을 다 적은 신규, 3은 반복이다. 발주 2는 반복 하나다.

    물음에는 page.agree대로 답하고 뜬 글과 화면 오류를 모아 둔다.
    """
    db.execute("UPDATE quote SET created='2026-01-05 09:00' WHERE id=1")
    db.execute("INSERT INTO mail(sender,title,body) VALUES ('담당자','발주서 <1>','새 보드 부탁드립니다.')")
    with db.transaction():
        app.create_order(db, new_order(model("빈 보드", quantity=1200), model("<i>적은</i> 보드", due_date="2027-01-20", array_cols=2, array_rows=3, **FULL),
                                       model("제어", 1), memo="급한 발주\n둘째 줄", mails=[2]))
        app.create_order(db, new_order(model("전원", 3), customer=1))
    db.execute("UPDATE sales_order SET created='2026-01-06 09:00' WHERE id=1")
    page.agree, page.asked, page.errors = True, [], []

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


def permit(monkeypatch, *permissions):
    monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(identity.DEFAULT_USER.actor_id, "사용자", set(permissions)))


def line(desk, mid):
    return desk.locator("#products tbody tr", has=desk.locator(f'[data-open="{mid}"]'))


def finish(desk, mid):
    return desk.locator(f'[data-finish="{mid}"]')


def dialog(desk):
    return desk.locator("#productDialog")


def said(desk, text):
    expect(desk.locator("#products [role=status]")).to_have_text(text)


def number_of(db, rid=1):
    return db.execute("SELECT number FROM sales_order WHERE id=%s", (rid,)).fetchone()[0]


def history(db):
    return [action for action, in db.execute("SELECT action FROM business_history WHERE target_kind='sales_order' ORDER BY id")]


@both
def test_list(desk, db):
    """견적요청과 분석할 모델이 있는 발주를 등록한 차례로 함께 보이고 찾는다. 다른 화면의 견적요청 표는 전과 같다."""
    desk.visit("quotes")
    rows = desk.locator("#list tr")
    expect(desk.locator("h1")).to_have_text("제품 분석 목록")
    expect(desk.locator("#quotes")).to_have_text("제품 분석 2")
    expect(rows.first.locator("th")).to_have_text(["요청 번호", "고객사", "제목", "요청", "제품 종류", "업무 메모", "등록 일시", "상태"])
    # 나중에 등록한 발주가 위다. 분석할 모델이 없는 발주 2는 없다.
    expect(rows.nth(1).locator("td")).to_have_text([number_of(db), "테스트 전자", "발주서 <1>", "발주", "2개", "급한 발주", "2026-01-06 09:00", "접수"])
    expect(rows.nth(2).locator("td:nth-child(4)")).to_have_text("견적")
    expect(rows).to_have_count(3)
    # 발주의 상태는 상세에서 모델마다 바꾼다.
    expect(rows.nth(1).locator(".more")).to_have_count(0)
    expect(rows.nth(2).locator(".more")).to_have_count(1)
    search = desk.locator(".search input")
    for words, count in (("발주", 1), ("견적", 1), ("적은", 1), ("둘째 줄", 1), (number_of(db), 1), ("없는 말", 0)):
        search.fill(words)
        expect(desk.locator("#list td:nth-child(4)")).to_have_count(count)
    search.fill("")
    rows.nth(1).locator("a").first.click()
    expect(desk.locator("h1")).to_have_text("제품 분석 상세")
    expect(desk).to_have_url(re.compile(r"#quotes/o1$"))
    desk.get_by_role("link", name="← 제품 분석 목록").click()
    expect(desk.locator("h1")).to_contain_text("제품 분석 목록")
    # 메일이 없는 발주는 모델명이 제목이다.
    db.execute("DELETE FROM order_mail")
    db.execute("DELETE FROM order_model WHERE id=2")
    desk.visit("quotes")
    expect(rows.nth(1).locator("td:nth-child(3)")).to_have_text("빈 보드")
    # 제목과 메모에 없는 말이어도 요청 칸의 말로 찾는다.
    db.execute("UPDATE sales_order SET memo=''")
    desk.visit("quotes")
    search.fill("발주")
    expect(desk.locator("#list td:nth-child(4)")).to_have_text(["발주"])
    desk.visit("customers/1")
    table = desk.locator("table", has=desk.locator('a[href="#quote/1"]'))
    expect(table.locator("th")).to_have_text(["요청 번호", "고객사", "제목", "제품 종류", "업무 메모", "등록 일시", "상태"])
    expect(desk.locator('a[href="#quotes/o1"]')).to_have_count(0)


@both
def test_states_of_an_order(desk, db):
    """분석이 남으면 접수, 남은 것이 없으면 완료, 모두 취소하면 취소다."""
    def seen(*texts):
        desk.visit("quotes")
        expect(desk.locator("#list tr", has=desk.locator('[href="#quotes/o1"]')).locator("td").last).to_have_text(texts[0])
        desk.visit("quotes/o1")
        expect(desk.locator("h2 em")).to_have_text(texts[0])
        expect(desk.locator("#products tbody td:nth-child(7) em")).to_have_text(list(texts[1:]))

    seen("접수", "분석", "분석")
    finish_analysis(db, 2)
    seen("접수", "분석", "대기")
    change(db, 1, "취소", "규격 변경")
    seen("완료", "취소", "대기")
    change(db, 2, "투입")
    seen("완료", "취소", "투입")
    change(db, 2, "대기")
    change(db, 2, "취소", "중복")
    seen("취소", "취소", "취소")


@both
def test_analyze(desk, db):
    """빈칸을 채운 값은 발주에 먼저 저장되고 신규 분석을 마치면 제품에도 반영된다."""
    desk.visit("quotes/o1")
    expect(desk.locator("#app h2")).to_contain_text(number_of(db))
    expect(desk.locator("#app h2 a")).to_have_text("테스트 전자")
    expect(line(desk, 1).locator("em")).to_have_class("drafting")  # 대기와 다른 색이다.
    expect(line(desk, 1).locator("td")).to_have_text(["빈 보드", "신규", "미입력", "미입력", "1,200", "미정", "분석…", "분석 완료"])
    expect(line(desk, 2).locator("td")).to_have_text(["<i>적은</i> 보드", "신규", "50 × 40 mm", "2 × 3", "10", "2027-01-20", "분석…", "분석 완료"])
    expect(desk.locator("#products tbody tr")).to_have_count(2)  # 반복은 분석하지 않는다.
    expect(desk.locator(".deleteRecord")).to_have_count(0)
    box, before = dialog(desk), db.execute("SELECT spec,version FROM order_model JOIN sales_order o ON o.id=order_id WHERE order_model.id=1").fetchone()
    desk.locator('[data-open="1"]').click()
    expect(box.locator("h2")).to_have_text("제품 수정")
    expect(box.locator(".note").first).to_have_text(FILLED.format("재질, 층수, 두께, 표면처리, 드릴 타수, 최소드릴, 최소회로, 최소간격, Vcut, ARRAY"))
    for name, value in (("material", "FR-4"), ("layers", "2"), ("thickness", "1.6"), ("array_cols", "1"), ("array_rows", "1"), ("cu_outer", ""), ("width", "")):
        expect(box.locator(f"[name={name}]")).to_have_value(value)
    box.get_by_text("취소", exact=True).click()
    # 저장하지 않고 닫았으면 바뀌지 않는다.
    assert db.execute("SELECT spec,version FROM order_model JOIN sales_order o ON o.id=order_id WHERE order_model.id=1").fetchone() == before
    expect(line(desk, 1).locator("td:nth-child(4)")).to_have_text("미입력")
    # 적은 값은 그대로 두고 빈칸에만 넣는다.
    desk.locator('[data-open="2"]').click()
    expect(box.locator(".note").first).to_have_text(FILLED.format("표면처리, 드릴 타수, 최소드릴, 최소회로, 최소간격, Vcut"))
    expect(box.locator("[name=layers]")).to_have_value("4")
    expect(box.locator("[name=array_cols]")).to_have_value("2")
    initial = db.execute("SELECT finish,drill_holes,layers FROM product JOIN order_model m ON product_id=product.id WHERE m.id=2").fetchone()
    box.locator("[name=finish]").fill("OSP")
    box.locator("[name=kit_width]").fill("120")
    box.locator("[name=kit_height]").fill("90")
    box.get_by_role("button", name="저장", exact=True).click()
    said(desk, "제품을 저장했습니다.")
    expect(box).to_be_hidden()
    assert db.execute("SELECT spec->>'finish',spec->'drill_holes',spec->'kit_width',type,analysis FROM order_model WHERE id=2").fetchone() == ("OSP", 8000, 120, "신규", "분석")
    assert db.execute("SELECT finish,drill_holes,layers FROM product JOIN order_model m ON product_id=product.id WHERE m.id=2").fetchone() == initial
    # 빠진 사양이 없으면 묻지 않고 마친다.
    finish(desk, 2).click()
    said(desk, "‘<i>적은</i> 보드’ 모델의 분석을 마쳤습니다. 이제 수주 대기입니다.")
    assert db.execute("SELECT finish,drill_holes,layers FROM product JOIN order_model m ON product_id=product.id WHERE m.id=2").fetchone() == ("OSP", 8000, 4)
    expect(line(desk, 2).locator("em")).to_have_text("대기")
    expect(line(desk, 2).locator("td").last).to_have_text("분석 마침")
    expect(line(desk, 2).locator(".more")).to_have_count(0)
    assert desk.asked == [] and analyses(db)[:3] == ["분석", "완료", ""]
    # 빠진 사양이 있으면 묻고, 그만두면 그대로다.
    desk.agree = False
    finish(desk, 1).click()
    assert desk.asked == ["아직 적지 않은 사양이 있습니다: 재질, 층수, 두께, 외층 동박, PCS 크기. 분석을 마칠까요?"]
    assert analyses(db)[0] == "분석"
    desk.agree = True
    finish(desk, 1).click()
    expect(desk.locator("h2 em")).to_have_text("완료")
    # 물음에 답하고 마쳐도 처음 값은 넣지 않는다.
    assert db.execute("SELECT spec,analysis FROM order_model WHERE id=1").fetchone() == (before[0], "완료")
    # 마친 모델은 보기만 하고 빈칸에 넣지 않는다.
    desk.locator('[data-open="1"]').click()
    expect(box.locator("h2")).to_have_text("제품 보기")
    expect(box.locator(".note")).to_have_text(["분석을 마친 모델입니다. 사양은 발주 상세에서 고칩니다."])
    expect(box.locator("[name=material]")).to_have_value("")
    expect(box.locator("[type=submit]")).to_have_count(0)
    expect(box.locator("[name=material]")).to_be_disabled()
    assert history(db)[-3:] == ["model_edit", "model_analyze", "model_analyze"]


@both
def test_blanks_that_are_not_filled(desk, db):
    """ARRAY 없음에는 배열을 넣지 않고, 내층 동박을 적었으면 층수를 2로 넣어 지우지 않는다."""
    db.execute("""UPDATE order_model SET spec=spec||'{"array_none":true,"cu_inner":"1"}' WHERE id=1""")
    db.execute("UPDATE product SET cu_inner='1' FROM order_model m WHERE m.product_id=product.id AND m.id=1")
    desk.visit("quotes/o1")
    desk.locator('[data-open="1"]').click()
    box = dialog(desk)
    expect(box.locator(".note").first).to_have_text(FILLED.format("재질, 두께, 표면처리, 드릴 타수, 최소드릴, 최소회로, 최소간격, Vcut"))
    expect(box.locator("[name=layers]")).to_have_value("")
    expect(box.locator("[name=cu_inner]")).to_have_value("1")
    expect(box.locator("[name=array_cols]")).to_be_disabled()
    box.locator("[type=submit]").click()
    said(desk, "제품을 저장했습니다.")
    assert db.execute("SELECT spec->'cu_inner',spec->'layers',spec->'array_none',spec->'array_cols',spec->'thickness' FROM order_model WHERE id=1").fetchone() == ("1", None, True, None, 1.6)


@both
def test_new_model_opens_blank(desk, db):
    """발주에서 적는 새 모델은 빈칸으로 열린다. 견적요청과 제품 목록의 새 제품에는 전처럼 처음 값이 있다."""
    box = dialog(desk)
    desk.visit("orders/new?customer=1")
    desk.locator("#orderForm .newProduct").click()
    for name in ("name", "material", "layers", "thickness", "finish", "drill_holes", "min_drill", "min_line", "min_gap", "vcut", "array_cols", "array_rows"):
        expect(box.locator(f"[name={name}]")).to_have_value("")
    box.locator("[name=name]").fill("새 보드")
    box.locator("[type=submit]").click()
    desk.locator("#orderForm [name=quantity]").fill("7")
    desk.locator("#orderForm footer button").click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    spec, = db.execute("SELECT spec FROM order_model ORDER BY id DESC LIMIT 1").fetchone()
    assert {key: value for key, value in spec.items() if value not in (None, False)} == {"name": "새 보드"}
    for route, button in (("quote/1", "#products .newProduct"), ("products", "#app .newProduct")):
        desk.visit(route)
        desk.locator(button).click()
        expect(box.locator("[name=layers]")).to_have_value("2")
        expect(box.locator("[name=material]")).to_have_value("FR-4")


@both
def test_changed_type_still_needs_explicit_finish(desk, db):
    """구분만 바꾼 줄은 분석이 끝날 때까지 투입 대상에서 제외한다."""
    desk.visit("quotes/o1")
    box = dialog(desk)
    for mid in (2, 1):
        desk.locator(f'[data-open="{mid}"]').click()
        expect(box.locator(".note", has_text="분석 중으로 남습니다")).to_have_count(1)
        box.locator("[name=type]").select_option("반복")
        box.locator("[type=submit]").click()
        expect(box).to_be_hidden()
        expect(desk.locator(f'[data-open="{mid}"]')).to_be_visible()
        expect(finish(desk, mid)).to_be_enabled()
        expect(desk.locator(f'[data-update-product="{mid}"]')).not_to_be_checked()
    assert db.execute("SELECT type,analysis,status FROM order_model WHERE order_id=1 ORDER BY id").fetchall() == [
        ("반복", "분석", "대기"), ("반복", "분석", "대기"), ("반복", "", "대기")]
    desk.visit("orders/1")
    expect(desk.locator("#orderForm [name=analysis_required]")).to_have_count(1)
    expect(desk.locator("#orderForm .state em")).to_have_text(["분석", "분석", "대기"])


@both
def test_two_people(desk, db):
    """다른 모델은 함께 분석한다. 같은 모델을 다른 사람이 먼저 바꿨으면 적은 값을 창에 남기고 알린다."""
    def refused(text):
        with desk.expect_event("dialog", lambda asked: asked.message == text):
            finish(desk, 1).click()
        expect(desk.locator("#products [role=status]")).to_be_empty()

    desk.visit("quotes/o1")
    box = dialog(desk)
    desk.locator('[data-open="1"]').click()
    box.locator("[name=thickness]").fill("2.4")
    app.analyze_model(db, analysis(db, 2, True, note="먼저 마침"))
    box.locator("[type=submit]").click()
    said(desk, "제품을 저장했습니다.")
    expect(line(desk, 2).locator("em")).to_have_text("대기")
    assert db.execute("SELECT spec->'thickness' FROM order_model WHERE id=1").fetchone() == (2.4,)
    desk.locator('[data-open="1"]').click()
    box.locator("[name=note]").fill("적던 특이사항")
    app.analyze_model(db, analysis(db, 1, thickness=3))
    box.locator("[type=submit]").click()
    expect(box.locator("[role=status]")).to_have_text("다른 화면에서 이 모델을 먼저 바꿨습니다. 적은 값을 따로 복사해 두고 새로고침해 확인해 주세요.")
    expect(box.locator("[name=note]")).to_have_value("적던 특이사항")
    expect(box.locator("[type=submit]")).to_be_enabled()
    assert db.execute("SELECT spec->'thickness',spec->'note' FROM order_model WHERE id=1").fetchone() == (3, None)
    box.get_by_text("취소", exact=True).click()
    # 옛 사양을 보고 마치려 해도 막고 새 값을 보인다.
    refused("다른 화면에서 이 모델을 먼저 바꿨습니다. 적은 값을 따로 복사해 두고 새로고침해 확인해 주세요.")
    assert analyses(db)[0] == "분석"
    desk.locator('[data-open="1"]').click()
    expect(box.locator("[name=thickness]")).to_have_value("3")
    box.get_by_text("취소", exact=True).click()
    # 그사이 수주 화면에서 모델을 뺐다.
    save(db, 1, model("제어", 1, id=3))
    refused("다른 화면에서 삭제한 모델입니다. 새로고침해 확인해 주세요.")
    expect(desk.locator('[data-open="1"]')).to_have_count(0)


@both
def test_cancel_and_resume(desk, db):
    """분석 중인 모델은 `…`에서 취소만 고른다. 취소한 모델은 재개하면 다시 분석을 받는다."""
    desk.visit("quotes/o1")
    more = desk.locator('[data-model="1"]')
    more.scroll_into_view_if_needed()
    settle(desk)
    more.click()
    expect(desk.locator("#stateMenu button")).to_have_text(["취소"])
    desk.get_by_role("menuitem", name="취소").click()
    give_reason(desk, "규격 변경")
    expect(line(desk, 1).locator("em")).to_have_text("취소")
    expect(more).to_be_focused()
    expect(finish(desk, 1)).to_have_count(0)
    line(desk, 1).locator(".why").click()
    expect(desk.locator("#cancelDialog p")).to_have_text("규격 변경")
    desk.keyboard.press("Escape")
    desk.locator('[data-open="1"]').click()
    expect(dialog(desk).locator(".note")).to_have_text(["취소한 모델이라 고칠 수 없습니다. 재개하면 고칠 수 있습니다."])
    dialog(desk).get_by_text("닫기", exact=True).click()
    settle(desk)
    more.click()
    expect(desk.locator("#stateMenu button")).to_have_text(["재개"])
    desk.get_by_role("menuitem", name="재개").click()
    expect(line(desk, 1).locator("em")).to_have_text("분석")
    assert db.execute("SELECT status,analysis,cancel_reason FROM order_model WHERE id=1").fetchone() == ("대기", "분석", "")


@both
def test_memo_and_mail(desk, db):
    """업무 메모와 연결 메일은 발주의 것이다. 적던 메모와 펼친 메일은 모델을 저장해도 남고, 버린 메모는 발주 상세로 따라가지 않는다."""
    desk.visit("quotes/o1")
    memo, letter = desk.locator("#memoText"), desk.locator(".linked details")
    expect(memo).to_have_value("급한 발주\n둘째 줄")
    expect(letter).to_have_count(1)
    letter.locator("summary").click()
    expect(letter.locator(".letter")).to_contain_text("새 보드 부탁드립니다.")
    memo.fill("적던 메모")
    finish(desk, 2).click()
    said(desk, "‘<i>적은</i> 보드’ 모델의 분석을 마쳤습니다. 이제 수주 대기입니다.")
    expect(memo).to_have_value("적던 메모")
    expect(letter).to_have_attribute("open", "")
    desk.locator("#memo button").click()
    expect(desk.locator("#memo [role=status]")).to_have_text("업무 메모를 저장했습니다.")
    assert db.execute("SELECT memo FROM sales_order WHERE id=1").fetchone() == ("적던 메모",)
    for start, target in (("quotes/o1", "orders/1"), ("orders/1", "quotes/o1")):
        desk.visit(start)
        memo.fill("버린 메모")
        desk.evaluate(f"location.hash='{target}'")
        expect(desk.locator("#orderForm" if target == "orders/1" else "#analysis")).to_be_visible()
        expect(memo).to_have_value("적던 메모")
        assert desk.asked[-1].startswith("저장하지 않은 내용이 있습니다.") and not desk_value(desk, "desk=>desk.unsaved()")


@both
def test_estimate(desk, db):
    """분석을 마친 모델이 있으면 반복까지 넣어 견적서를 만든다. 발주의 메일이 견적서에 이어지고, 분석 중이거나 취소한 모델은 묻고 뺀다."""
    change(db, 3, "취소", "중복")
    desk.visit("quotes/o1")
    panel, button = desk.locator(".orderEstimates"), desk.locator("#quoteOrder")
    expect(panel.locator("b span")).to_have_text("0")
    expect(panel.locator("small")).to_have_text("제품 분석을 마치면 견적서를 만들 수 있습니다.")
    expect(button).to_be_disabled()
    finish(desk, 2).click()
    expect(button).to_be_enabled()
    save(db, 1, model("빈 보드", 4, id=1, type="신규", quantity=1200), model("<i>적은</i> 보드", 5, id=2, type="신규", array_cols=2, array_rows=3, **FULL), model("제어", 1, 7))
    desk.visit("quotes/o1")
    desk.locator("#memoText").fill("적던 메모")
    button.click()
    assert desk.asked.pop() == "업무 메모를 먼저 저장해 주세요."
    desk.locator("#memoText").fill("급한 발주\n둘째 줄")
    desk.agree = False
    button.click()
    assert desk.asked == ["모델 2개로 견적서를 만듭니다.\n빠지는 모델: 분석 중 1개, 취소 1개\n\n만들까요?"]
    assert db.execute("SELECT count(*) FROM estimate").fetchone() == (0,)
    desk.agree = True
    button.click()
    expect(desk).to_have_url(re.compile("#quote/2$"))
    sheet, = db.execute("SELECT sheet FROM estimate WHERE id=2").fetchone()
    assert [cell["cells"]["model"] for cell in sheet["rows"]] == ["<i>적은</i> 보드", "제어"]
    assert db.execute("SELECT mid FROM estimate_mail").fetchall() == [(2,)]
    desk.visit("quotes/o1")
    expect(panel.locator("a")).to_have_attribute("href", "#quote/2")
    expect(panel.locator("em")).to_have_text("작성 중")


@pytest.mark.parametrize("allowed", ["quotes", "orders", ""])
def test_permissions(desk, db, monkeypatch, allowed):
    """제품을 고칠 수 없으면 사양을 바꾸지 않고 분석을 마칠 수 있다. 제품 분석을 고칠 수 없으면 보기만 한다."""
    permit(monkeypatch, *filter(None, [allowed]))
    desk.visit("quotes/o1")
    box, quotes = dialog(desk), allowed == "quotes"
    expect(line(desk, 1).locator(".more")).to_have_count(int(allowed == "orders"))
    expect(desk.locator("#memo button")).to_have_count(int(allowed == "orders"))
    expect(desk.locator("#quoteOrder")).to_have_count(0)
    expect(finish(desk, 1)).to_be_enabled(enabled=quotes)
    desk.locator('[data-open="1"]').click()
    # 제품을 고칠 수 없는 사람의 창에는 처음 값을 넣지 않는다.
    expect(box.locator("[name=material]")).to_have_value("")
    expect(box.locator("[name=material]")).to_be_disabled()
    expect(box.locator("[type=submit]")).to_have_count(int(quotes))
    if not quotes:
        expect(box.locator(".note")).to_have_text(["조회 전용입니다."])
        return
    expect(box.locator(".note").first).to_have_text("제품은 조회 전용입니다. 구분, KIT 크기, ARRAY만 변경할 수 있습니다.")
    box.locator("[name=array_cols]").fill("4")
    box.locator("[name=array_rows]").fill("2")
    box.locator("[type=submit]").click()
    said(desk, "제품을 저장했습니다.")
    finish(desk, 1).click()
    expect(line(desk, 1).locator("em")).to_have_text("대기")
    assert db.execute("SELECT spec->'array_cols',spec->'material',analysis FROM order_model WHERE id=1").fetchone() == (4, None, "완료")


def test_wrong_address(desk, db):
    """분석할 모델이 없는 발주와 없는 발주는 목록으로 간다."""
    for route in ("quotes/o2", "quotes/o99", "quotes/o", "quotes/ox"):
        desk.visit(route)
        expect(desk.locator("h1")).to_have_text("제품 분석 목록")
        expect(desk).to_have_url(re.compile("#quotes$"))


def test_finish_waits_for_the_answer(desk, db):
    """답을 기다리는 동안 [분석 완료]를 또 누를 수 없다. 연결이 끊기면 다시 누를 수 있다."""
    desk.visit("quotes/o1")
    held = hold(desk, "**/order-analysis")
    finish(desk, 2).click()
    wait_for(desk, held)
    expect(finish(desk, 2)).to_be_disabled()
    held[0].abort()
    expect(finish(desk, 2)).to_be_enabled()
    assert desk.asked == ["새로고침해 모델의 상태를 확인해 주세요."] and analyses(db)[1] == "분석"
