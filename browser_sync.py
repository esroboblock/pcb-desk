"""합성 외부 수집·발송 프로그램과 별도 Desk 프로세스의 인수 검사."""
import os
from datetime import datetime, timezone

import pytest
from playwright.sync_api import expect, sync_playwright

from browser_mail import preview, server
from database import connect
from mail_sync import claim, finish, register

pytestmark = [pytest.mark.browser, pytest.mark.contract]


CHANNEL = dict(source="sample", account="sales")
FROM = "sales@example.test"


def collect():
    with connect() as db:
        return register(db, **CHANNEL, folder="Inbox", uid="received-1", sent=False,
                        sender="미등록 발신자", sender_address="buyer@example.test", recipients=[FROM],
                        title="합성 도면 문의", body="견적 부탁드립니다.", original_id="<sample-1>",
                        received_at=datetime.now(timezone.utc), files=[("도면.txt", b"drawing")])


def accept(parent):
    with claim(**CHANNEL) as job:
        assert job["parent"] == parent and job["reply"]["original_id"] == "<sample-1>"
        assert job["body"] == "확인했습니다." and job["recipients"] == ["buyer@example.test"]
        assert job["files"] == [("답장.txt", b"reply")]
        assert finish(job["request_id"], job["attempt"], "success", result="합성 접수") is None
        return job


def collect_sent(job, original_id):
    with connect() as db:
        content = {k: job[k] for k in ("sender", "sender_address", "recipients", "cc", "title", "body", "files")}
        return register(db, **CHANNEL, folder="Sent", uid="1", uidvalidity="44", **content,
                        sent=True, original_id=original_id, sent_at=datetime.now(timezone.utc),
                        in_reply_to="<sample-1>", refs=["<sample-1>"])


@pytest.mark.parametrize("path", ["/", "/next/"])
def test_roundtrip(db, empty_database, path):
    db.execute("INSERT INTO customer(name) VALUES ('합성 고객')")
    parent = collect()
    settings = dict(DATABASE_URL=empty_database, MAIL_MODE="external", MAIL_SOURCE="sample",
                    MAIL_ACCOUNT="sales", MAIL_FROM=FROM)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        page = browser.new_page()
        page.set_default_timeout(15000)
        with server(path, 18783, **settings) as base:
            page.goto(base)
            page.locator(".item").filter(has_text="합성 도면 문의").click()
            expect(page.locator("article")).to_have_text("견적 부탁드립니다.")
            preview(page, "도면.txt", "drawing")
            with page.expect_download() as file:
                page.locator(".file a[download]").click()
            assert file.value.path().read_bytes() == b"drawing"
            page.locator("#customer").select_option(label="합성 고객")
            page.locator("#register").click()
            page.locator('footer a[href^="#quotes/"]').wait_for()
            page.get_by_text("답장", exact=True).click()
            page.locator(".draft textarea").fill("확인했습니다.")
            page.locator('input[type=file]').set_input_files(
                {"name": "답장.txt", "mimeType": "text/plain", "buffer": b"reply"})
            page.locator(".draft button").click()
            expect(page.locator(".dispatch")).to_contain_text("발송 대기")
            refreshed = []
            page.on("request", lambda req: refreshed.append(req.url))
            page.wait_for_event("response", predicate=lambda res: res.url.endswith("/staff/progress"), timeout=5000)
            assert not any(url.endswith("/staff/requests") for url in refreshed)
            job = accept(parent)
            expect(page.locator(".dispatch")).to_contain_text("SMTP 접수 완료 · 원본 수집 대기", timeout=8000)
            expect(page.locator(".item")).to_have_count(0)
            assert any(url.endswith("/staff/requests") for url in refreshed)
            assert not any(url.endswith(("/products", "/overview")) for url in refreshed)
        mid = collect_sent(job, job["message_id"])
        with server(path, 18783, **dict(settings, MAIL_MODE="off")):
            page.reload()
            expect(page.locator(".dispatch")).to_contain_text("원본 연결 완료")
            expect(page.locator('.dispatch a[href^="#quotes/"]')).to_have_count(1)
            page.locator(f'.dispatch a[href="#sent/{mid}"]').click()
            expect(page.locator(".item")).to_have_count(1)
            expect(page.locator(".detail")).to_contain_text("SMTP 접수 완료 · 합성 접수")
            expect(page.locator(".mailbar")).to_contain_text("발송 불가")
            expect(page.locator('a[href="#write"]')).to_have_count(0)
            page.locator(f'.detail a[href="#mail/{parent}"]').click()
            page.locator('footer a[href^="#quotes/"]').wait_for()
            preview(page, "도면.txt", "drawing")
        browser.close()


@pytest.mark.parametrize("path", ["/", "/next/"])
def test_reply_after_switch(db, empty_database, path):
    from virtual_mail import PostgresMailbox, STAFF

    external = collect()
    virtual = PostgresMailbox(db, "visitor@example.test").send(
        dict(key="00000000-0000-4000-8000-000000000001", name="합성", to=STAFF, title="가상 문의", body="문의"))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        page = browser.new_page()
        for mode, account, mid in [("external", "sales", virtual), ("external", "other", external),
                                   ("virtual", "sales", external)]:
            with server(path, 18783, DATABASE_URL=empty_database, MAIL_MODE=mode, MAIL_SOURCE="sample",
                        MAIL_ACCOUNT=account, MAIL_FROM=FROM) as base:
                page.goto("about:blank")
                page.goto(base + f"#mail/{mid}")
                expect(page.locator(".detail")).to_contain_text("답장할 수 없습니다")
                expect(page.locator('a[href^="#reply/"]')).to_have_count(0)
                page.goto(base + f"#reply/{mid}")
                expect(page.locator(".detail")).to_have_text("현재 발송 방식이나 계정으로 이 메일에 답장할 수 없습니다.")
                expect(page.locator(".draft")).to_have_count(0)
        browser.close()


@pytest.mark.parametrize("path", ["/", "/next/"])
def test_manual_link(db, empty_database, path):
    settings = dict(DATABASE_URL=empty_database, MAIL_MODE="external", MAIL_SOURCE="sample",
                    MAIL_ACCOUNT="sales", MAIL_FROM=FROM)
    with sync_playwright() as pw, server(path, 18783, **settings) as base:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        page = browser.new_page()
        page.goto(base + "#write")
        page.locator('[name="to"]').fill("buyer@example.test")
        page.locator('[name="title"]').fill("합성 발신")
        page.locator(".draft textarea").fill("확인")
        page.locator(".draft button").click()
        expect(page.locator(".dispatch")).to_contain_text("발송 대기")
        with claim(**CHANNEL) as job:
            finish(job["request_id"], 1, "unknown")
        mid = collect_sent(job, None)
        db.execute("""INSERT INTO mail_dispatch(request_id, source, account, payload, state)
                      SELECT gen_random_uuid(),source,account,payload,'success'
                      FROM mail_dispatch CROSS JOIN generate_series(1,25)""")
        page.goto(base + f"#sent/{mid}")
        expect(page.locator(".detail article")).to_have_text("확인")
        expect(page.locator(".dispatch")).not_to_contain_text(job["request_id"])
        page.get_by_role("button", name="전체 요청 보기").click()
        expect(page.locator(".dispatch")).to_contain_text(job["request_id"])
        page.get_by_label("발송 요청 선택").select_option(value=job["request_id"])
        expect(page.locator(".detail")).to_contain_text("주소·제목·본문·첨부 일치")
        page.on("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="원본 연결", exact=True).click()
        expect(page.locator(".detail")).to_contain_text(job["request_id"])
        page.get_by_role("button", name="전체 요청 보기").click()
        expect(page.locator(".dispatch")).to_contain_text("결과 미확인 · 원본 연결 완료")
        expect(page.locator(".detail")).to_contain_text("결과 미확인")
        expect(page.locator(".detail")).not_to_contain_text("SMTP 접수 완료")
        expect(page.locator(".item")).to_have_count(1)
        browser.close()


def test_draft_snapshot_while_reading_files(db, empty_database):
    import app

    db.execute("INSERT INTO customer(name) VALUES ('합성 고객')")
    first = app.create_quote(db, collect(), 1)
    other = register(db, **CHANNEL, folder="Inbox", uid="received-2", sent=False,
                     sender="합성", sender_address="other@example.test", recipients=[FROM], title="추가 문의", body="문의")
    second = app.create_quote(db, other, 1)
    settings = dict(DATABASE_URL=empty_database, MAIL_MODE="external", MAIL_SOURCE="sample",
                    MAIL_ACCOUNT="sales", MAIL_FROM=FROM)
    with sync_playwright() as pw, server("/", 18783, **settings) as base:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        page = browser.new_page()
        page.goto(base + "#write")
        form = page.locator(".draft")
        form.locator('[name="to"]').fill("buyer@example.test")
        form.locator('[name="title"]').fill("자료")
        form.locator('[name="work"]').select_option(f"quote_id/{first}")
        form.locator('[type="file"]').set_input_files(
            {"name": "자료.txt", "mimeType": "text/plain", "buffer": b"first"})
        page.evaluate("""() => {
          const read = FileReader.prototype.readAsDataURL
          FileReader.prototype.readAsDataURL = function(file){
            window.resumeRead = () => read.call(this,file)
            window.failRead = () => this.onerror()
          }
        }""")
        form.locator("button").click()
        page.evaluate("failRead()")
        expect(form.locator('[role="alert"]')).to_contain_text("읽지 못했습니다")
        assert form.locator(":disabled").count() == 0
        form.locator("button").click()
        editable = form.locator("input:enabled,textarea:enabled,select:enabled,button:enabled").count()
        # 스크립트가 비활성 폼을 바꿔도 클릭할 때 선택한 업무를 보낸다.
        form.evaluate("""(form, next) => {
          form.elements.work.value = next
          form.elements.to.value = 'other@example.test'
          resumeRead()
        }""", f"quote_id/{second}")
        expect(page.locator(".dispatch")).to_contain_text("발송 대기")
        assert db.execute("SELECT quote_id FROM mail_dispatch").fetchone() == (first,)
        assert editable == 0
        with claim(**CHANNEL) as job:
            assert job["recipients"] == ["buyer@example.test"] and job["files"] == [("자료.txt", b"first")]
        browser.close()


def test_open_history_stays_visible_with_pending_request(db, empty_database):
    settings = dict(DATABASE_URL=empty_database, MAIL_MODE="external", MAIL_SOURCE="sample",
                    MAIL_ACCOUNT="sales", MAIL_FROM=FROM)
    with sync_playwright() as pw, server("/", 18783, **settings) as base:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        page = browser.new_page()
        page.goto(base + "#write")
        page.locator('.draft [name="to"]').fill("buyer@example.test")
        page.locator('.draft [name="title"]').fill("발송 예정")
        page.locator(".draft button").click()
        expect(page.locator(".dispatch")).to_contain_text("발송 대기")
        db.execute("""INSERT INTO mail_dispatch(request_id,source,account,payload,state,updated)
                      SELECT gen_random_uuid(),source,account,payload,'success',updated - i * interval '1 hour'
                      FROM mail_dispatch CROSS JOIN generate_series(1,30) i""")
        page.clock.install()
        page.reload()
        page.get_by_role("button", name="전체 요청 보기").click()
        expect(page.locator(".dispatch p")).to_have_count(31)
        polls = []
        page.on("request", lambda req: polls.append(req.url))
        page.clock.fast_forward(2500)
        expect(page.locator(".dispatch p")).to_have_count(31)
        assert not any(url.endswith(("/staff/requests", "/staff/progress")) for url in polls)
        browser.close()
