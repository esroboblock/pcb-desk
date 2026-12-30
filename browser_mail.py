"""Playwright 인수 검사. 각 경로에 별도 빈 테스트 DB를 지정한다."""
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from time import sleep
from urllib.request import urlopen
from uuid import uuid4

from playwright.sync_api import sync_playwright, expect

DRAWING = "도면.bin"


@contextmanager
def server(path, port, **settings):
    base = f"http://127.0.0.1:{port}{path}"
    proc = subprocess.Popen(
        [sys.executable, "app.py", "--port", str(port), "--base-path", path],
        env=dict(os.environ, MAIL_DEMO="1", MAIL_MODE="virtual", DATABASE_URL=os.environ["TEST_DATABASE_URL"]) | settings,
    )
    try:
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError("서버 기동 실패")
            try:
                with urlopen(base, timeout=1):
                    break
            except OSError:
                sleep(.05)
        yield base
    finally:
        proc.terminate()
        proc.wait()


def send(page, body, files):
    page.locator(".draft textarea").fill(body)
    upload = page.locator('input[type=file]')
    if body == "처음 <b>문의</b>":
        upload.set_input_files({"name": DRAWING, "mimeType": "application/octet-stream", "buffer": bytes(10485761)})
        page.get_by_text("가상 발송", exact=True).click()
        expect(page.locator("[role=alert]")).to_contain_text("초과")
        expect(page.locator(".draft textarea")).to_have_value(body)
    upload.set_input_files([{"name": name, "mimeType": "application/octet-stream", "buffer": content}
                            for name, content in files.items()])
    page.get_by_text("가상 발송", exact=True).click()
    expect(page.locator("article")).to_have_text(body)
    assert "#sent/" in page.url


def check(page, body, content):
    page.reload()
    expect(page.locator("article")).to_have_text(body)
    with page.expect_download() as download:
        page.locator(".file").filter(has_text=DRAWING).locator("a[download]").click()
    assert download.value.suggested_filename == DRAWING
    assert download.value.path().read_bytes() == content


def preview(page, name, text):
    """첨부를 창과 새 탭에서 본다. 창을 닫으면 보던 메일이 그대로다."""
    url = page.url
    page.locator(".file").filter(has_text=name).get_by_role("button", name="미리보기").click()
    expect(page.locator("dialog.viewer pre")).to_have_text(text)
    with page.expect_popup() as popup:
        page.locator("dialog.viewer").get_by_text("새 탭에서 열기").click()
    expect(popup.value.locator(".shown pre")).to_have_text(text)
    popup.value.close()
    page.locator("dialog.viewer").get_by_role("button", name="닫기").click()
    expect(page.locator("dialog.viewer")).to_be_hidden()
    assert page.url == url


def open_letter(page, tag, body):
    """견적요청 상세에서 메일을 펼쳐 본 뒤 메일 화면으로 간다."""
    url = page.url
    letter = page.locator(".linked details").filter(has_text=tag)
    letter.locator("summary").click()
    expect(letter.locator("article")).to_have_text(body)
    assert page.url == url
    letter.get_by_text("메일에서 보기").click()


def search(page, body):
    """보낸 메일을 본문으로 찾고, 새로고침해도 찾은 목록과 열어 둔 메일이 그대로인지 본다."""
    page.locator(".search input").fill("없는말 " + body)
    expect(page.locator(".results")).to_have_text(f"'없는말 {body}'가 든 보낸 메일이 없습니다.")
    page.locator(".search input").fill(body)
    expect(page.locator(".results .item")).to_have_count(1)
    page.reload()
    expect(page.locator(".search input")).to_have_value(body)
    expect(page.locator(".results .item")).to_have_count(1)
    expect(page.locator("article")).to_have_text(body)


def check_retries(guest):
    # 일반 HTTP 환경에서 제공되지 않는 API 없이 작성한다.
    guest.evaluate("Object.defineProperty(crypto, 'randomUUID', {value: undefined})")
    # 늦게 실패한 이전 목록 조회가 새 작성 화면을 덮지 않아야 한다.
    guest.evaluate("""() => {
        const original = window.fetch
        window.fetch = () => new Promise((resolve, reject) => {
            window.fetch = original
            window.failPrevious = () => reject(Error('이전 조회 오류'))
        })
        window.previous = window.onhashchange()
    }""")
    guest.get_by_text("＋ 새 메일").click()
    guest.locator(".draft textarea").fill("재시도 본문")
    guest.evaluate("() => { failPrevious(); return previous }")
    expect(guest.locator(".draft textarea")).to_have_value("재시도 본문")
    guest.locator("[name=title]").fill("응답 유실 검사")
    upload = guest.locator("input[type=file]")
    file = {"name": DRAWING, "mimeType": "application/octet-stream", "buffer": b"A"}
    upload.set_input_files(file)
    # 서버가 저장한 뒤 브라우저에 응답만 전달하지 않는다.
    guest.evaluate("""() => {
        const original = window.fetch
        window.fetch = async (...args) => {
            window.fetch = original
            const response = await original(...args)
            window.firstId = await response.json()
            throw Error('응답 유실')
        }
    }""")
    submit = guest.locator(".draft button")
    submit.click()
    expect(guest.locator("[role=alert]")).to_have_text("응답 유실")
    upload.set_input_files(dict(file, buffer=b"B"))
    submit.click()
    expect(submit).to_have_text("새 메일로 발송")
    expect(guest.locator("[role=alert]")).to_contain_text("이미 발송")
    expect(guest.locator(".draft textarea")).to_have_value("재시도 본문")
    submit.click()
    expect(guest.locator("article")).to_have_text("재시도 본문")
    assert guest.url.split("/")[-1] != str(guest.evaluate("firstId"))
    check(guest, "재시도 본문", b"B")


def run(browser, path, port):
    context = browser.new_context()
    staff, guest = context.new_page(), context.new_page()
    errors = []
    for page in (staff, guest):
        page.set_default_timeout(4000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
    title = "도면 문의 " + uuid4().hex[:8]
    original, revised = "처음 <b>문의</b>", "수정본입니다."
    with server(path, port) as base:
        staff.goto(base)
        staff.locator(".mailbar").wait_for()
        guest.goto(base + "guest")
        guest.locator("[name=person]").fill("미등록 합성")
        guest.locator("[name=address]").fill("visitor@example.test")
        guest.get_by_text("메일함 열기").click()
        guest.get_by_text("＋ 새 메일").click()
        guest.locator("[name=title]").fill(title)
        send(guest, original, {DRAWING: b"v1\0"})
        staff.locator(".item").filter(has_text=title).click()
        staff.locator("#customer").select_option(label="한빛전자")
        staff.locator("#register").click()
        quote = staff.locator('footer a[href^="#quote/"]')
        quote.wait_for()
        number = quote.inner_text().split()[0]
        assert re.fullmatch(r"E-[0-9]{10,}", number), number
        guest.locator(".mailbar a").first.click()
        guest.locator(".draft").wait_for(state="hidden")
        staff.get_by_text("답장", exact=True).click()
        send(staff, "사양서 요청", {"자료.txt": b"spec?"})
        guest.locator(".item").filter(has_text=title).click()
        expect(guest.locator("article")).to_have_text("사양서 요청")
        guest.get_by_text("답장", exact=True).click()
        send(guest, revised, {DRAWING: b"v2\xff", "사양서.txt": b"spec"})
        staff.locator(".mailbar a").first.click()
        staff.locator(".item").filter(has_text="Re: Re: " + title).click()
        staff.locator("#register").wait_for()
        expect(quote).to_have_count(0)
        reply_url = staff.url
        staff.locator(".item").filter(has=staff.get_by_text(title, exact=True)).click()
        quote.click()
        staff.locator(".linked summary").filter(has_text="원본 메일").wait_for()
        request_url = staff.url
    with server(path, port):
        staff.reload()
        open_letter(staff, "원본 메일", original)
        check(staff, original, b"v1\0")
        quote.click()
        assert staff.url == request_url
        staff.goto(reply_url)
        check(staff, revised, b"v2\xff")
        expect(staff.locator(".file a[download]")).to_have_count(2)
        expect(staff.get_by_text("전체 다운로드", exact=True)).to_have_count(1)
        staff.locator("#register").wait_for()
        check(guest, revised, b"v2\xff")
        for page in (staff, guest):
            expect(page.locator(".file").filter(has_text=DRAWING).get_by_role("button")).to_have_count(0)
            preview(page, "사양서.txt", "spec")
        search(guest, revised)
        staff.goto(request_url)
        expect(staff.locator(".linked summary")).to_have_count(1)
        expect(staff.locator(".linked summary").filter(has_text="원본 메일")).to_have_count(1)
        check_retries(guest)
        assert not errors, errors
        print(browser.version, request_url, number, "PASS")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        run(playwright.chromium.launch(executable_path=os.getenv("CHROMIUM")), sys.argv[1], int(sys.argv[2]))
