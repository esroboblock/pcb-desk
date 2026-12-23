"""브라우저 회귀 검사. pip install playwright && playwright install chromium"""

import os
import shutil

import pytest

import app
from test_transactions import approve

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect


@pytest.fixture
def page(web, quote, db):
    db.execute("UPDATE quote_item SET quantity=100, array_cols=2, array_rows=1, kit_width=80, kit_height=40 WHERE id=1")
    db.execute("UPDATE product SET material='FR-4', via='HP' WHERE id=1")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv("CHROMIUM") or shutil.which("chromium"))
        try:
            tab = browser.new_page()
            tab.goto(f"{web}/#quotes/{quote}")
            yield tab
        finally:
            browser.close()


def test_edit_quantity(page, db, quote):
    app.update_item(db, dict(action="create", quote=quote, name="센서", quantity=5))
    app.save_combo(db, dict(action="create", quote=quote, items=[1, 2]))
    approve(db)
    page.reload()
    row = page.locator('[data-item="1"] input')
    other = page.locator('[data-item="2"] input')
    width = page.locator('[data-combo] [name=kit_width]')
    pick = page.locator('[data-pick]')
    edit = page.locator('[data-open="1"]')
    dialog = page.locator("#productDialog")
    quantity = dialog.locator("[name=quantity]")
    save = dialog.locator("[type=submit]")
    cancel = dialog.get_by_text("취소", exact=True)

    row.fill("200")
    edit.click()
    expect(quantity).to_have_value("200")
    quantity.fill("250")
    cancel.click()
    expect(row).to_have_value("200")
    alerts = []

    def accept_alert(alert):
        alerts.append(alert.message)
        alert.accept()

    page.once("dialog", accept_alert)
    page.locator("#issue").click()
    assert "먼저 저장" in alerts[0]

    other.fill("77")
    width.fill("190")
    pick.check()
    edit.click()
    dialog.locator("[name=thickness]").fill("2")
    save.click()
    expect(dialog).to_be_hidden()
    expect(row).to_have_value("200")
    edit.click()
    expect(dialog.locator("[name=thickness]")).to_have_value("2")
    quantity.fill("300")
    page.route("**/quote-items", lambda route: route.fulfill(status=500), times=1)
    save.click()
    expect(dialog.locator("[role=status]")).to_be_visible()
    expect(quantity).to_have_value("300")
    expect(row).to_have_value("200")
    save.click()
    expect(dialog).to_be_hidden()
    expect(row).to_have_value("300")
    expect(other).to_have_value("77")
    expect(width).to_have_value("190")
    expect(pick).to_be_checked()

    for value in ("", "0", "1.5"):
        row.fill(value)
        edit.click()
        expect(quantity).to_have_value(value)
        save.click()
        expect(quantity).to_be_focused()
        cancel.click()
        expect(row).to_have_value(value)


def test_copy_combo(page):
    dialog = page.locator("#productDialog")
    width = dialog.locator("[name=kit_width]")
    height = dialog.locator("[name=kit_height]")
    copy = page.locator('[data-copy="1"]')
    cancel = dialog.get_by_text("취소", exact=True)
    copy.click()
    expect(width).to_have_value("80")
    expect(height).to_have_value("40")
    cancel.click()
    page.locator('[data-pick][value="1"]').check()
    page.locator('[data-pick][value="2"]').check()
    page.locator(".combine").click()
    combo = page.locator("[data-combo]")
    expect(combo).to_be_visible()
    copy.click()
    expect(width).to_have_value("")
    expect(height).to_have_value("")
    cancel.click()
    combo.locator("[name=kit_width]").fill("180")
    combo.locator("[name=kit_height]").fill("40")
    combo.locator("button").click()
    expect(page.locator("#products [role=status]")).to_contain_text("사이즈를 저장")
    copy.click()
    expected = {
        "name": "제어", "material": "FR-4", "via": "HP", "quantity": "100",
        "array_cols": "2", "array_rows": "1", "kit_width": "180", "kit_height": "40",
    }
    for name, value in expected.items():
        expect(dialog.locator(f"[name={name}]")).to_have_value(value)
    width.fill("210")
    height.fill("60")
    dialog.locator("[name=name]").fill("복사본")
    dialog.locator("[type=submit]").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("tr").filter(has_text="복사본").locator("[data-pick]")).to_be_enabled()
    page.locator('[data-open="1"]').click()
    expect(width).to_be_disabled()
    expect(width).to_have_value("180")
    expect(height).to_have_value("40")
    cancel.click()
    page.locator("[data-release]").click()
    expect(combo).to_have_count(0)
    page.locator('[data-open="1"]').click()
    expect(width).to_have_value("80")
    expect(height).to_have_value("40")
    cancel.click()
    expect(page.locator("#issue")).to_be_disabled()
    page.get_by_text("모두 생산 가능").click()
    page.locator("#issue").click()
    copy_row = page.locator(".sheetItems tr").filter(has_text="복사본")
    expect(copy_row.locator("[data-key=kit_size]")).to_have_text("210*60")


def test_repeat_turns_into_change(page, db, quote):
    """반복 제품에 적혀 있던 값을 고치면 구분이 수정으로 바뀌고, 보인 구분이 그대로 저장된다."""
    dialog = page.locator("#productDialog")
    kind = dialog.locator("[name=type]")

    def field(name):
        return dialog.locator(f"[name={name}]")

    def saved():
        return db.execute("SELECT type FROM quote_item WHERE id=1").fetchone()[0]

    def edit(expected, *values, array=(2, 1), kit=(80, 40), pick=None):
        db.execute("UPDATE product SET name='제어', note=NULL, thickness=1.6, layers=NULL, finish='HASL', width=50, height=40 WHERE id=1")
        db.execute("UPDATE quote_item SET type='반복',array_none=false,array_cols=%s,array_rows=%s,kit_width=%s,kit_height=%s WHERE id=1",
                   (*array, *kit))
        page.reload()
        page.locator('[data-open="1"]').click()
        if pick:
            kind.select_option(pick)
        for name, value in values:
            if value is True:
                dialog.locator(name).check()
            else:
                field(name).fill(value)
        expect(kind).to_have_value(expected)
        dialog.locator("[type=submit]").click()
        expect(dialog).to_be_hidden()
        assert saved() == expected, values

    for change in (("thickness", "2"), ("thickness", ""), ("finish", "OSP"), ("[data-plating]", True), ("width", "51"),
                   ("array_cols", "3"), ("[name=array_none]", True), ("kit_width", "90")):
        edit("수정", change)
    edit("수정", ("kit_width", ""), ("kit_height", ""))
    edit("반복", ("name", "새 이름"), ("quantity", "7"), ("note", "주의"))
    # 되돌리거나 모양만 다르게 적은 값, 빈칸을 채운 값은 고친 것이 아니다.
    edit("반복", ("thickness", "2"), ("thickness", "1.60"))
    edit("반복", ("layers", "4"), ("cu_inner", "1"), ("kit_width", "90"), ("kit_height", "50"), kit=(None, None))
    edit("반복", ("thickness", "2"), pick="반복")
    edit("신규", ("thickness", "2"), pick="신규")
    # 지난 요청이 없는 제품의 1×1은 처음 값이다. 지난 요청이 있으면 그때 정한 값이다.
    edit("반복", ("array_cols", "3"), array=(1, 1))
    db.execute("INSERT INTO mail(sender) VALUES ('지난 담당')")
    db.execute("INSERT INTO quote(mid,customer_id,number) VALUES (2,1,'지난 요청')")
    db.execute("""INSERT INTO quote_item(id,quote_id,product_id,quantity) OVERRIDING SYSTEM VALUE
                  SELECT -1,id,1,1 FROM quote WHERE number='지난 요청'""")
    edit("수정", ("array_cols", "3"), array=(1, 1))
    db.execute("UPDATE quote SET canceled=true WHERE number='지난 요청'")
    edit("반복", ("array_cols", "3"), array=(1, 1))


def test_repeat_in_sheet(page, db, quote):
    """견적서 표에서 반복 줄에 적혀 있던 사양을 고치면 구분도 수정으로 바뀌고 함께 되돌아온다."""
    db.execute("UPDATE quote_item SET type='반복', quantity=100, array_cols=2, array_rows=1")
    db.execute("UPDATE product SET thickness=1.6 WHERE customer_id=1")
    eid = app.create_estimate(db, {"quote": quote})
    page.goto(f"{page.url.split('#')[0]}#estimates/{eid}")
    page.reload()
    notes = page.locator("#sheetNotes")

    def cell(row, key):
        return page.locator(f'.grid [data-r="{row}"][data-key="{key}"]')

    def write(row, key, text):
        cell(row, key).click()
        page.keyboard.type(text)
        page.keyboard.press("Enter")

    def types(*expected):
        for row, value in enumerate(expected):
            expect(cell(row, "type")).to_have_text(value)

    for key, text in (("price", "500"), ("pcs", "70"), ("note", "주의"), ("finish", "HASL"), ("thickness", "1.60")):
        write(0, key, text)
    types("반복", "반복")
    write(0, "thickness", "2.0")
    types("수정", "반복")
    expect(notes).to_contain_text("구분을 반복에서 수정으로 바꿨습니다.　1번 줄")
    page.keyboard.press("Control+z")
    types("반복", "반복")
    expect(cell(0, "thickness")).to_have_text("1.60")
    expect(notes).not_to_contain_text("바꿨습니다")
    # 구분 칸을 병합한 줄은 함께 쓰는 다른 제품이 있으므로 그대로 둔다.
    cell(0, "type").click()
    cell(1, "type").click(modifiers=["Shift"])
    page.get_by_role("button", name="셀 병합").click()
    write(1, "thickness", "2.0")
    types("반복")
