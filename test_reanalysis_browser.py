"""영업 작성 중 변경 품목의 판단, 재분석, 재인계와 가격 확인."""
import pytest

import app
import identity
from test_estimates_browser import both, choose, desk, expect, page, said  # noqa: F401
from test_estimate import change, finish_reanalysis, row, save, sheet_of
from test_late_reply import settle, type_cell
from test_product_dialog import give_reason

pytestmark = pytest.mark.browser


def store(desk):
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_contain_text("저장했습니다")


@both
def test_decide_changed_specs_together(desk):
    desk.visit("quote/1")
    type_cell(desk, "1.6", "thickness")
    desk.locator('.grid [data-r="1"][data-key=thickness]').click()
    desk.keyboard.type("2.0")
    desk.keyboard.press("Enter")
    store(desk)
    box = desk.locator("#reanalysis")
    expect(box.locator("[data-decision]")).to_have_count(2)
    expect(box).to_contain_text("1.6")
    expect(box).to_contain_text("2.0")
    for option in box.locator("[data-decision]").all():
        option.select_option("skip")
    box.locator("[data-decide]").click()
    expect(box).to_be_hidden()
    type_cell(desk, "500", "pcs")
    type_cell(desk, "1000", "price")
    store(desk)
    expect(box).to_be_hidden()


@both
def test_direct_quote_needs_initial_analysis_and_price_check(desk, db):
    eid = app.create_estimate(db, {"customer": 1})
    desk.visit(f"quote/{eid}")
    type_cell(desk, "신규 제어판")
    type_cell(desk, "100", "pcs")
    type_cell(desk, "2000", "price")
    store(desk)
    box = desk.locator("#reanalysis")
    expect(box.locator("[data-decision]")).to_be_disabled()
    expect(box.locator("[data-decision]")).to_have_value("required")
    expect(desk.locator("[data-act=complete]")).to_be_disabled()
    box.locator("[data-decide]").click()
    expect(desk.locator("#estimateState")).to_contain_text("분석 중")
    expect(desk.locator("[data-act=copy],.findMail")).to_have_count(0)
    desk.visit("quotes")
    desk.locator(f'#list a[href="#quote/{eid}/analysis"]').first.click()
    expect(desk.locator("#products [data-review]")).to_have_count(1)
    desk.locator("#products [data-open]").click()
    dialog = desk.locator("#productDialog")
    dialog.locator("[name=thickness]").fill("1.8")
    dialog.locator("[type=submit]").click()
    expect(dialog).to_be_hidden()
    desk.locator("#products [data-review]").select_option("완료")
    desk.locator("#products [data-save-review]").click()
    desk.locator("#issue:enabled").click()
    expect(desk).to_have_url(desk.url.split("#")[0] + f"#quote/{eid}")
    expect(box).to_contain_text("신규 제어판")
    expect(box).to_contain_text("1.8")
    expect(box).to_contain_text("2,000")
    box.locator("[data-confirm-price]").check()
    box.locator("[data-confirm-prices]").click()
    expect(box).to_be_hidden()


def test_reanalysis_role_loss_retry_and_stale_tab(desk, db, monkeypatch):
    desk.visit("quote/1")
    type_cell(desk, "2.4", "thickness")
    store(desk)
    box = desk.locator("#reanalysis")
    choice, submit = box.locator("[data-decision]"), box.locator("[data-decide]")
    choice.select_option("skip")
    actor = identity.DEFAULT_USER
    with monkeypatch.context() as m:
        m.setattr(identity, "DEFAULT_USER", identity.Actor(actor.actor_id, "조회자", set()))
        with desk.expect_response("**/estimate-status") as blocked:
            submit.click()
        assert blocked.value.status == 403
        expect(box.locator("[role=status]")).not_to_be_empty()
        expect(choice).to_have_value("skip")
        desk.reload()
        expect(box.locator("[data-decision]")).to_be_disabled()
        expect(submit).to_have_count(0)
    desk.reload()
    choice.select_option("skip")
    desk.route("**/estimate-status", lambda route: route.abort(), times=1)
    submit.click()
    expect(box.locator("[role=status]")).to_contain_text("저장 결과")
    expect(choice).to_have_value("skip")
    submit.click()
    expect(box).to_be_hidden()
    type_cell(desk, "1.4", "thickness")
    store(desk)
    choice.select_option("skip")
    db.execute("UPDATE quote SET version=version+1 WHERE id=1")
    with desk.expect_response("**/estimate-status") as stale:
        submit.click()
    assert stale.value.status == 409
    box.get_by_role("button", name="최신 사양과 가격 다시 확인").click()
    expect(choice).to_have_value("")
    choice.select_option("skip")
    submit.click()
    expect(box).to_be_hidden()


@pytest.mark.parametrize("handed", [False, True])
def test_discard_revision_during_and_after_analysis(desk, db, handed):
    save(db, [row(model="원본", pcs=100, price=500)])
    finish_reanalysis(db)
    change(db, "complete")
    original = sheet_of(db)
    change(db, "revise")
    desk.visit("quote/1")
    type_cell(desk, "1.8", "thickness")
    store(desk)
    box = desk.locator("#reanalysis")
    box.locator("[data-decision]:enabled").select_option("required")
    box.locator("[data-decide]").click()
    expect(desk.locator("#estimateState")).to_contain_text("분석 중")
    box.locator("a").click()
    expect(desk.locator("#app h2 .state")).to_contain_text("분석 중")
    expect(desk.locator("#app h2 [data-state]")).to_have_count(0)
    if handed:
        desk.locator("#products [data-review]").select_option("완료")
        desk.locator("#products [data-save-review]").click()
        desk.locator("#issue:enabled").click()
        expect(box.locator("[data-confirm-price]")).to_be_visible()
    else:
        desk.visit("quote/1")
    choose(desk, "개정 폐기")
    expect(desk.locator("#estimateState")).to_contain_text("발행 완료")
    expect(box).to_be_hidden()
    assert sheet_of(db) == original
    assert db.execute("SELECT sheet FROM quote_revision WHERE quote_id=1 AND revision=1").fetchone() == (original,)


def test_canceled_draft_cannot_submit_decisions(desk):
    desk.visit("quote/1")
    type_cell(desk, "1.3", "thickness")
    store(desk)
    choose(desk, "취소")
    dialog = desk.locator("#cancelDialog")
    dialog.locator("textarea").fill("요청 보류")
    dialog.locator("button").last.click()
    expect(desk.locator("#estimateState")).to_contain_text("취소")
    expect(desk.locator("#reanalysis [data-decision]")).to_be_disabled()
    expect(desk.locator("[data-decide]")).to_have_count(0)
    choose(desk, "재개")
    expect(desk.locator("#reanalysis [data-decision]")).to_be_enabled()


def test_reanalysis_only_selected_item_blocks_publish_until_price_confirmed(desk, db):
    cells = sheet_of(db)["rows"]
    for line in cells:
        line["cells"].update(price="220", pcs="100")
    save(db, cells)
    desk.visit("quote/1")
    type_cell(desk, "1.7", "thickness")
    publish = desk.locator("[data-act=complete]")
    publish.click()
    box = desk.locator("#reanalysis")
    expect(publish).to_be_disabled()
    expect(box.locator("[data-decision]")).to_have_count(1)
    box.locator("[data-decision]").select_option("required")
    box.locator("[data-decide]").click()
    expect(desk.locator("#estimateState")).to_contain_text("분석 중")
    expect(desk.locator("[data-act=copy]")).to_have_count(0)
    expect(publish).to_have_count(0)
    box.locator("a").click()
    expect(desk.locator("#products [data-review]")).to_have_count(1)
    desk.locator("#products [data-review]").select_option("완료")
    desk.locator("#products [data-save-review]").click()
    desk.locator("#issue:enabled").click()
    check = box.locator("[data-confirm-price]")
    expect(check).to_have_count(1)
    expect(box.locator("li")).to_have_count(1)
    expect(box).to_contain_text("22,000")
    desk.locator('[data-act="start"]').click()
    expect(publish).to_be_disabled()
    check.check()
    box.locator("[data-confirm-prices]").click()
    expect(publish).to_be_enabled()
    publish.click()
    expect(desk.locator("#estimateState")).to_contain_text("발행 완료")


@both
@pytest.mark.parametrize("direct", [False, True], ids=["메일", "직접 작성"])
def test_canceled_analysis_resumes_on_request_screen_only(desk, db, monkeypatch, direct):
    """취소 전 단계가 분석 중이면 영업의 재개를 숨기고 담당자에게 건과 취소 사유를 보여 준다."""
    eid = app.create_estimate(db, {"customer": 1}) if direct else 1
    desk.visit(f"quote/{eid}")
    if direct:
        type_cell(desk, "직접 입력 보드")
    else:
        type_cell(desk, "1.7", "thickness")
    store(desk)
    box = desk.locator("#reanalysis")
    if not direct:
        box.locator("[data-decision]").select_option("required")
    box.locator("[data-decide]").click()
    expect(desk.locator("#estimateState")).to_contain_text("분석 중")

    actor = identity.DEFAULT_USER.actor_id
    route = f"quote/{eid}/analysis"
    button = desk.locator(f'#app h2 [data-state="{eid}"]')

    def as_analyst():
        monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(actor, "사양팀", {"quotes"}))
        desk.visit("quotes")
        desk.locator(f'#list a[href="#{route}"]').first.click()
        expect(desk.locator("#app h1")).to_have_text("제품 분석 상세")

    as_analyst()
    button.click()
    desk.get_by_role("menuitem", name="취소", exact=True).click()
    give_reason(desk, "분석 자료 보류")
    expect(desk.locator("#app h2 .state")).to_contain_text("취소")
    monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(actor, "영업팀", {"estimates"}))
    desk.visit(f"quote/{eid}")
    expect(desk.locator("#estimateState")).to_contain_text("취소")
    expect(desk.locator("#estimateState [data-estimate]")).to_have_count(0)

    as_analyst()
    desk.locator("#app h2 [data-why]").click()
    expect(desk.locator("#cancelDialog")).to_contain_text("분석 자료 보류")
    desk.keyboard.press("Escape")
    settle(desk)
    button.click()
    desk.get_by_role("menuitem", name="재개", exact=True).click()
    expect(desk.locator("#app h2 .state")).to_contain_text("분석 중")
    expect(desk.locator("#products [data-review]")).to_be_enabled()
    assert db.execute("SELECT stage,canceled,cancel_reason FROM quote WHERE id=%s", (eid,)).fetchone() == (
        "분석 중", False, "")
