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
