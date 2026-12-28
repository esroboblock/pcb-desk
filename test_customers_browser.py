"""고객사 표준 화면: 루트/하위 경로와 classic 소비 화면을 함께 검사한다."""
import os
from collections import Counter

import pytest

import app
from conftest import desk_value, desk_wait

playwright = pytest.importorskip('playwright.sync_api')
expect = playwright.expect
pytestmark = pytest.mark.browser


@pytest.mark.parametrize('web', ['/', '/next/'], indirect=True)
def test_empty_customers_and_public_interface(web):
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv('CHROMIUM'))
        page = browser.new_page()
        try:
            page.goto(web + '/#customers')
            expect(page.locator('#app')).to_contain_text('등록된 고객사가 없습니다.')
            assert desk_value(page, "desk=>desk.customers.get(99) === undefined")
            assert desk_value(page, "desk=>desk.customers.search('없는 회사').length") == 0
            assert desk_value(page, "desk=>desk.customers.options()") == ''
            page.goto(web + '/#customers/999')
            page.wait_for_function("location.hash === '#customers'")
            expect(page.locator('#app')).to_contain_text('등록된 고객사가 없습니다.')
        finally:
            browser.close()


@pytest.mark.parametrize('web', ['/', '/next/'], indirect=True)
def test_customers_relations_refresh_and_consumers(web, db, quote):
    special = '한글 <전자> & "회사"'
    db.execute('INSERT INTO customer(name) VALUES (%s)', (special,))
    db.execute("INSERT INTO mail(sender,sender_company_id,title,body,time) VALUES ('다른 발신자',2,'별도 거래','본문','11:00')")
    app.create_quote(db, 2, 1)
    db.execute("INSERT INTO mail(sender,title,body,time) VALUES ('미접수','고객사 선택','본문','12:00')")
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
            page.locator('nav a[href="#customers"]').click()
            expect(page.locator('#app h1')).to_contain_text('고객사 목록')
            row = page.locator('#app tr').filter(has=page.get_by_role('link', name='테스트 전자', exact=True))
            expect(row.locator('td')).to_have_text(['테스트 전자', '2건', '2건', '2개'])
            other = page.locator('#app tr').filter(has=page.get_by_role('link', name='다른 고객', exact=True))
            expect(other.locator('td')).to_have_text(['다른 고객', '1건', '0건', '1개'])
            search = page.get_by_role('searchbox', name='고객사 찾기')
            search.fill('테스트')
            page.get_by_role('link', name='테스트 전자', exact=True).click()
            expect(page.locator('#app h2')).to_have_text('테스트 전자')
            expect(page.locator('#app h3')).to_have_text(['담당자 0', '연결된 메일 2', '연결된 견적요청 2', '보유 제품 2', '보유 키트'])
            page.get_by_role('link', name='← 고객사 목록', exact=True).click()
            expect(page.get_by_role('searchbox', name='고객사 찾기')).to_have_value('테스트')
            page.goto(web + '/#customers/3')
            expect(page.locator('#app h2')).to_have_text(special)
            assert page.locator('#app h2 *').count() == 0
            page.locator('#app .newProduct').click()
            expect(page.locator('#productDialog select[name=customer_id]')).to_be_disabled()
            expect(page.locator('#productDialog select[name=customer_id]')).to_have_value('3')
            page.locator('#productDialog').get_by_role('button', name='취소', exact=True).click()
            expect(page.locator('#app')).to_contain_text('연결된 항목이 없습니다.')
            expect(page.locator('#app')).to_contain_text('등록된 제품이 없습니다.')
            page.reload()
            expect(page.locator('#app h2')).to_have_text(special)
            # 관련 업무 링크와 타 업무의 고객사 링크를 왕복한다.
            page.goto(web + '/#customers/1')
            page.locator('#app a[href="#mail/1"]').click()
            expect(page.locator('#app a[href="#customers/1"]').first).to_be_visible()
            page.goto(web + '/#mail/3')
            expect(page.locator('#customer')).to_be_visible()
            expect(page.locator('#customer option')).to_have_text(['거래 고객사 선택', *[name for name, in db.execute('SELECT name FROM customer ORDER BY name')]])
            page.locator('#customer').select_option('2')
            page.locator('#receive').click()
            expect(page.locator('#app h1')).to_contain_text('발주')
            expect(page.locator('#orderOwner')).to_contain_text('다른 고객')
            page.goto(web + '/#orders/new')
            owner = page.locator('#orderOwner')
            owner.get_by_role('searchbox').fill('테스트')
            owner.get_by_role('button', name='선택', exact=True).click()
            expect(owner).to_contain_text('테스트 전자')
            # 화면 갱신이 고객사 단일 저장소를 교체한 뒤 모든 공개 조회가 최신 자료를 읽는다.
            db.execute("UPDATE customer SET name='갱신 고객사' WHERE id=1")
            page.once('dialog', lambda dialog: dialog.accept())
            page.goto(web + '/#customers/1')
            expect(page.locator('#app h2')).to_have_text('갱신 고객사')
            assert desk_value(page, 'desk=>desk.customers.get(1).name') == '갱신 고객사'
            assert desk_value(page, "desk=>desk.customers.search('갱신')[0].name") == '갱신 고객사'
            for _ in range(2):
                page.locator('nav a[href="#products"]').click()
                # 같은 고객사 제목은 이전 DOM에도 남는다. 서로 다른 화면의 완료를 기다린다.
                desk_wait(page, "desk=>desk.shownHash === '#products' && location.hash === '#products'")
                page.locator('#app a[href="#customers/1"]').first.click()
                desk_wait(page, "desk=>desk.shownHash === '#customers/1' && location.hash === '#customers/1'")
                expect(page.locator('#app h2')).to_have_text('갱신 고객사')
            before = len(requests)
            page.evaluate("import('./frontend/app.js')")
            assert len(requests) == before
            page.goto(web + '/#mail/3')
            expect(page.locator('#customer')).to_be_visible()
            page.locator('#customer').select_option('1')
            expect(page.locator('#customer option:checked')).to_have_text('갱신 고객사')
            assert not errors, errors
            assert not failed, failed
        finally:
            browser.close()
