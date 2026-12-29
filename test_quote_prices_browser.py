"""견적 편집에서 품목 사양과 수량별 가격을 구분한다."""
import pytest
from psycopg.types.json import Jsonb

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
