"""제품 분석 화면의 견적의뢰 차단과 재시도."""
import pytest

import app
import identity
from conftest import finish_analysis, seen
from test_order import model, new_order, save as save_order
from test_quote_requests_browser import both, desk, page  # noqa: F401

expect = pytest.importorskip("playwright.sync_api").expect
pytestmark = pytest.mark.browser


def confirm(page, item, decision, update=False):
    page.locator(f'[data-review="{item}"]').select_option(decision)
    if update:
        page.locator(f'[data-update-product="{item}"]').check()
    with page.expect_response("**/quote-review") as answer:
        page.locator(f'[data-save-review="{item}"]').click()
    assert answer.value.status == 204
    expect(page.locator(f'[data-review="{item}"] option[selected]')).to_have_attribute("value", decision)


@both
def test_block_then_retry_handoff(desk, db, monkeypatch):
    monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(identity.DEFAULT_USER.actor_id, "분석자", {"quotes"}))
    db.execute("UPDATE quote_item SET type='반복'")
    app.update_item(db, dict(quote=1, action="create", name="분석할 보드"))
    desk.visit("quotes/1")
    issue = desk.locator("#issue")
    expect(issue).to_be_disabled()
    confirm(desk, 1, "불필요")
    confirm(desk, 2, "완료", update=True)
    expect(desk.locator("#remainingReview")).to_contain_text("분석할 보드")
    expect(issue).to_be_disabled()
    confirm(desk, 3, "분석")
    expect(issue).to_be_disabled()
    confirm(desk, 3, "완료")
    expect(issue).to_be_enabled()
    desk.route("**/estimates", lambda route: route.fulfill(status=409, json={"message": "품목을 확인하세요."}), times=1)
    with desk.expect_event("dialog"):
        issue.click()
    assert "품목을 확인하세요." in desk.asked
    expect(desk.locator('[data-update-product="2"]')).to_be_checked()
    expect(issue).to_be_enabled()
    issue.click()
    expect(desk).to_have_url(desk.url.split("#")[0] + "#estimates/1")
    desk.visit("quotes/1")
    expect(issue).to_have_count(0)
    expect(desk.locator('a[href="#estimates/1"]')).to_be_visible()


@both
def test_review_failure_keeps_choice(desk, db):
    desk.visit("quotes/1")
    decision = desk.locator('[data-review="1"]')
    save = desk.locator('[data-save-review="1"]')
    decision.select_option("완료")
    desk.route("**/quote-review", lambda route: route.abort(), times=1)
    with desk.expect_event("dialog"):
        save.click()
    expect(decision).to_have_value("완료")
    expect(save).to_be_enabled()
    expect(desk.locator("#issue")).to_be_disabled()
    save.click()
    expect(desk.locator("#products [role=status]")).to_have_text("검토 결과를 저장했습니다.")
    desk.reload()
    expect(decision).to_have_value("완료")


@both
@pytest.mark.parametrize("replacement", [False, True])
def test_inherited_proof_must_be_reviewed_after_conflict(desk, db, replacement):
    """발주 사양을 고친 사이 의뢰하면 409를 받고 다시 검토해야 한다. 같은 사양의 다른 근거도 재확인한다."""
    original = model("제어", product=1, type="신규", material="FR-4", via="HP", array_cols=1, array_rows=1)
    order = app.create_order(db, new_order(original))
    finish_analysis(db)
    app.update_item(db, dict(action="update", quote=1, item=1, type="신규",
                             array_cols=1, array_rows=1, kit_width=None, kit_height=None, seen=seen(db, item=1)))
    desk.visit("quotes/1")
    confirm(desk, 1, "승계")
    confirm(desk, 2, "완료")
    issue = desk.locator("#issue")
    expect(issue).to_be_enabled()
    save_order(db, order, model("제어", product=1, type="신규", id=1, thickness=2, array_cols=1, array_rows=1))
    if replacement:
        app.create_order(db, new_order(original))
        finish_analysis(db)
    with desk.expect_response("**/estimates") as refused, desk.expect_event("dialog"):
        issue.click()
    assert refused.value.status == 409
    expect(issue).to_be_disabled()
    expect(desk.locator("#remainingReview")).to_contain_text("승계 근거 재검토 필요")
    save = desk.locator('[data-save-review="1"]')
    if replacement:
        expect(save).to_be_enabled()
        confirm(desk, 1, "승계")
    else:
        expect(save).to_be_disabled()
        confirm(desk, 1, "완료")
    expect(issue).to_be_enabled()
    issue.click()
    expect(desk).to_have_url(desk.url.split("#")[0] + "#estimates/1")
