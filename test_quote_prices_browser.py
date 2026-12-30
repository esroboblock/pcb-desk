"""견적 편집에서 품목 사양과 수량별 가격을 구분한다."""
import pytest
from psycopg.types.json import Jsonb

import app

from test_estimates_browser import both, desk, expect, page, said  # noqa: F401
from test_estimate import sheet_of
from test_late_reply import grid_cell, type_cell

pytestmark = pytest.mark.browser


@both
def test_add_price_and_change_shared_spec(desk, db):
    desk.visit("quote/1")
    grid_cell(desk).click()
    add = desk.locator(".gridTools [data-act=addPrice]")
    add.click()
    add.click()
    type_cell(desk, "2.0", "thickness")
    for i in range(3):
        expect(desk.locator(f'.grid [data-r="{i}"][data-key=thickness]')).to_have_text("2.0")
    for i, count in enumerate((100, 500, 1000)):
        desk.locator(f'.grid [data-r="{i}"][data-key=pcs]').click()
        desk.keyboard.type(str(count))
        desk.keyboard.press("Enter")
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_contain_text("저장했습니다")
    rows = sheet_of(db)["rows"][:3]
    assert len({r["quote_item"] for r in rows}) == 1
    assert len({r["price_id"] for r in rows}) == 3
    assert [r["cells"]["pcs"] for r in rows] == ["100", "500", "1000"]
    desk.locator('.grid [data-r="1"][data-key=price]').click()
    desk.keyboard.type("90")
    desk.keyboard.press("Enter")
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_contain_text("저장했습니다")
    assert [r["price_id"] for r in sheet_of(db)["rows"][:3]] == [r["price_id"] for r in rows]


@both
def test_unrelated_items_cannot_merge_unit_price(desk):
    desk.visit("quote/1")
    grid_cell(desk, "price").click()
    desk.keyboard.press("Shift+ArrowDown")
    desk.locator(".gridTools [data-act=merge]").click()
    expect(desk.locator(".gridStatus")).to_contain_text("조합")
    expect(grid_cell(desk, "price")).not_to_have_attribute("rowspan", "2")
    desk.locator(".gridArea textarea").evaluate("""input=>{
        const data=new DataTransfer()
        data.setData('text/html','<table><tr><td rowspan="2">900</td></tr><tr></tr></table>')
        data.setData('text/plain','900')
        input.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,cancelable:true,bubbles:true}))
    }""")
    expect(desk.locator(".gridStatus")).to_contain_text("조합")
    expect(grid_cell(desk, "price")).not_to_have_attribute("rowspan", "2")
    expect(grid_cell(desk, "price")).to_be_empty()


@both
def test_same_combo_has_separate_kit_prices(desk, db):
    desk.visit("quote/1")
    grid_cell(desk).click()
    desk.keyboard.press("Shift+ArrowDown")
    desk.locator(".gridTools [data-act=combine]").click()
    grid_cell(desk, "price").click()
    desk.keyboard.press("Shift+ArrowDown")
    desk.locator(".gridTools [data-act=merge]").click()
    expect(grid_cell(desk, "price")).to_have_attribute("rowspan", "2")
    type_cell(desk, "100", "kit")
    type_cell(desk, "5000", "price")
    expect(grid_cell(desk, "amount")).to_have_text("500,000")
    grid_cell(desk, "price").click()
    desk.locator(".gridTools [data-act=addPrice]").click()
    for key, value in (("kit", "200"), ("price", "4000"), ("kit_size", "180*140")):
        desk.locator(f'.grid [data-r="2"][data-key={key}]').click()
        desk.keyboard.type(value)
        desk.keyboard.press("Enter")
    expect(grid_cell(desk, "kit_size")).to_have_text("180*140")
    expect(desk.locator('.grid [data-r="2"][data-key=amount]')).to_have_text("800,000")
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_contain_text("저장했습니다")
    rows = sheet_of(db)["rows"]
    assert len({r["combo_id"] for r in rows}) == 1
    assert rows[0]["combo"] != rows[2]["combo"]
    assert [r["quote_item"] for r in rows[:2]] == [r["quote_item"] for r in rows[2:]]
    assert rows[0]["price_id"] != rows[2]["price_id"]
    # 구성품 두 개를 판단하되 공통 KIT 가격은 수량별로 한 번만 확인한다.
    panel = desk.locator("#reanalysis")
    expect(panel.locator("[data-decision]")).to_have_count(2)
    expect(panel.locator(".specPrices li")).to_have_count(2)
    expect(panel.locator(".specPrices li").first).to_contain_text("100 KIT")
    expect(panel.locator(".specPrices li").first).to_contain_text("500,000")
    expect(panel.locator(".specPrices li").last).to_contain_text("800,000")
    for item in panel.locator("[data-decision]").all():
        expect(item.locator("..")).to_contain_text("조합 KIT 180*140")
    hand_price_back(desk)
    expect(panel.locator(".specPrices li")).to_have_count(2)
    expect(panel.locator(".specPrices li").first).to_contain_text("500,000")
    expect(panel.locator(".specPrices li").last).to_contain_text("800,000")
    desk.locator("[data-act=start]").click()
    grid_cell(desk, "price").click()
    desk.locator(".gridTools [data-act=unmerge]").click()
    type_cell(desk, "300", "price")
    desk.locator('.grid [data-r="1"][data-key=price]').click()
    desk.keyboard.type("200")
    desk.keyboard.press("Enter")
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_contain_text("저장했습니다")
    separate = sheet_of(db)["rows"]
    assert separate[0]["price_id"] != separate[1]["price_id"]
    assert separate[2]["price_id"] == rows[2]["price_id"]


@both
def test_legacy_non_combo_prices_remain_visible_and_locked(desk, db):
    document = sheet_of(db)
    first, second = document["rows"]
    first["cells"].update(price="500", amount="50000")
    second["merged"] = ["price", "amount"]
    for line in (first, second):
        line["legacy_price"] = True
        line["cells"]["kit"] = "100"
        line["manual"] = ["kit"]
    db.execute("UPDATE quote SET sheet=%s WHERE id=1", (Jsonb(document),))
    db.execute("INSERT INTO quote_price_review VALUES(1,1,'비조합 단가 병합 확인 필요',%s)", (Jsonb(first),))
    desk.visit("quote/1")
    expect(desk.locator("#sheetNotes")).to_contain_text("1번 줄 가격 확인 필요")
    expect(grid_cell(desk, "amount")).to_have_text("50,000")
    type_cell(desk, "99", "price")
    expect(grid_cell(desk, "price")).to_have_text("500")
    expect(grid_cell(desk, "amount")).to_have_text("50,000")
    expect(grid_cell(desk, "price")).to_have_attribute("rowspan", "2")


def hand_price_back(desk):
    """변경한 두 품목을 함께 의뢰한 뒤 가격을 바꾸지 않고 다시 인계한다."""
    panel = desk.locator("#reanalysis")
    for choice in panel.locator("[data-decision]:enabled").all():
        choice.select_option("required")
    panel.locator("[data-decide]").click()
    panel.locator('a[href$="/analysis"]').click()
    expect(desk.locator("#products [data-review]")).to_have_count(2)
    for i in range(2):
        review = desk.locator("#products [data-review]").nth(i)
        review.select_option("완료")
        desk.locator("#products [data-save-review]").nth(i).click()
        expect(review).to_have_value("완료")
        expect(desk.locator("#products [data-save-review]").nth(i)).to_be_disabled()
        expect(desk.locator("#products [role=status]")).to_contain_text("저장")
    desk.locator("#issue:enabled").click()
    expect(panel.locator("[data-confirm-price]")).to_have_count(2)


@both
def test_each_component_uses_own_price_when_amount_is_merged(desk):
    desk.visit("quote/1")
    type_cell(desk, "1.4", "thickness")
    type_cell(desk, "100", "pcs")
    type_cell(desk, "10", "price")
    for key, value in (("thickness", "1.8"), ("kit", "20"), ("price", "50")):
        desk.locator(f'.grid [data-r="1"][data-key={key}]').click()
        desk.keyboard.type(value)
        desk.keyboard.press("Enter")
    for key in ("pcs", "amount"):
        grid_cell(desk, key).click()
        desk.keyboard.press("Shift+ArrowDown")
        desk.locator(".gridTools [data-act=merge]").click()
    expect(grid_cell(desk, "amount")).to_have_text("2,000")
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_contain_text("저장했습니다")
    prices = desk.locator("#reanalysis .specPrices li")

    def check():
        expect(prices).to_have_count(2)
        expect(prices.first).to_contain_text("100 PCS")
        expect(prices.last).to_contain_text("20 KIT")
        for entry in prices.all():
            expect(entry).to_contain_text("공급가액 1,000원")
            expect(entry).not_to_contain_text("2,000원")

    check()
    hand_price_back(desk)
    check()


@both
def test_sales_cannot_resume_quote_canceled_during_analysis(desk, db):
    desk.visit("quote/1")
    type_cell(desk, "1.9", "thickness")
    desk.locator("#sheetForm [type=submit]").click()
    panel = desk.locator("#reanalysis")
    panel.locator("[data-decision]").select_option("required")
    panel.locator("[data-decide]").click()
    expect(desk.locator("#estimateState")).to_contain_text("분석 중")
    app.set_canceled(db, {"quote": 1, "canceled": True, "reason": "중복"})
    desk.visit("quote/1")
    expect(desk.locator("#estimateState")).to_contain_text("취소")
    expect(desk.locator("#estimateState [data-estimate]")).to_have_count(0)
    desk.visit("estimates")
    expect(desk.locator('#list a[href="#quote/1"]').first).to_be_visible()
    expect(desk.locator('#list [data-estimate="1"]')).to_have_count(0)
    desk.visit("quote/1/analysis")
    expect(desk.locator("[data-state='1']")).to_be_visible()


@both
def test_review_preserves_large_supply_amount_after_save_and_reload(desk, db):
    """JS 안전 정수 범위를 넘는 가격도 저장 직후와 재조회에서 일원까지 일치한다."""
    desk.visit("quote/1")
    type_cell(desk, "1.8", "thickness")
    type_cell(desk, "100000001", "pcs")
    type_cell(desk, "100000001", "price")
    desk.locator("#sheetForm [type=submit]").click()
    expect(said(desk)).to_contain_text("저장했습니다")
    assert sheet_of(db)["prices"][0]["amount"] == 10_000_000_200_000_001
    price = desk.locator("#reanalysis .specPrices li").first
    expect(price).to_contain_text("100,000,001 PCS × 100,000,001원")
    expect(price).to_contain_text("공급가액 10,000,000,200,000,001원")
    desk.reload()
    expect(price).to_contain_text("공급가액 10,000,000,200,000,001원")
