"""통합 견적의 옛 주소, 접수와 영업 인계 및 발행본별 발송."""
import pytest

import app
from conftest import handoff_data
from test_estimate import change, finish_reanalysis, row, save
from test_quote_requests_browser import both, desk, page  # noqa: F401

expect = pytest.importorskip("playwright.sync_api").expect
pytestmark = pytest.mark.browser


@both
def test_legacy_routes_have_separate_namespaces(desk, db):
    """기존 요청 1과 옛 견적서 1의 번호가 같아도 원본·인쇄·발행본은 각각 맞는 견적에 이어진다."""
    old_no = "Q-2512250001"
    db.execute("UPDATE quote SET legacy_number=%s WHERE id=1", (old_no,))
    eid = app.create_estimate(db, handoff_data(db, 1))
    other = app.create_estimate(db, {"customer": 2})
    save(db, [row(model="이관한 메인 보드", pcs=10, price=500)], other)
    finish_reanalysis(db, other)
    change(db, "complete", eid=other)
    db.execute("INSERT INTO legacy_estimate_map(estimate_id,quote_id) VALUES (1,%s),(2,%s)", (other, eid))
    first, second = [number for number, in db.execute("SELECT number FROM quote ORDER BY id")]
    assert first is None and db.execute("SELECT id FROM quote WHERE id=1").fetchone() == (eid,)
    first = f"초안 #{eid}"
    desk.visit("quotes/1")
    expect(desk).to_have_url(desk.url.split("#")[0] + "#quote/1")
    expect(desk.locator("#app h2")).to_contain_text(first)
    expect(desk.locator("#estimateState")).to_contain_text("견적 대기")
    expect(desk.locator("#sheetForm, .deleteRecord")).to_have_count(0)
    desk.visit("estimates/1")
    expect(desk).to_have_url(desk.url.split("#")[0] + f"#quote/{other}")
    expect(desk.locator("#app h2")).to_contain_text(second)
    desk.visit("estimates/1/1")
    expect(desk).to_have_url(desk.url.split("#")[0] + f"#quote/{other}/1")
    expect(desk.locator("#app h2")).to_contain_text("R1")
    expect(desk.locator("#app")).to_contain_text("이관한 메인 보드")
    desk.goto(desk.url.split("#")[0] + "#print/1/1")
    expect(desk).to_have_url(desk.url.split("#")[0] + f"#quote-print/{other}/1")
    expect(desk.locator("#app")).to_contain_text("이관한 메인 보드")
    desk.visit("estimates")
    desk.locator(".search input").fill(old_no)
    expect(desk.locator("#list tr a[href='#quote/1']")).to_be_visible()
    expect(desk.locator(f"#list tr a[href='#quote/{other}']")).to_have_count(0)
    desk.visit("quotes")
    desk.locator(".search input").fill(old_no)
    expect(desk.locator("#list tr a[href='#quote/1']").first).to_be_visible()


@both
def test_sales_handoff_keeps_internal_id_and_original_mail(desk, db):
    """원본은 고정한다. 영업에서 작성 시작 후에도 내부 ID를 쓰고, 복사본은 같은 메일에 자동 등록하지 않는다."""
    before, = db.execute("SELECT number FROM quote WHERE id=1").fetchone()
    assert before is None
    app.create_estimate(db, handoff_data(db, 1))
    desk.visit("quote/1")
    expect(desk.locator("#estimateState")).to_contain_text("견적 대기")
    expect(desk.locator("#sheetForm")).to_have_count(0)
    desk.locator("[data-act=start]").click()
    expect(desk.locator("#sheetForm")).to_be_visible()
    expect(desk.locator("#estimateState")).to_contain_text("작성 중")
    letter = desk.locator('#linkedMails [data-mail="1"]')
    expect(letter).to_contain_text("원본 메일")
    expect(letter.locator(".remove")).to_have_count(0)
    expect(letter.locator("input")).to_be_editable()
    desk.locator("[data-act=copy]").click()
    expect(desk).to_have_url(desk.url.split("#")[0] + "#quote/2")
    expect(desk.locator('#linkedMails [data-mail="1"]')).to_have_count(0)
    expect(desk.locator('a[href="#quote/1"]')).to_contain_text("초안 #1")
    original, copy = db.execute("SELECT number,mid,copied_from FROM quote ORDER BY id").fetchall()
    assert original == (before, 1, None)
    assert copy[0] is None and copy[1:] == (None, 1)


@both
def test_correcting_older_send_preserves_current_revision(desk, db):
    """두 발행본에 같은 시각의 발송이 있어도 선택한 이전 기록만 정정한다."""
    app.create_estimate(db, handoff_data(db, 1))
    change(db, "start")
    save(db, [row(model="제어", pcs=100, price=1200)])
    finish_reanalysis(db)
    for action in ("complete", "send", "revise", "complete"):
        change(db, action)
    desk.visit("quote/1")
    expect(desk.locator("#estimateState")).to_contain_text("발행 완료")
    desk.locator('[data-send-revision="1/1"]').click()
    expect(desk.locator('[data-unsend^="1/1/"]')).to_have_count(2)
    expect(desk.locator("#estimateState")).to_contain_text("발행 완료")
    desk.locator('[data-send-revision="1/2"]').click()
    expect(desk.locator("#estimateState")).to_contain_text("발송 완료")
    desk.locator('[data-unsend="1/1/1"]').click()
    dialog = desk.locator("#cancelDialog")
    dialog.locator("textarea").fill("이전 발행본 입력 오류")
    dialog.locator("button").last.click()
    expect(desk.locator('[data-unsend^="1/1/"]')).to_have_count(1)
    expect(desk.locator('[data-unsend^="1/2/"]')).to_have_count(1)
    expect(desk.locator("#estimateState")).to_contain_text("발송 완료")
    assert db.execute("SELECT send_id,revision,reason FROM quote_unsend").fetchall() == [(1, 1, "이전 발행본 입력 오류")]


@both
def test_old_tab_must_reload_before_saving(desk, db):
    from test_late_reply import type_cell

    app.create_estimate(db, handoff_data(db, 1))
    change(db, "start")
    other = app.create_estimate(db, {"customer": 2})
    db.execute("INSERT INTO legacy_estimate_map(estimate_id,quote_id) VALUES (1,%s),(2,1)", (other,))
    before = db.execute("SELECT sheet,version FROM quote ORDER BY id").fetchall()
    desk.visit("quote/1")

    def old_tab(route):
        headers = dict(route.request.headers)
        headers.pop("x-quote-identity", None)
        route.continue_(headers=headers)

    desk.route("**/estimate-sheet", old_tab, times=1)
    type_cell(desk, "이전 화면 입력")
    with desk.expect_response("**/estimate-sheet") as rejected:
        desk.locator("#sheetForm [type=submit]").click()
    assert rejected.value.status == 409
    expect(desk.locator("#sheetForm footer [role=status]")).to_contain_text("새로고침")
    assert db.execute("SELECT sheet,version FROM quote ORDER BY id").fetchall() == before
    desk.visit("estimates/1")
    expect(desk).to_have_url(desk.url.split("#")[0] + f"#quote/{other}")
    type_cell(desk, "새로 확인한 보드")
    with desk.expect_response("**/estimate-sheet") as saved:
        desk.locator("#sheetForm [type=submit]").click()
    assert saved.value.status == 200 and saved.value.json()["rows"][0]["quote_item"]
    assert saved.value.request.headers["x-quote-identity"] == "unified-v1"
