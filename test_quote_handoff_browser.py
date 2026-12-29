"""제품 분석 화면의 견적의뢰 차단과 재시도."""
import pytest

import app
import identity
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
    expect(page.locator(f'[data-review="{item}"]')).to_have_value(decision)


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
