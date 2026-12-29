"""동일 DB를 쓰는 두 앱에서 사용자 제공 함수만 달리한다."""
import os
from contextlib import contextmanager
from threading import Thread

import pytest
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

import app
from conftest import handoff_data
import identity
import mail_sync
from test_mail_sync import CHANNEL, CONFIG, external, sent_letter
from test_order import model, new_order
from test_permissions import client
from test_virtual_mail import draft


pytestmark = [pytest.mark.browser, pytest.mark.common]


@contextmanager
def serve(path, name, permissions):
    def identify():
        return identity.Actor(name, name, permissions)

    with make_server("127.0.0.1", 0, app.create_app(path, user_provider=identify), threaded=True) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}{path}"
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def browser():
    with sync_playwright() as driver:
        instance = driver.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        yield instance
        instance.close()


@pytest.mark.parametrize("path", ["/", "/next/"])
def test_documents(browser, db, quote, path, monkeypatch):
    monkeypatch.setenv("MAIL_DEMO", "1")
    app.create_order(db, new_order(model("제어", 1)))
    rights = {"quotes"}
    with serve(path, "독자", set()) as reader, serve(path, "편집자", rights) as editor:
        first, second = browser.new_page(), browser.new_page()
        first.goto(reader + "#quote/1")
        second.goto(editor + "#quote/1")
        expect(first.locator("#memoText")).not_to_be_editable()
        expect(first.locator(".findItem")).to_be_disabled()
        expect(first.locator("[data-open='1']")).to_be_enabled()
        expect(second.locator(".findItem")).to_be_enabled()
        expect(second.locator(".newProduct")).to_be_disabled()
        second.locator("[data-open='1']").click()
        dialog = second.locator("#productDialog")
        expect(dialog.locator("[name=name]")).to_be_editable()
        dialog.locator("[name=array_cols]").fill("4")
        dialog.locator("[name=array_rows]").fill("1")
        dialog.locator("[type=submit]").click()
        expect(dialog).not_to_be_visible()
        assert db.execute("SELECT array_cols FROM quote_item WHERE id=1").fetchone() == (4,)
        memo = second.locator("#memoText")
        memo.fill("작성 중")
        rights.clear()
        alerts = []
        second.on("dialog", lambda d: (alerts.append(d.message), d.accept()))
        with second.expect_response("**/quote-memo") as result:
            second.locator("#memo button").click()
        assert result.value.status == 403
        expect(memo).to_be_editable()
        expect(memo).to_have_value("작성 중")
        assert "권한" in alerts[0] and db.execute("SELECT memo FROM quote").fetchone() == ("",)
        rights.update(identity.ALL_PERMISSIONS)
        second.reload()
        second.locator("[data-open='1']").click()
        dialog.locator("[name=name]").fill("제어 변경")
        dialog.locator("[type=submit]").click()
        expect(second.locator("[data-open='1']")).to_have_text("제어 변경")
        assert db.execute("SELECT spec->>'name' FROM quote_item WHERE id=1").fetchone() == ("제어 변경",)
        app.create_estimate(db, handoff_data(db, quote))
        first.reload()
        expect(first.locator("#estimateActions")).to_contain_text("조회 전용")
        expect(first.locator("#linkedMails details")).to_have_count(1)
        expect(first.locator("#estimateActions button")).to_have_count(0)
        first.goto(reader + "#orders/1")
        expect(first.locator("#orderForm .findItem")).to_be_disabled()
        expect(first.locator("#orderForm [name=quantity]")).to_have_count(0)
        first.goto(reader + "#products/1")
        expect(first.locator("#productSpecs button")).to_be_disabled()
        first.goto(reader + "guest?box=a@example.test#write")
        expect(first.locator(".detail")).to_contain_text("조회 전용")
        second.goto(editor + "guest?box=a@example.test#write")
        expect(second.locator(".draft button")).to_be_enabled()


def test_order_only(browser, db, quote):
    app.create_order(db, new_order(model("제어", 1)))
    with serve("/", "발주", {"orders"}) as base:
        page = browser.new_page()
        page.goto(base + "#orders/1")
        expect(page.locator(".newProduct")).to_be_disabled()
        expect(page.locator(".copy")).to_be_disabled()
        page.locator('[data-act=open]').click()
        expect(page.locator("#productDialog [name=name]")).to_be_disabled()
        page.locator("#productDialog [name=type]").select_option("수정")
        page.locator("#productDialog [type=submit]").click()
        page.locator("#orderForm [name=quantity]").fill("30")
        page.locator("#orderForm footer button").click()
        expect(page.locator("#orderForm [role=status]")).to_have_text("저장했습니다.")
        assert db.execute("SELECT type,quantity FROM order_model").fetchone() == ("수정", 30)
        assert db.execute("SELECT name FROM product WHERE id=1").fetchone() == ("제어",)


def test_external_reader(browser, db, external):
    payload = draft("visitor@example.test", mode="external", channel=CONFIG)
    key = client("mail").post("/messages/staff", json=payload).json["request_id"]
    with mail_sync.claim(*CHANNEL) as job:
        mail_sync.finish(key, 1, "unknown")
    mid = mail_sync.register(db, **dict(sent_letter(job), original_id=None))
    with serve("/next/", "독자", set()) as base:
        page = browser.new_page()
        page.goto(base + f"#sent/{mid}")
        page.get_by_label("발송 요청 선택").select_option(key)
        expect(page.locator(".detail")).to_contain_text("주소·제목·본문·첨부 일치")
        expect(page.get_by_role("button", name="원본 연결")).to_be_disabled()
        expect(page.locator('a[href="#write"]')).to_have_count(0)
        assert db.execute("SELECT mid FROM mail_dispatch").fetchone() == (None,)


def test_estimate_denial_keeps_mail_note(browser, db, quote):
    app.create_estimate(db, handoff_data(db, quote))
    rights = {"estimates"}
    with serve("/next/", "견적 담당", rights) as base:
        page = browser.new_page(viewport={"width": 1440, "height": 2400})
        page.set_default_timeout(5000)
        page.on("dialog", lambda dialog: dialog.accept())
        page.goto(base + "#quote/1")
        note = page.locator(".mailNote input")
        note.fill("저장 전 메모")
        rights.clear()
        with page.expect_response("**/estimate-mails") as update:
            note.blur()
        assert update.value.status == 403
        expect(page.locator(".mailNote .retry")).to_be_visible()
        page.locator("[data-estimate]").click()
        with page.expect_response("**/estimate-status") as change:
            page.get_by_role("menuitem", name="취소").click()
            page.locator("#cancelDialog [name=reason]").fill("중복")
            page.locator("#cancelDialog button").last.click()
        assert change.value.status == 403
        expect(page.locator("#cancelDialog [role=status]")).to_contain_text("권한")
        assert note.input_value() == "저장 전 메모"
        assert db.execute("SELECT canceled,version FROM estimate").fetchone() == (False, 2)
        assert db.execute("SELECT note FROM estimate_mail").fetchone() == ("",)
