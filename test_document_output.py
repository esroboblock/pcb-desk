"""발행 화면에서 실제 인쇄 대상과 요청한 동작을 대조한다."""
import pytest

import app
import identity

pytest.importorskip("playwright.sync_api")
from backend.common.publication import Registry
from browser_permissions import serve
from test_estimate import row
from test_product_dialog import page  # noqa: F401
from test_estimate_print import published_example
from test_spec_page import sheet, pick, publish, expect, wait_for  # noqa: F401

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("kind", ["estimate", "spec"])
def test_pdf_and_print(sheet, db, monkeypatch, kind):
    def render(frozen, decoded, action):
        if action == "excel":
            return b"workbook"
        if action == "pdf" and config.default == "file":
            return b"%PDF-sample", 200, {"Content-Type": "application/pdf"}
        return f"<article>{action} {frozen['number']}</article>"

    config = Registry(forms={"sample": ((), render), "file": ((), render)}, default="sample")
    original = app.create_app
    monkeypatch.setattr(app, "create_app", lambda *args, **kw: original(*args, **kw, documents={kind: config}))
    with serve("/", "담당", identity.ALL_PERMISSIONS) as address:
        if kind == "spec":
            sheet.goto(address+"#specs/new")
            sheet.locator(".bring").click()
            pick(sheet, "제어 보드")
            sheet.locator(".save").click()
            expect(sheet.locator("h1")).to_contain_text("초안 #")
            publish(sheet)
            sheet.goto(address+"#specs/1/print")
        else:
            eid = app.create_estimate(db, {"customer": 1})
            published_example(db, [row(model="센서", pcs=5, price=7)], eid=eid)
            sheet.goto(address+f"#quote-print/{eid}/1")
        paper = sheet.locator("#papers")
        expect(paper).to_contain_text("preview")
        sheet.evaluate("()=>{window.prints=[]; window.print=()=>prints.push(document.querySelector('#papers').innerText)}")
        form = sheet.locator(".printBar select")
        pdf = sheet.get_by_role("button", name="PDF 저장", exact=True)
        expect(pdf).to_be_visible()
        for action, label in (("print", "인쇄"), ("pdf", "PDF 저장")):
            with sheet.expect_response(f"**/documents/{kind}/*/1/{action}?form=sample"):
                sheet.get_by_role("button", name=label, exact=True).click()
            sheet.wait_for_function("action=>prints.at(-1)?.startsWith(action)", arg=action)
        assert len(sheet.evaluate("prints")) == 2
        with sheet.expect_download() as book:
            sheet.get_by_text("엑셀 저장", exact=True).click()
        assert book.value.path().read_bytes() == b"workbook"
        config.required["pdf"] = ("missing",)
        pdf.click()
        expect(sheet.locator(".printBar")).to_contain_text("missing")
        assert len(sheet.evaluate("prints")) == 2
        config.required.clear()
        held = []
        sheet.route("**/pdf?form=sample", lambda route: held.append(route), times=1)
        pdf.click()
        wait_for(sheet, held)
        form.select_option("basic")
        expect(paper.locator("article")).to_have_count(0)
        with sheet.expect_response("**/pdf?form=sample"):
            held[0].continue_()
        sheet.wait_for_function("()=>!document.querySelector('.printBar button').disabled")
        assert len(sheet.evaluate("prints")) == 2
        with sheet.expect_response(f"**/documents/{kind}/*/1/pdf?form=basic"):
            pdf.click()
        sheet.wait_for_function("()=>prints.length===3")
        assert "preview" not in sheet.evaluate("prints.at(-1)")
        # 미리보기만 제한된 화면에서 같은 양식의 PDF 다운로드는 허용한다.
        config.required["preview"] = ("reviewer",)
        config.default = "file"
        form.select_option("file")
        expect(sheet.locator(".printBar")).to_contain_text("reviewer")
        expect(paper).to_be_hidden()
        with sheet.expect_download() as download:
            pdf.click()
        assert download.value.path().read_bytes() == b"%PDF-sample"
        assert len(sheet.evaluate("prints")) == 3

        # 기본 등록이 사라져도 사용자가 직접 선택한 양식만 요청한다.
        config.required.clear()
        config.default = "removed"
        requests = []
        sheet.on("request", lambda req: requests.append(req.url) if "/1/preview?" in req.url else None)
        sheet.reload()
        expect(sheet.locator(".printBar")).to_contain_text("기본 출력 양식이 등록되지 않았습니다.")
        expect(form).to_be_visible(timeout=1000)
        assert form.input_value() == "" and requests == []
        expect(pdf).to_be_disabled()
        form.select_option("sample")
        expect(paper).to_contain_text("preview")
        assert len(requests) == 1 and requests[0].endswith("?form=sample")
        config.required["pdf"] = ("missing",)
        pdf.click()
        expect(sheet.locator(".printBar")).to_contain_text("missing")
        form.select_option("basic")
        expect(paper).to_be_visible()
        expect(paper.locator("article")).to_have_count(0)
