"""모듈 초기화와 반복 화면 전환의 실제 브라우저 회귀."""
import os
from collections import Counter

import pytest

import app
from conftest import desk_wait

playwright = pytest.importorskip('playwright.sync_api')
expect = playwright.expect
pytestmark = pytest.mark.browser


@pytest.mark.parametrize('web', ['/', '/next/'], indirect=True)
def test_module_start_and_navigation(web, db, quote):
    app.estimates.draft_from_items(db, quote, record=app.record)
    errors, failed, requests = [], [], []
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv('CHROMIUM'))
        page = browser.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('console', lambda message: errors.append(message.text) if message.type == 'error' else None)
        page.on('requestfailed', lambda request: failed.append(request.url))
        page.on('response', lambda response: failed.append(response.url) if response.status >= 400 else None)
        page.on('request', lambda request: requests.append((request.method, request.url.split('?')[0])))
        try:
            page.goto(web + '/')
            expect(page.locator('.mailbar')).to_be_visible()
            counts = Counter(url.rsplit('/', 1)[-1] for method, url in requests if method == 'GET')
            assert counts['products'] == counts['overview'] == 1
            assert any(url.endswith('/frontend/common/api.js') for _, url in requests)
            # Importing the entry again must neither reload data nor attach more handlers.
            before = len(requests)
            page.evaluate("import('./frontend/app.js')")
            assert len(requests) == before
            for _ in range(2):
                for name in ['customers', 'products', 'quotes', 'estimates', 'orders', 'specs', 'process', 'mail']:
                    start = len(requests)
                    page.locator(f'nav a[href="#{name}"]').click()
                    desk_wait(page, 'desk=>desk.shownHash === location.hash')
                    expect(page.locator('#app section').first).to_be_visible()
                    counts = Counter(url.rsplit('/', 1)[-1] for method, url in requests[start:] if method == 'GET')
                    assert counts['products'] == counts['overview'] == 1
            # A single save after repeated navigation must issue a single POST.
            page.goto(web + '/#quotes/1')
            memo = page.locator('#memoText')
            expect(memo).to_be_visible()
            memo.fill('합성 메모')
            start = len(requests)
            page.get_by_role('button', name='메모 저장', exact=True).click()
            expect(page.locator('#memo [role=status]')).to_contain_text('저장')
            assert len([url for method, url in requests[start:] if method == 'POST' and url.endswith('/quote-memo')]) == 1
            assert db.execute('SELECT memo FROM quote WHERE id=1').fetchone() == ('합성 메모',)
            # Navigation rejection must keep the editor and the entered value.
            memo.fill('저장하지 않은 입력')
            page.once('dialog', lambda dialog: dialog.dismiss())
            page.locator('nav a[href="#customers"]').click()
            expect(memo).to_have_value('저장하지 않은 입력')
            page.wait_for_function("location.hash === '#quotes/1'")
            page.once('dialog', lambda dialog: dialog.accept())
            page.locator('nav a[href="#customers"]').click()
            desk_wait(page, "desk=>desk.shownHash === '#customers'")
            page.goto(web + '/#estimates/1')
            expect(page.locator('.sheet')).to_be_visible()
            page.goto(web + '/#orders/new')
            expect(page.locator('#app h1')).to_be_visible()
            assert not errors, errors
            assert not failed, failed
        finally:
            browser.close()
