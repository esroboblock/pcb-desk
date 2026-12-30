"""제품 분석 화면의 견적의뢰 차단과 재시도."""
import pytest

import app
import identity
from conftest import finish_analysis, handoff_data, seen
from test_estimate import change, save, sheet_of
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
    desk.visit("quote/1")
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
    expect(desk).to_have_url(desk.url.split("#")[0] + "#quote/1")
    desk.visit("quote/1")
    expect(issue).to_have_count(0)
    expect(desk.locator("#estimateState")).to_contain_text("견적 대기")


@both
def test_review_failure_keeps_choice(desk, db):
    desk.visit("quote/1")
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


def open_request_with_proof(desk, db):
    original = model("제어", product=1, type="신규", material="FR-4", via="HP", array_cols=1, array_rows=1)
    order = app.create_order(db, new_order(original))
    finish_analysis(db)
    app.update_item(db, dict(action="update", quote=1, item=1, type="신규",
                             array_cols=1, array_rows=1, kit_width=None, kit_height=None, seen=seen(db, item=1)))
    desk.visit("quote/1")
    return order, original


def replace_proof(db, order, original, replacement):
    save_order(db, order, model("제어", product=1, type="신규", id=1, thickness=2, array_cols=1, array_rows=1))
    if replacement:
        app.create_order(db, new_order(original))
        finish_analysis(db)


@both
def test_proof_changes_before_first_review(desk, db):
    """저장 전 바뀐 분석 근거는 새 번호를 확인해 다시 저장할 때까지 의뢰에 쓸 수 없다."""
    order, original = open_request_with_proof(desk, db)
    confirm(desk, 2, "완료")
    select = desk.locator('[data-review="1"]')
    cell = desk.locator(".review", has=select)
    expect(cell).to_contain_text("발주 모델 #1")
    select.select_option("승계")
    replace_proof(db, order, original, replacement=True)
    with desk.expect_response("**/quote-review") as refused:
        desk.locator('[data-save-review="1"]').click()
    assert refused.value.status == 409
    assert refused.value.request.post_data_json["source"] == {"kind": "order_model", "id": 1}
    expect(cell).to_contain_text("발주 모델 #2")
    expect(select).to_have_value("미검토")
    expect(desk.locator("#issue")).to_be_disabled()
    assert db.execute("SELECT analysis_result,analysis_source FROM quote_item WHERE id=1").fetchone() == ("미검토", None)
    assert db.execute("SELECT count(*) FROM business_history WHERE action='item_review' AND related_id=1").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM estimate").fetchone() == (0,)
    confirm(desk, 1, "승계")
    expect(desk.locator("#issue")).to_be_enabled()
    assert db.execute("SELECT analysis_source FROM quote_item WHERE id=1").fetchone() == ({"kind": "order_model", "id": 2},)
    desk.locator("#issue").click()
    expect(desk).to_have_url(desk.url.split("#")[0] + "#quote/1")


@both
@pytest.mark.parametrize("replacement", [False, True])
def test_inherited_proof_must_be_reviewed_after_conflict(desk, db, replacement):
    """발주 사양을 고친 사이 의뢰하면 409를 받고 다시 검토해야 한다. 같은 사양의 다른 근거도 재확인한다."""
    order, original = open_request_with_proof(desk, db)
    confirm(desk, 1, "승계")
    confirm(desk, 2, "완료")
    issue = desk.locator("#issue")
    expect(issue).to_be_enabled()
    replace_proof(db, order, original, replacement)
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
    expect(desk).to_have_url(desk.url.split("#")[0] + "#quote/1")


def conflicting_boards(db):
    """같은 제품의 신규 두 줄을 서로 다른 두께로 검토한다."""
    db.execute("UPDATE quote_item SET type='신규',spec=jsonb_set(spec,'{thickness}','1.6') WHERE id=1")
    app.update_item(db, dict(quote=1, action="add", product=1, type="신규", thickness=2.0))
    db.execute("UPDATE quote_item SET type='반복' WHERE id=2")


@both
def test_handoff_requires_one_default_per_product_and_retries(desk, db, monkeypatch):
    conflicting_boards(db)
    monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(identity.DEFAULT_USER.actor_id, "사양 담당", {"quotes"}))
    desk.visit("quote/1")
    confirm(desk, 1, "완료")
    confirm(desk, 2, "완료", update=True)
    confirm(desk, 3, "완료")
    choices = desk.locator("#products [data-default-item]")
    issue = desk.locator("#issue")
    expect(choices).to_have_count(2)
    expect(choices.locator("..").first).to_contain_text("두께 1.6")
    expect(choices.locator("..").last).to_contain_text("두께 2")
    expect(desk.locator("[data-default-item]:checked")).to_have_count(0)
    expect(issue).to_be_disabled()
    choices.first.check()
    choices.last.check()
    expect(choices.first).not_to_be_checked()
    expect(issue).to_be_enabled()
    desk.route("**/estimates", lambda route: route.fulfill(status=409, json={"message": "다시 확인하세요."}), times=1)
    with desk.expect_event("dialog"):
        issue.click()
    expect(choices.last).to_be_checked()
    expect(issue).to_be_enabled()
    with desk.expect_response("**/estimates") as sent:
        issue.click()
    assert sent.value.status == 201
    assert sent.value.request.post_data_json["default_items"] == [3]
    expect(desk.locator("#estimateState")).to_contain_text("견적 대기")
    assert db.execute("SELECT thickness FROM product WHERE id=1").fetchone() == (2.0,)
    desk.visit("quote/1/analysis")
    expect(choices).to_have_count(0)
    expect(desk.locator("#products tbody tr").nth(0)).not_to_contain_text("제품 기본 사양 갱신")
    expect(desk.locator("#products tbody tr").nth(1)).to_contain_text("제품 기본 사양 갱신")
    expect(desk.locator("#products tbody tr").nth(2)).to_contain_text("제품 기본 사양 갱신")


@both
def test_different_defaults_for_two_products_and_review_version_change(desk, db, monkeypatch):
    conflicting_boards(db)
    db.execute("UPDATE quote_item SET type='신규' WHERE id=2")
    app.update_item(db, dict(quote=1, action="add", product=3, type="신규", thickness=2.4))
    handoff_data(db, 1)
    desk.visit("quote/1")
    groups = desk.locator("#products fieldset.defaultSpecs")
    issue = desk.locator("#issue")
    expect(groups).to_have_count(2)
    groups.first.get_by_role("radio").last.check()
    expect(issue).to_be_disabled()
    groups.last.get_by_role("radio").first.check()
    expect(issue).to_be_enabled()
    # 차이 항목은 두께뿐이어도 검토할 공통 사양이 달라졌으면 이전 판단을 가져오지 않는다.
    db.execute("UPDATE quote SET review_version=review_version+1 WHERE id=1")
    with desk.expect_response("**/estimates") as stale:
        issue.click()
    assert stale.value.status == 409
    expect(groups.locator("input:checked")).to_have_count(0)
    expect(issue).to_be_disabled()
    groups.first.get_by_role("radio").first.check()
    groups.last.get_by_role("radio").last.check()
    expect(issue).to_be_enabled()
    with monkeypatch.context() as context:
        context.setattr(identity, "DEFAULT_USER", identity.Actor(identity.DEFAULT_USER.actor_id, "조회", set()))
        with desk.expect_response("**/estimates") as blocked:
            issue.click()
        assert blocked.value.status == 403
        expect(groups.locator("input:checked")).to_have_count(2)
        desk.reload()
        expect(groups).to_have_count(0)
        expect(issue).to_have_count(0)
    desk.reload()
    groups.first.get_by_role("radio").first.check()
    groups.last.get_by_role("radio").last.check()
    with desk.expect_response("**/estimates") as answer:
        issue.click()
    assert answer.value.status == 201
    assert sorted(answer.value.request.post_data_json["default_items"]) == [1, 4]


@both
def test_default_selected_again_after_sales_spec_changes(desk, db):
    conflicting_boards(db)
    app.create_estimate(db, {**handoff_data(db, 1), "default_items": [1]})
    change(db, "start")
    rows = sheet_of(db)["rows"]
    for line in rows:
        if line["quote_item"] in (1, 3):
            line["cells"]["thickness"] = "1.7" if line["quote_item"] == 1 else "2.2"
    save(db, rows)
    desk.visit("quote/1")
    box = desk.locator("#reanalysis")
    expect(box.locator("[data-decision]")).to_have_count(2)
    for choice in box.locator("[data-decision]:enabled").all():
        choice.select_option("required")
    box.locator("[data-decide]").click()
    box.locator("a").click()
    expect(desk.locator("#products [data-review]")).to_have_count(2)
    confirm(desk, 1, "완료")
    confirm(desk, 3, "완료")
    issue = desk.locator("#issue")
    expect(issue).to_be_disabled()
    expect(desk.locator("#products [data-default-item]:checked")).to_have_count(0)
    desk.locator('[data-default-item="3"]').check()
    with desk.expect_response("**/estimates") as sent:
        issue.click()
    assert sent.value.request.post_data_json["default_items"] == [3]
    expect(box.locator("[data-confirm-price]")).to_have_count(2)
    assert db.execute("SELECT thickness FROM product WHERE id=1").fetchone() == (2.2,)
