"""브라우저 회귀 검사. pip install playwright && playwright install chromium"""

import os
import shutil

import pytest
from psycopg.types.json import Jsonb

import app
from conftest import desk_value, finish_analysis, handoff_data
from test_estimate import change, finish_reanalysis, row, save as save_rows

pytestmark = pytest.mark.browser


playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect


def set_item_specs(db, item=1, **values):
    db.execute("UPDATE quote_item SET spec=spec || %s WHERE id=COALESCE(%s,id)",
               (Jsonb(values), item))


@pytest.fixture
def page(web, quote, db):
    db.execute("UPDATE quote_item SET array_cols=2, array_rows=1, kit_width=80, kit_height=40 WHERE id=1")
    db.execute("UPDATE product SET material='FR-4', via='HP' WHERE id=1")
    set_item_specs(db, material='FR-4', via='HP')
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv("CHROMIUM") or shutil.which("chromium"))
        try:
            tab = browser.new_page()
            tab.goto(f"{web}/#quote/{quote}")
            yield tab
        finally:
            browser.close()


def give_reason(page, why="중복"):
    """[취소]를 골라 열린 창에 사유를 적고 보낸다."""
    dialog = page.locator("#cancelDialog")
    dialog.locator("[name=reason]").fill(why)
    dialog.locator("button").last.click()


def review_items(page, decision="완료"):
    """화면에서 검토를 한 줄씩 저장하고, 새로 읽은 자료로 표를 다시 그릴 때까지 기다린다. 먼저 돌아오면 이어서 적는 값이 옛 표에 들어간다."""
    for item in page.locator("[data-review]").evaluate_all("els=>els.map(el=>el.dataset.review)"):
        select = page.locator(f'[data-review="{item}"]')
        if select.input_value() == decision:
            continue
        select.select_option(decision)
        button, table = page.locator(f'[data-save-review="{item}"]'), page.locator("#products").element_handle()
        with page.expect_response("**/quote-review") as response:
            button.click()
        assert response.value.ok
        # option[selected]는 자료를 읽기 전에 옛 표에서 먼저 바뀐다. 옛 표가 빠지고 새 표에 글이 나와야 다 그린 것이다.
        table.wait_for_element_state("hidden")
        expect(page.locator("#products [role=status]")).to_have_text("검토 결과를 저장했습니다.")
        expect(page.locator(f'[data-review="{item}"] option[selected]')).to_have_attribute("value", decision)


def test_edit_item(page, db, quote):
    """제품 창에서 저장해도 표에서 적던 조합 크기와 고른 제품은 남고, 저장에 실패하면 창의 값도 남는다."""
    app.update_item(db, dict(action="create", quote=quote, name="센서"))
    app.save_combo(db, dict(action="create", quote=quote, items=[1, 2]))
    page.reload()
    width = page.locator('[data-combo] [name=kit_width]')
    pick = page.locator('[data-pick]')
    edit = page.locator('[data-open="1"]')
    dialog = page.locator("#productDialog")
    thickness = dialog.locator("[name=thickness]")
    save = dialog.locator("[type=submit]")

    expect(page.locator("#products th")).to_have_text(["선택", "제품명", "구분", "제품 크기", "ARRAY", "KIT 사이즈 (mm)", "분석 검토", "관리"])
    width.fill("190")
    pick.check()
    alerts = []

    def accept_alert(alert):
        alerts.append(alert.message)
        alert.accept()

    page.once("dialog", accept_alert)
    review_items(page)
    page.locator("#issue").click()
    assert "먼저 저장" in alerts[0]

    edit.click()
    expect(dialog.locator("[name=quantity]")).to_have_count(0)
    thickness.fill("2")
    page.route("**/quote-items", lambda route: route.fulfill(status=500), times=1)
    save.click()
    expect(dialog.locator("[role=status]")).to_be_visible()
    expect(thickness).to_have_value("2")
    save.click()
    expect(dialog).to_be_hidden()
    expect(width).to_have_value("190")
    expect(pick).to_be_checked()
    edit.click()
    expect(thickness).to_have_value("2")
    dialog.get_by_text("취소", exact=True).click()


def test_quote_single_kit_requires_pcs_in_dialog(page, db):
    sent = []
    page.on("request", lambda request: sent.append(request) if request.url.endswith("/quote-items") else None)
    page.locator("#products .newProduct").click()
    dialog = page.locator("#productDialog")
    dialog.locator("[name=name]").fill("단품")
    dialog.locator("[name=array_none]").check()
    dialog.locator("[name=kit_width]").fill("60")
    dialog.locator("[name=kit_height]").fill("45")
    submit = dialog.locator("[type=submit]")
    submit.click()
    expect(dialog.locator("[role=status]")).to_contain_text("PCS 크기")
    expect(dialog.locator("[name=kit_width]")).to_have_value("60")
    expect(dialog.locator("[name=kit_height]")).to_have_value("45")
    assert not sent
    dialog.locator("[name=width]").fill("50")
    dialog.locator("[name=height]").fill("40")
    submit.click()
    expect(dialog.locator("form [role=status]")).to_have_text("등록되었습니다.")
    assert len(sent) == 1
    assert db.execute("""SELECT p.width,p.height,i.kit_width,i.kit_height FROM quote_item i JOIN product p ON p.id=i.product_id
                         WHERE p.name='단품'""").fetchone() == (50, 40, 60, 45)


def test_copy_combo(page, db):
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
        "name": "제어", "material": "FR-4", "via": "HP",
        "array_cols": "2", "array_rows": "1", "kit_width": "180", "kit_height": "40",
    }
    for name, value in expected.items():
        expect(dialog.locator(f"[name={name}]")).to_have_value(value)
    width.fill("210")
    height.fill("60")
    dialog.locator("[name=name]").fill("복사본")
    dialog.locator("[type=submit]").click()
    expect(dialog.locator("form [role=status]")).to_have_text("등록되었습니다.")
    cancel.click()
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
    review_items(page)
    page.locator("#issue").click()
    page.locator("[data-act=start]").click()
    assert db.execute("SELECT target_kind FROM business_history WHERE action='copy'").fetchall() == [("product",)]
    copy_row = page.locator(".sheetItems tr").filter(has_text="복사본")
    expect(copy_row.locator("[data-key=kit_size]")).to_have_text("210*60")


def test_repeat_turns_into_change(page, db, quote):
    """반복 제품의 값을 하나라도 바꾸면 구분이 수정으로 바뀌고, 보인 구분이 그대로 저장된다."""
    dialog = page.locator("#productDialog")
    kind = dialog.locator("[name=type]")

    def field(name):
        return dialog.locator(f"[name={name}]")

    def saved():
        return db.execute("SELECT type FROM quote_item WHERE id=1").fetchone()[0]

    def edit(expected, *values, array=(2, 1), kit=(80, 40), pick=None):
        set_item_specs(db, name='제어', note=None, thickness=1.6, layers=None, finish='HASL', width=50, height=40)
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
                   ("array_cols", "3"), ("[name=array_none]", True), ("kit_width", "90"), ("name", "제어2"), ("note", "주")):
        edit("수정", change)
    edit("수정", ("kit_width", ""), ("kit_height", ""))
    # 빈칸을 채우거나 처음 값인 1×1을 바꿔도 고친 것이다.
    edit("수정", ("kit_width", "90"), ("kit_height", "50"), kit=(None, None))
    edit("수정", ("layers", "4"))
    edit("수정", ("array_cols", "3"), array=(1, 1))
    # 아무것도 바꾸지 않았거나 되돌렸거나 모양만 다르게 적었으면 그대로다.
    edit("반복")
    edit("반복", ("thickness", "2"), ("name", "새 이름"), ("note", "주의"), ("thickness", "1.60"), ("name", "제어 "), ("note", ""))
    # 직접 고른 구분은 바꾸지 않는다.
    edit("반복", ("thickness", "2"), pick="반복")
    edit("신규", ("thickness", "2"), pick="신규")


def returned_rows(response, db, eid):
    """화면이 저장 직후 사용하는 품목·가격 번호가 실제로 저장한 양식과 같아야 한다."""
    assert response.request.post_data_json["return_rows"] is True
    assert response.status == 200
    rows = response.json()["rows"]
    assert rows == db.execute("SELECT sheet->'rows' FROM quote WHERE id=%s", (eid,)).fetchone()[0]
    return rows


def open_sheet(page, db, quote):
    eid = app.create_estimate(db, handoff_data(db, quote))
    change(db, "start", eid)
    # 생성 전 자료로 해시 이동을 처리하지 않도록 새 문서에서 연다.
    base = page.url.split("#")[0]
    page.goto("about:blank")
    page.goto(f"{base}#quote/{eid}")
    expect(page.locator("#linkedMails")).to_be_visible()


def test_repeat_in_sheet(page, db, quote):
    """견적서 표에서 반복 줄의 모델명이나 사양을 바꾸면 구분도 수정으로 바뀌고 함께 되돌아온다."""
    db.execute("UPDATE quote_item SET type='반복', array_cols=2, array_rows=1")
    set_item_specs(db, item=None, thickness=1.6)
    open_sheet(page, db, quote)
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

    for key, text in (("price", "500"), ("pcs", "70"), ("note", "주의"), ("thickness", "1.60")):
        write(0, key, text)
    types("반복", "반복")
    # 비어 있던 칸을 채우거나 모델명을 바꿔도 고친 것이다. 모델명을 바꾸면 제품과의 연결도 끊긴다.
    for key, text in (("thickness", "2.0"), ("finish", "HASL"), ("model", "제어 개정")):
        before = cell(0, key).inner_text()
        write(0, key, text)
        types("수정", "반복")
        expect(notes).to_contain_text("구분을 반복에서 수정으로 바꿨습니다.　1번 줄")
        page.keyboard.press("Control+z")
        types("반복", "반복")
        expect(cell(0, key)).to_have_text(before)
        expect(notes).not_to_contain_text("바꿨습니다")
    # 구분 칸을 병합한 줄은 함께 쓰는 다른 제품이 있으므로 그대로 둔다.
    cell(0, "type").click()
    cell(1, "type").click(modifiers=["Shift"])
    page.get_by_role("button", name="셀 병합").click()
    write(1, "thickness", "2.0")
    types("반복")


def test_memo_after_product_refresh(page, db):
    db.execute("UPDATE quote SET memo='원본'")
    page.reload()
    other = page.context.browser.new_page()
    other.goto(page.url)
    memo = page.locator("#memoText")
    expect(memo).to_have_value("원본")
    memo.fill("A 작성 중")
    other.locator("#memoText").fill("B 저장 완료")
    other.locator("#memo button").click()
    expect(other.locator("#memo small")).to_contain_text("저장했습니다")
    for thickness in ("2", "3"):
        page.locator('[data-open="1"]').click()
        page.locator("#productDialog [name=thickness]").fill(thickness)
        page.locator("#productDialog [type=submit]").click()
        expect(page.locator("#productDialog")).to_be_hidden()
        expect(memo).to_have_value("A 작성 중")
    alerts = []
    page.on("dialog", lambda dialog: (alerts.append(dialog.message), dialog.accept()))
    with page.expect_response("**/quote-memo") as response:
        page.locator("#memo button").click()
    assert response.value.status == 409
    expect(page.locator("#memo button")).to_be_enabled()
    assert "다른 화면" in alerts[0]
    assert db.execute("SELECT memo FROM quote").fetchone() == ("B 저장 완료",)
    expect(memo).to_have_value("A 작성 중")
    page.evaluate("location.hash='quotes'")
    expect(page.locator("#memoText")).to_have_count(0)
    assert "저장하지 않은" in alerts[-1]


def open_linked_sheet(page, db):
    """요청 원본은 뺄 수 없으므로 직접 작성 건에 관련 메일을 연결한다."""
    with db.transaction():
        eid = app.create_estimate(db, {"customer": 1})
        db.execute("INSERT INTO quote_mail(quote_id,mid) VALUES (%s,1)", (eid,))
    visit(page, f"quote/{eid}")


def test_mail_note_after_other_screen_removed(page, db):
    open_linked_sheet(page, db)
    other = page.context.browser.new_page()
    other.goto(page.url)
    page.on("dialog", lambda dialog: dialog.accept())
    note = other.locator(".mailNote input")
    note.fill("작성 중")
    page.locator(".mailNote .remove").click()
    expect(page.locator(".mailNote")).to_have_count(0)
    with other.expect_response("**/estimate-mails") as response:
        note.press("Tab")
    assert response.value.status == 409
    expect(other.locator("#linkedMails [data-mail]")).to_have_count(0)
    expect(other.locator(".mailNote")).to_contain_text("미저장")
    expect(note).to_have_value("작성 중")
    expect(note).not_to_be_editable()
    assert not db.execute("SELECT * FROM estimate_mail").fetchall()


def test_sheet_dimensions(page, db, quote):
    db.execute("UPDATE quote_item SET type='반복',array_cols=2,array_rows=3,kit_width=200,kit_height=150")
    set_item_specs(db, width=100, height=80, thickness=1.6)
    open_sheet(page, db, quote)

    def cell(key, row=0):
        return page.locator(f'.grid [data-r="{row}"][data-key="{key}"]')

    for key, value, expected, row in [
        ("pcs_size", "100.0 x 80", "반복", 0),
        ("pcs_size", "100.00×80.00", "반복", 0),
        ("kit_size", "200 X 150.0", "반복", 0),
        ("array", "2 × 3", "반복", 0),
        ("thickness", "1.60", "반복", 0),
        ("pcs_size", "100.1*80", "수정", 0),
        ("kit_size", "200*151", "수정", 0),
        ("array", "3*2", "수정", 0),
        ("pcs_size", "100*80", "수정", 1),
        ("kit_size", "", "수정", 0),
        ("pcs_size", "1 00*80", "수정", 0),
    ]:
        target = cell(key, row)
        before = target.inner_text()
        target.click()
        if value:
            page.keyboard.type(value)
            page.keyboard.press("Enter")
        else:
            page.keyboard.press("Delete")
        expect(target).to_have_text(value)
        assert cell("type", row).inner_text() == expected, (key, value)
        page.keyboard.press("Control+z")
        expect(target).to_have_text(before)
        expect(cell("type", row)).to_have_text("반복")


def test_remove_waits_for_mail_note(page, db):
    open_linked_sheet(page, db)
    page.on("dialog", lambda dialog: dialog.accept())
    calls = []

    def hold(route):
        calls.append(route)
        if len(calls) > 1:
            route.continue_()

    page.route("**/estimate-mails", hold)
    note = page.locator(".mailNote input")
    note.fill("바로 빼기")
    remove = page.locator(".mailNote .remove")
    remove.click()
    expect(remove).to_be_disabled(timeout=1000)
    assert len(calls) == 1
    calls[0].continue_()
    expect(note).to_have_count(0)
    assert [call.request.post_data_json["action"] for call in calls] == ["update", "remove"]
    assert not db.execute("SELECT * FROM estimate_mail").fetchall()
    page.locator("#linkedMails header button").click()
    page.locator("#finder [name=mail]").check()
    page.locator("#finder [name=note]").fill("다시 연결")
    page.locator("#finder").get_by_role("button", name="연결", exact=True).click()
    expect(note).to_have_value("다시 연결")
    assert db.execute("SELECT note FROM estimate_mail").fetchall() == [("다시 연결",)]


def test_mail_failures_preserve_note(page, db):
    open_linked_sheet(page, db)
    page.on("dialog", lambda dialog: dialog.accept())
    note = page.locator(".mailNote input")
    remove = page.locator(".mailNote .remove")
    page.route("**/estimate-mails", lambda route: route.fulfill(status=500), times=1)
    note.fill("남길 메모")
    remove.click()
    retry = page.get_by_role("button", name="다시 저장")
    expect(retry).to_be_visible(timeout=1500)
    expect(note).to_have_value("남길 메모")
    assert db.execute("SELECT note FROM estimate_mail").fetchall() == [("",)]
    messages = []
    page.on("dialog", lambda dialog: messages.append(dialog.message))
    remove.click()
    assert "다시 저장" in messages[-1]
    retry.click()
    expect(retry).to_be_hidden()
    page.route("**/estimate-mails", lambda route: route.fulfill(status=500), times=1)
    with page.expect_response("**/estimate-mails") as response:
        remove.click()
    assert response.value.status == 500
    expect(remove).to_be_enabled()
    expect(note).to_have_value("남길 메모")
    assert db.execute("SELECT note FROM estimate_mail").fetchall() == [("남길 메모",)]


def test_memo_save_refresh_and_cancel(page, db):
    memo = page.locator("#memoText")
    expect(memo).to_have_value("")
    db.execute("UPDATE quote SET memo='최신'")
    page.locator("[data-pick]").first.check()
    page.locator("[data-pick]").last.check()
    page.locator(".combine").click()
    expect(memo).to_have_value("최신")
    memo.fill("첫 저장")
    page.locator("[data-release]").click()
    expect(page.locator("[data-combo]")).to_have_count(0)
    for value in ("첫 저장", "다음 저장"):
        expect(memo).to_have_value(value)
        with page.expect_response("**/quote-memo") as response:
            page.locator("#memo button").click()
        assert response.value.status == 204
        expect(page.locator("#memo button")).to_be_enabled()
        assert db.execute("SELECT memo FROM quote").fetchone() == (value,)
        memo.fill("다음 저장")
    memo.fill("버릴 초안")
    page.on("dialog", lambda dialog: dialog.accept())
    # 스크롤로 메뉴가 닫히기 전에 취소를 선택한다.
    page.evaluate("""()=>{
        document.querySelector('[data-state]').click()
        document.querySelector('#stateMenu button').click()
    }""")
    expect(memo).to_have_value("버릴 초안")
    with page.expect_response("**/quote-status") as canceled:
        give_reason(page)
    assert canceled.value.ok
    expect(memo).not_to_be_editable()
    expect(memo).to_have_value("다음 저장", timeout=1000)
    expect(page.locator("#memo button")).to_have_count(0)


def test_sheet_dimension_actions(page, db, quote):
    db.execute("UPDATE quote_item SET type='반복',array_cols=2,array_rows=3,kit_width=200,kit_height=150")
    set_item_specs(db, item=None, width=100, height=80)
    open_sheet(page, db, quote)

    def cell(key, row=0):
        return page.locator(f'.grid [data-r="{row}"][data-key="{key}"]')

    def paste(key, text):
        cell(key).click()
        page.evaluate("""text=>{
            const clipboardData=new DataTransfer()
            clipboardData.setData('text/plain',text)
            document.activeElement.dispatchEvent(new ClipboardEvent('paste',{clipboardData,bubbles:true}))
        }""", text)

    for value, expected in [("100.00×80.00", "반복"), ("100.000000000000001*80", "수정")]:
        paste("pcs_size", value)
        expect(cell("pcs_size")).to_have_text(value)
        expect(cell("type")).to_have_text(expected)
        cell("pcs_size", 1).click()
        page.keyboard.press("Control+d")
        expect(cell("pcs_size", 1)).to_have_text(value)
        expect(cell("type", 1)).to_have_text(expected)
        page.keyboard.press("Control+z")
        expect(cell("type", 1)).to_have_text("반복")
        expect(cell("pcs_size", 1)).to_have_text("100*80")
    page.keyboard.press("Control+z")
    with page.expect_response("**/estimate-sheet") as saved:
        page.locator("#sheetForm [type=submit]").click()
    cells = returned_rows(saved.value, db, quote)[0]["cells"]
    assert (cells["type"], cells["pcs_size"]) == ("반복", "100.00×80.00")
    paste("type", "반복\t새 재질")
    expect(cell("material")).to_have_text("새 재질")
    expect(cell("type")).to_have_text("반복")
    for kind in ("신규", "수정"):
        paste("type", kind)
        paste("pcs_size", "101*80")
        expect(cell("type")).to_have_text(kind)
        page.keyboard.press("Control+z")
        page.keyboard.press("Control+z")
    cell("model").click()
    cell("model", 1).click(modifiers=["Shift"])
    page.locator('[data-act="combine"]').click()
    for key, value in [("array", "4*5"), ("kit_size", "300*400")]:
        paste(key, value)
        expect(cell(key)).to_have_text(value)
        for row in range(2):
            expect(cell("type", row)).to_have_text("반복")


def test_mail_note_after_other_screen_reconnected(page, db):
    open_linked_sheet(page, db)
    other = page.context.browser.new_page()
    other.goto(page.url)
    draft = page.locator(".mailNote input")
    draft.fill("A 작성 중")
    other.on("dialog", lambda dialog: dialog.accept())
    other.locator(".mailNote .remove").click()
    expect(other.locator(".mailNote")).to_have_count(0)
    other.locator("#linkedMails header button").click()
    other.locator("#finder [name=mail]").check()
    other.locator("#finder [name=note]").fill("B 재연결")
    other.locator("#finder").get_by_role("button", name="연결", exact=True).click()
    note = other.locator(".mailNote input")
    expect(note).to_have_value("B 재연결")
    for value in ("B 첫 저장", "B 새 메모"):
        note.fill(value)
        with other.expect_response("**/estimate-mails") as saved:
            note.press("Tab")
        assert saved.value.status == 204
        expect(note).to_be_editable()
    with page.expect_response("**/estimate-mails") as conflict:
        draft.press("Tab")
    assert conflict.value.status == 409
    expect(page.locator("[data-mail] .mailNote input")).to_have_value("B 새 메모")
    expect(page.locator(".mailNote").filter(has_text="미저장").locator("input")).to_have_value("A 작성 중")
    assert db.execute("SELECT note FROM estimate_mail").fetchall() == [("B 새 메모",)]


def open_order(page, db):
    """메일 1을 이은 고객사 1의 발주를 연다. 모델은 하나다."""
    with db.transaction():
        app.create_order(db, {"customer": 1, "memo": "원본", "mails": [{"mail": 1, "note": ""}], "models": [
            {"id": None, "product": 1, "type": "반복", "spec": {"name": "제어"}, "quantity": 10, "due_date": None, "changed": False}]})
    base = page.url.split("#")[0]
    page.goto("about:blank")
    page.goto(f"{base}#orders/1")
    expect(page.locator("#linkedMails")).to_be_visible()


def hold_first(page, url):
    """첫 요청만 붙잡아 두고 나머지는 그대로 보낸다."""
    held = []

    def handle(route):
        held.append(route)
        if len(held) > 1:
            route.continue_()

    page.route(url, handle)
    return held


def test_order_memo_keeps_its_base(page, db):
    """모델을 저장해 다시 그려도 적던 메모와 편집을 시작한 값이 남고, 메모를 저장해도 적던 모델 값이 남는다."""
    open_order(page, db)
    memo, quantity = page.locator("#memoText"), page.locator("#orderForm [name=quantity]")
    status = page.locator("#orderForm footer [role=status]")
    memo.fill("A 작성 중")
    db.execute("UPDATE sales_order SET memo='B 저장 완료'")
    for value in ("20", "30"):
        quantity.fill(value)
        page.locator("#orderForm footer button").click()
        expect(status).to_have_text("저장했습니다.")
        expect(memo).to_have_value("A 작성 중")
    alerts = []
    page.on("dialog", lambda dialog: (alerts.append(dialog.message), dialog.accept()))
    with page.expect_response("**/order-memo") as response:
        page.locator("#memo button").click()
    assert response.value.status == 409
    expect(page.locator("#memo button")).to_be_enabled()
    assert "다른 화면" in alerts[0]
    assert db.execute("SELECT memo FROM sales_order").fetchone() == ("B 저장 완료",)
    expect(memo).to_have_value("A 작성 중")
    page.reload()
    expect(memo).to_have_value("B 저장 완료")
    quantity.fill("45")
    for value in ("첫 저장", "다음 저장"):
        memo.fill(value + "  ")
        with page.expect_response("**/order-memo") as response:
            page.locator("#memo button").click()
        assert response.value.status == 204
        expect(page.locator("#memo small")).to_contain_text("저장했습니다")
        expect(page.locator("#memo button")).to_be_enabled()
        expect(memo).to_have_value(value)
        expect(quantity).to_have_value("45")
    assert db.execute("SELECT memo,(SELECT quantity FROM order_model) FROM sales_order").fetchone() == ("다음 저장", 30)


@pytest.mark.parametrize("kind", ["quote", "order"])
def test_memo_typed_while_saving(page, db, kind):
    """메모를 저장하는 동안 화면을 다시 그려도 그 사이 새로 적은 값이 남고 이어서 저장된다."""
    if kind == "order":
        open_order(page, db)
    memo = page.locator("#memoText")
    held = hold_first(page, f"**/{kind}-memo")
    memo.fill("먼저 저장")
    page.locator("#memo button").click()
    expect(memo).not_to_be_editable()
    desk_value(page, "desk=>desk.load()")
    expect(memo).to_be_editable()
    expect(memo).to_have_value("먼저 저장")
    memo.fill("이어서 적은 값")
    with page.expect_response(f"**/{kind}-memo") as response:
        held[0].continue_()
    assert response.value.status == 204
    expect(page.locator("#memo small")).to_contain_text("저장했습니다")
    expect(memo).to_have_value("이어서 적은 값")
    assert desk_value(page, "desk=>desk.unsaved()")
    with page.expect_response(f"**/{kind}-memo") as response:
        page.locator("#memo button").click()
    assert response.value.status == 204
    table = {"quote": "quote", "order": "sales_order"}[kind]
    assert db.execute(f"SELECT memo FROM {table}").fetchone() == ("이어서 적은 값",)


def test_order_mail_note_retry(page, db):
    """저장하지 못한 메일 메모는 모델을 저장해 화면을 다시 그려도 남고 [다시 저장]으로 저장한다."""
    open_order(page, db)
    messages = []
    page.on("dialog", lambda dialog: (messages.append(dialog.message), dialog.accept()))
    note, remove, retry = page.locator(".mailNote input"), page.locator(".mailNote .remove"), page.locator(".mailNote .retry")
    page.route("**/order-mails", lambda route: route.fulfill(status=500), times=1)
    note.fill("남길 메모")
    note.press("Tab")
    expect(retry).to_be_visible()
    page.locator("#orderForm [name=quantity]").fill("20")
    page.locator("#orderForm footer button").click()
    expect(page.locator("#orderForm footer [role=status]")).to_have_text("저장했습니다.")
    expect(note).to_have_value("남길 메모")
    remove.click()
    assert "다시 저장" in messages[-1]
    assert db.execute("SELECT note FROM order_mail").fetchall() == [("",)]
    retry.click()
    expect(retry).to_be_hidden()
    assert db.execute("SELECT note FROM order_mail").fetchall() == [("남길 메모",)]
    # 응답을 잃었어도 서버에서 뺐으면 화면에서도 뺀다.
    page.route("**/order-mails", lambda route: (route.fetch(), route.abort()), times=1)
    remove.click()
    assert "수주에서 메일을 뺄까요" in messages[-1]
    expect(note).to_have_count(0)
    assert db.execute("SELECT * FROM order_mail").fetchall() == []


def test_order_mail_on_two_screens(page, db):
    open_order(page, db)
    other = page.context.browser.new_page()
    other.goto(page.url)
    messages = []
    for tab in (page, other):
        tab.on("dialog", lambda dialog: (messages.append(dialog.message), dialog.accept()))
    note = other.locator(".mailNote input")
    note.fill("작성 중")
    page.locator(".mailNote .remove").click()
    expect(page.locator(".mailNote")).to_have_count(0)
    with other.expect_response("**/order-mails") as response:
        note.press("Tab")
    assert response.value.status == 409
    expect(other.locator("#linkedMails [data-mail]")).to_have_count(0)
    # 저장하지 못한 메모는 모델을 저장해 다시 그려도 남는다.
    other.locator("#orderForm [name=quantity]").fill("20")
    other.locator("#orderForm footer button").click()
    expect(other.locator("#orderForm footer [role=status]")).to_have_text("저장했습니다.")
    expect(other.locator(".mailNote")).to_contain_text("미저장")
    expect(note).to_have_value("작성 중")
    expect(note).not_to_be_editable()
    # 한 화면에서 다시 이은 뒤 다른 화면에서 또 이으면 먼저 적은 메모가 남는다.
    for tab, text in ((page, "먼저"), (other, "나중")):
        tab.locator("#linkedMails header button").click()
        tab.locator("#finder [name=mail][value='1']").check()
        tab.locator("#finder [name=note]").fill(text)
        with tab.expect_response("**/order-mails") as response:
            tab.locator("#finder").get_by_role("button", name="연결", exact=True).click()
        assert response.value.status == {"먼저": 204, "나중": 409}[text]
        expect(tab.locator("#linkedMails [data-mail] input")).to_have_value("먼저")
    assert "이미 연결한 메일" in messages[-1]
    # 이미 연결한 메일을 다시 이으려던 화면도 최신 버전을 받아 이어서 고칠 수 있고, 먼저 읽은 화면은 덮어쓰지 못한다.
    linked = "#linkedMails [data-mail] input"
    other.locator("#finder").get_by_role("button", name="닫기").click()
    for tab, text, status in ((other, "고친 메모", 204), (page, "예전 화면", 409)):
        tab.locator(linked).fill(text)
        with tab.expect_response("**/order-mails") as response:
            tab.locator(linked).press("Tab")
        assert response.value.status == status
    expect(page.locator(linked)).to_have_value("고친 메모")
    expect(page.locator(".mailNote").filter(has_text="메모 변경").locator("input")).to_have_value("예전 화면")
    assert db.execute("SELECT mid,note FROM order_mail").fetchall() == [(1, "고친 메모")]


def test_order_note_keeps_its_version(page, db):
    """저장하지 못한 메모를 둔 채 모델을 저장해 다시 그려도, 그 사이 다른 화면에서 고친 메모를 덮어쓰지 않는다."""
    open_order(page, db)
    page.on("dialog", lambda dialog: dialog.accept())
    note = page.locator("[data-mail] .mailNote input")
    page.route("**/order-mails", lambda route: route.fulfill(status=500), times=1)
    note.fill("적던 메모")
    note.press("Tab")
    expect(page.locator(".mailNote .retry")).to_be_visible()
    db.execute("UPDATE order_mail SET note='다른 화면'")
    page.locator("#orderForm [name=quantity]").fill("20")
    page.locator("#orderForm footer button").click()
    expect(page.locator("#orderForm footer [role=status]")).to_have_text("저장했습니다.")
    expect(note).to_have_value("다른 화면")
    expect(page.locator(".mailNote").filter(has_text="메모 변경").locator("input")).to_have_value("적던 메모")


def test_order_saved_right_after_mail_note(page, db):
    """메일 메모를 적고 바로 모델을 저장해도 화면이 저장한 내용으로 바뀌어 이어서 저장할 수 있다."""
    open_order(page, db)
    quantity, save = page.locator("#orderForm [name=quantity]"), page.locator("#orderForm footer button")
    notes, reads = hold_first(page, "**/order-mails"), hold_first(page, "**/products")
    quantity.fill("20")
    page.locator(".mailNote input").fill("발주서")
    # 모델을 저장한 뒤 화면을 새로 읽는 동안 메일 메모의 저장이 끝난다.
    with page.expect_request("**/products"):
        save.click()
    with page.expect_response("**/products"):
        notes[0].continue_()
    reads[0].continue_()
    expect(page.locator("#orderForm footer [role=status]")).to_have_text("저장했습니다.")
    expect(page.locator(".mailNote input")).to_have_value("발주서")
    assert db.execute("SELECT note FROM order_mail").fetchall() == [("발주서",)]
    quantity.fill("30")
    with page.expect_response("**/order-models") as response:
        save.click()
    assert response.value.status == 204
    expect(page.locator("#orderForm footer [role=status]")).to_have_text("저장했습니다.")
    assert db.execute("SELECT quantity FROM order_model").fetchone() == (30,)


def visit(page, route):
    base = page.url.split("#")[0]
    page.goto("about:blank")
    page.goto(f"{base}#{route}")


def test_repeat_after_editing_import(page, db, quote):
    set_item_specs(db, thickness=1.6, finish='HASL')
    eid = app.create_estimate(db, handoff_data(db, quote))
    change(db, "start", eid)
    rows, = db.execute("SELECT sheet->'rows' FROM quote WHERE id=%s", (eid,)).fetchone()
    for line in rows:
        line["cells"].update(pcs="10", price="100")
    save_rows(db, rows, eid)
    finish_reanalysis(db, eid)
    change(db, "complete", eid)
    db.execute("UPDATE product SET thickness=2 WHERE id=1")
    visit(page, f"orders/new?quote={eid}")
    first = page.locator('#orderForm [data-act=open]').first
    dialog = page.locator("#productDialog")
    for thickness, finish in [("3", "HASL"), ("1.6", "ENIG")]:
        first.click()
        dialog.locator("[name=thickness]").fill(thickness)
        dialog.locator("[name=finish]").fill(finish)
        dialog.locator("[type=submit]").click()
    for i in range(2):
        page.locator("#orderForm [name=quantity]").nth(i).fill("10")
    page.locator("#orderForm footer button").click()
    expect(page.locator("h1")).to_have_text("발주 상세")
    assert db.execute("SELECT spec->'thickness',spec->>'finish' FROM order_model WHERE product_id=1").fetchone() == (1.6, "ENIG")
    assert db.execute("SELECT thickness,finish FROM product WHERE id=1").fetchone() == (2, "HASL")
    visit(page, "orders/new?customer=1")
    page.locator(".findItem").click()
    page.locator('#finder [data-add="1"]').click()
    page.locator("#finder .productActions button").click()
    first.click()
    expect(dialog.locator("[name=thickness]")).to_have_value("2")
    expect(dialog.locator("[name=finish]")).to_have_value("HASL")


def test_quantity_format_in_grid(page, db, quote):
    open_sheet(page, db, quote)
    cell = page.locator('.grid [data-r="0"][data-key=pcs]')
    for raw, shown, kits in [("1,20", "1,20", ""), ("1,200 EA", "1,200", "600"), ("0", "0", ""),
                             ("9007199254740992", "9007199254740992", "")]:
        cell.click()
        page.keyboard.type(raw)
        page.keyboard.press("Enter")
        expect(cell).to_have_text(shown)
        expect(page.locator('.grid [data-r="0"][data-key=kit]')).to_have_text(kits)
        with page.expect_response("**/estimate-sheet") as saved:
            page.locator("#sheetForm [type=submit]").click()
        saved_row = returned_rows(saved.value, db, quote)[0]
        cells = saved_row["cells"]
        if kits:
            assert db.execute("""SELECT id,item_id,quantity FROM quote_price
                                 WHERE quote_id=%s AND position=1""", (quote,)).fetchone() == (
                saved_row["price_id"], saved_row["quote_item"], 1200)
        assert cells["pcs"] == ("1200" if kits else raw)
        assert cells.get("kit", "") == kits


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_confirm_order_model_once(page, db, web):
    from test_order import brought, model, new_order, quote_models, sheet_of

    with db.transaction():
        source = app.create_estimate(db, {"customer": 1})
        canceled = app.create_estimate(db, {"customer": 1})
        save_rows(db, [row(model="단품", array="무", pcs_size="50*40", kit_size="60*45", kit=10,
                           manual=["kit"], price=100)], eid=source)
        finish_reanalysis(db, source)
        change(db, "complete", source)
        save_rows(db, [row(model="취소만", pcs=10, price=100)], eid=canceled)
        finish_reanalysis(db, canceled)
        change(db, "complete", canceled)
        app.create_order(db, new_order(
            brought(app.estimate_models(db, source)["models"][0]),
            brought(app.estimate_models(db, canceled)["models"][0]), model("기존")))
        finish_analysis(db)
        made = quote_models(db, 1)
        discarded = quote_models(db, 1, 2)
        db.execute("UPDATE quote SET canceled=true WHERE id=ANY(%s)", ([canceled, discarded],))
        current = quote_models(db, 3)
    numbers = dict(db.execute("SELECT id,coalesce(number,'초안 #'||id) FROM estimate"))
    visit(page, f"quote/{current}")
    notice = page.locator("#sheetForm [name=notice]")
    notice.fill("저장 전 입력")
    page.locator(".findOrder").click()
    finder = page.locator("#finder")
    add = finder.locator('[data-order-model="1"]')
    expect(finder.locator('[data-order-model="3"]')).to_have_count(0)
    questions = []

    def answer(dialog):
        questions.append(dialog.message)
        if len(questions) == 1:
            dialog.dismiss()
        else:
            dialog.accept()

    page.on("dialog", answer)
    before = sheet_of(db, current)
    add.click()
    assert len(questions) == 1
    assert all(name in questions[0] for name in ("단품", numbers[source], numbers[made]))
    assert all(numbers[eid] not in questions[0] for eid in (canceled, discarded, current))
    expect(add).to_be_enabled()
    expect(notice).to_have_value("저장 전 입력")
    expect(page.locator('.grid [data-r="1"][data-key=model]')).to_be_empty()
    assert desk_value(page, "desk=>desk.unsaved()") and sheet_of(db, current) == before
    add.click()
    expect(add).to_have_count(0)
    assert questions == [questions[0]] * 2
    finder.locator('[data-order-model="2"]').click()
    expect(finder.locator('[data-order-model="2"]')).to_have_count(0)
    finder.locator(".productActions button").click()
    page.locator(".findRow").click()
    finder.locator('[data-product="1"]').click()
    expect(finder.locator("[role=status]")).to_contain_text("넣었습니다")
    finder.locator(".productActions button").click()
    assert len(questions) == 2
    for key, text in (("pcs_size", "50*40"), ("kit_size", "60*45"), ("kit", "10"), ("price", "")):
        expect(page.locator(f'.grid [data-r="1"][data-key={key}]')).to_have_text(text)
    with page.expect_response("**/estimate-sheet") as saved:
        page.locator("#sheetForm [type=submit]").click()
    saved_rows = returned_rows(saved.value, db, current)
    assert [(line["price_id"], line["quote_item"]) for line in saved_rows[:3]] == db.execute(
        "SELECT id,item_id FROM quote_price WHERE quote_id=%s ORDER BY position", (current,)).fetchall()
    document = sheet_of(db, current)
    assert document["head"]["notice"] == "저장 전 입력"
    assert [row.get("order_model") for row in document["rows"]] == [3, 1, 2, None]
    # 단가가 비어 있는 작성본은 출력할 수 없다. 입력 화면에서 검토한다.
    expect(page.locator("#openPrint")).to_have_count(0)
    visit(page, f"quote-print/{current}")
    expect(page.locator("#papers")).to_have_count(0)
    expect(page.locator("#app .empty")).to_be_visible()


def test_current_estimate_alone_needs_no_confirmation(page, db):
    from test_order import model, new_order, quote_models

    with db.transaction():
        app.create_order(db, new_order(model("제어", 1)))
    current = quote_models(db, 1)
    visit(page, f"quote/{current}")
    cell = page.locator('.grid [data-r="0"][data-key=model]')
    cell.click()
    page.keyboard.type("temp")
    page.keyboard.press("Enter")
    questions = []
    page.on("dialog", lambda dialog: (questions.append(dialog.message), dialog.accept()))
    page.locator(".findOrder").click()
    page.locator('#finder [data-order-model="1"]').click()
    expect(page.locator('#finder [data-order-model="1"]')).to_have_count(0)
    expect(page.locator('.grid [data-r="1"][data-key=model]')).to_have_text("제어")
    assert not questions


def test_quote_single_from_order_list(page, db, quote):
    visit(page, "orders/new?customer=1")
    page.locator("#orderForm .newProduct").click()
    dialog = page.locator("#productDialog")
    dialog.locator("[name=name]").fill("단품")
    dialog.locator("[name=array_none]").check()
    dialog.locator("[name=kit_width]").fill("60")
    dialog.locator("[name=kit_height]").fill("45")
    dialog.locator("[type=submit]").click()
    expect(dialog.locator("[role=status]")).to_contain_text("PCS")
    dialog.locator("[name=width]").fill("50")
    dialog.locator("[name=height]").fill("40")
    dialog.locator("[type=submit]").click()
    page.locator("#orderForm [name=quantity]").fill("10")
    page.locator("#orderForm footer button").click()
    expect(page.locator("h1")).to_have_text("발주 상세")
    finish_analysis(db)
    visit(page, "orders")
    page.get_by_label("단품 고르기").check()
    page.locator("#quoteModels").click()
    for key, text in (("pcs_size", "50*40"), ("kit_size", "60*45"), ("kit", "10"), ("price", "")):
        expect(page.locator(f'.grid [data-r="0"][data-key={key}]')).to_have_text(text)
