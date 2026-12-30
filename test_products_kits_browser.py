"""분리된 제품/KIT 화면의 공개 인터페이스와 실패 후 초안 보존."""
import os
from collections import Counter
import pytest
import app
from conftest import desk_value, desk_wait

playwright = pytest.importorskip('playwright.sync_api')
expect = playwright.expect
pytestmark = pytest.mark.browser


@pytest.mark.parametrize('web', ['/', '/next/'], indirect=True)
def test_products_kits_modules_and_rejected_edit(web, db, quote):
    pid = app.create_product(db, {'name': '검사 보드', 'width': 20, 'height': 30}, 1)
    kid = db.execute('SELECT max(id) FROM kit').fetchone()[0]
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv('CHROMIUM'))
        page = browser.new_page()
        errors, calls = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('request', lambda r: calls.append((r.method, r.url.rsplit('/', 1)[-1])))
        try:
            page.goto(web + '/#products')
            expect(page.locator('#app h1')).to_contain_text('제품 목록')
            assert desk_value(page, f'desk=>desk.products.get({pid}).name') == '검사 보드'
            assert desk_value(page, f'desk=>desk.kits.get({kid}).items[0].product') == pid
            for _ in range(2):
                page.evaluate(f"location.hash='kits/{kid}/edit'")
                expect(page.locator('#kitForm')).to_be_visible()
                desk_wait(page, 'desk=>desk.shownHash === location.hash')
                form = page.locator('#kitForm')
                form.locator('[name=width]').fill('77')
                form.locator('[name=name]').fill('보존할 구성')
                page.route('**/kits', lambda route: route.fulfill(status=409, content_type='application/json', body='{"error":"충돌"}'), times=1)
                page.once('dialog', lambda dialog: dialog.accept())
                with page.expect_response(lambda r: r.url.endswith('/kits') and r.request.method == 'POST'):
                    form.locator('[type=submit]').click()
                expect(form.locator('[type=submit]')).to_be_enabled()
                expect(form.locator('[name=width]')).to_have_value('77')
                expect(form.locator('[name=name]')).to_have_value('보존할 구성')
                with page.expect_response(lambda r: r.url.endswith('/kits') and r.request.method == 'POST'):
                    form.locator('[type=submit]').click()
                expect(page.locator('#app h1')).to_have_text('키트 상세')
                expect(page.locator('.drawing svg')).to_have_attribute('aria-label', '키트 크기 77 × 30 mm, 가로 1개 세로 1개')
                desk_wait(page, 'desk=>desk.shownHash === location.hash')
                assert desk_value(page, f'desk=>desk.kits.get({kid}).width') == 77
            db.execute('UPDATE product SET name=%s WHERE id=%s', ('최신 제품명', pid))
            page.evaluate(f"location.hash='products/{pid}'")
            expect(page.locator('#app h2')).to_have_text('최신 제품명')
            desk_wait(page, 'desk=>desk.shownHash === location.hash')
            assert desk_value(page, f'desk=>desk.products.get({pid}).name') == '최신 제품명'
            before = len(calls)
            page.evaluate("import('./frontend/app.js')")
            assert len(calls) == before
            assert Counter(calls)[('POST', 'kits')] == 4
            assert not errors
        finally:
            browser.close()


@pytest.mark.parametrize('web', ['/', '/next/'], indirect=True)
def test_editor_entrypoints_and_returns(web, db, quote):
    from test_order import model, new_order
    oid = app.create_order(db, new_order(model('제어', product=1)))
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv('CHROMIUM'))
        page = browser.new_page()
        errors, saves = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        # 창의 왼쪽에 보일 메일을 읽는 것은 저장이 아니다.
        page.on('request', lambda r: saves.append(r.url) if r.method == 'POST' and '/messages/' not in r.url else None)
        dialog = page.locator('#productDialog')
        def visit(where, selector):
            page.goto(web + '/#' + where)
            expect(page.locator(selector)).to_be_visible()
            desk_wait(page, 'desk=>desk.shownHash === location.hash')
        def cancel():
            dialog.locator('.closeForm').click()
            expect(dialog).to_be_hidden()
        try:
            visit('products', '#app .newProduct')
            page.locator('#app .newProduct').click()
            expect(dialog.locator('[name=customer_id]')).to_be_enabled()
            cancel()
            visit('customers/1', '#app .newProduct')
            page.locator('#app .newProduct').click()
            expect(dialog.locator('[name=customer_id]')).to_be_disabled()
            expect(dialog.locator('[name=customer_id]')).to_have_value('1')
            dialog.locator('[name=name]').fill('고객 화면 등록')
            dialog.locator('[type=submit]').click()
            expect(dialog).to_be_hidden()
            expect(page.locator('#app h2')).to_have_text('고객 화면 등록')
            assert len(saves) == 1
            visit(f'quote/{quote}', '#products [data-open="1"]')
            page.locator('#products .newProduct').click()
            expect(dialog.locator('[name=type]')).to_have_value('신규')
            cancel()
            page.locator('[data-copy="1"]').click()
            expect(dialog.locator('[name=name]')).to_have_value('제어')
            expect(dialog.locator('small.note')).to_contain_text(['복사했습니다.'])
            cancel()
            page.locator('[data-open="1"]').click()
            dialog.locator('[name=note]').fill('요청에서 저장한 특이사항')
            page.route('**/quote-items', lambda route: route.fulfill(status=409, content_type='application/json', body='{"message":"충돌"}'), times=1)
            dialog.locator('[type=submit]').click()
            expect(dialog.locator('[role=status]')).to_have_text('충돌')
            expect(dialog.locator('[name=note]')).to_have_value('요청에서 저장한 특이사항')
            dialog.locator('[type=submit]').click()
            expect(dialog).to_be_hidden()
            expect(page.locator('#products [role=status]')).to_have_text('제품을 저장했습니다.')
            assert db.execute("SELECT spec->>'note' FROM quote_item WHERE id=1").fetchone() == ('요청에서 저장한 특이사항',)
            assert db.execute('SELECT note FROM product WHERE id=1').fetchone() == (None,)
            visit(f'orders/{oid}', '#orderForm')
            page.locator('[data-act=open]').first.click()
            expect(dialog.locator('[name=name]')).to_have_value('제어')
            cancel()
            page.locator('[data-act=copy]').first.click()
            expect(dialog.locator('[name=name]')).to_have_value('제어')
            cancel()
            page.locator('#products .newProduct').click()
            expect(dialog.locator('[name=type]')).to_have_value('신규')
            cancel()
            db.execute('UPDATE quote SET canceled=true WHERE id=%s', (quote,))
            visit(f'quote/{quote}', '#products [data-open="1"]')
            page.locator('[data-open="1"]').click()
            expect(dialog.locator('[name=name]')).to_be_disabled()
            expect(dialog.locator('[type=submit]')).to_have_count(0)
            cancel()
            assert len(saves) == 3
            assert not errors
        finally:
            browser.close()


@pytest.mark.parametrize('web', ['/', '/next/'], indirect=True)
def test_product_selection_returns_via_public_callback(web, db, quote):
    from test_order import model, new_order
    oid = app.create_order(db, new_order(model('제어', product=1)))
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv('CHROMIUM'))
        page = browser.new_page()
        try:
            page.goto(web + f'/#quote/{quote}')
            expect(page.locator('#products .findItem')).to_be_visible()
            desk_wait(page, 'desk=>desk.shownHash === location.hash')
            # 소비자가 정한 복귀 동작을 호출해야 한다. 제품 모듈은 소비자의 DOM을 모른다.
            desk_value(page, '''desk => {
              window.selectionReturns=0
              const screen=desk.quoteRequests.screen(desk.rows.find(r=>r.qid))
              desk.products.find({...screen,onClose:()=>{
                window.selectionReturns++
                screen.onClose()
              }})
            }''')
            page.locator('#finder .productActions button').click()
            page.wait_for_function('window.selectionReturns === 1')
            expect(page.locator('#products .findItem')).to_be_focused()
            page.goto(web + f'/#orders/{oid}')
            expect(page.locator('#orderForm .findItem')).to_be_visible()
            desk_wait(page, 'desk=>desk.shownHash === location.hash')
            page.locator('#orderForm .findItem').click()
            page.locator('#finder [data-add="3"]').click()
            expect(page.locator('#finder [role=status]')).to_contain_text('발주에 넣었습니다.')
            page.locator('#finder .productActions button').click()
            expect(page.locator('#orderForm [name=quantity]:invalid')).to_be_focused()
        finally:
            browser.close()


@pytest.fixture(params=[False, True], ids=['editor', 'reader'])
def deletion_page(web, db, quote, monkeypatch, request):
    import identity
    readonly = request.param
    monkeypatch.setattr(identity, 'DEFAULT_USER', identity.Actor(
        'deletion-review', '삭제 검사자', set() if readonly else identity.ALL_PERMISSIONS))
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv('CHROMIUM'))
        page = browser.new_page()
        errors, alerts, calls = [], [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('dialog', lambda dialog: (alerts.append(dialog.message), dialog.accept()))
        page.on('request', lambda r: calls.append((r.method, r.url)))
        try:
            yield page, readonly, errors, alerts, calls
        finally:
            browser.close()


@pytest.mark.parametrize('web', ['/', '/next/'], indirect=True)
def test_product_deletion_and_impact_lookup(web, db, deletion_page):
    page, readonly, errors, alerts, calls = deletion_page
    pid = app.insert_product(db, 1, '삭제 <제품>', app.product_specs({}), None)
    code = db.execute('SELECT code FROM product WHERE id=%s', (pid,)).fetchone()[0]
    page.goto(web + f'/#products/{pid}')
    expect(page.locator('.deleteRecord')).to_have_text('제품 삭제 영향 조회' if readonly else '제품 삭제')
    page.locator('.deleteRecord').click()
    modal = page.locator('#deleteDialog')
    expect(modal).to_be_visible(timeout=3000)
    expect(modal.locator('p b')).to_have_text(code + ' · 삭제 <제품>')
    expect(modal.locator('p b *')).to_have_count(0)
    expect(page.locator('#finder')).to_be_hidden()
    if readonly:
        expect(modal.locator('.confirmDelete')).to_have_count(0)
        modal.get_by_role('button', name='닫기', exact=True).click()
        assert db.execute('SELECT name FROM product WHERE id=%s', (pid,)).fetchone() == ('삭제 <제품>',)
        assert not [url for method, url in calls if method == 'DELETE']
    else:
        modal.locator('.confirmDelete').click()
        expect(modal).to_be_hidden()
        expect(page.locator('#app h1')).to_contain_text('제품 목록')
        assert db.execute('SELECT 1 FROM product WHERE id=%s', (pid,)).fetchone() is None
        assert [url for method, url in calls if method == 'DELETE'] == [web + f'/records/products/{pid}']
    # 참조된 제품의 영향 조회는 이름을 표시하고 실제 삭제를 제한한다.
    page.goto(web + '/#products/1')
    # 앞 제품의 단추를 누르지 않도록 새 제품이 보인 뒤에 누른다.
    expect(page.locator('#app h2')).to_have_text('제어')
    page.locator('.deleteRecord').click()
    expect(modal).to_be_visible()
    expect(modal.locator('p b')).to_have_text('CTRL · 제어')
    expect(modal.locator('.dependencies a[href="#quote/1"]')).to_be_visible()
    expect(modal.locator('.confirmDelete')).to_have_count(0)
    assert not errors and not alerts


@pytest.mark.parametrize('web', ['/', '/next/'], indirect=True)
def test_customer_deletion_impact_with_products(web, db, deletion_page):
    page, readonly, errors, alerts, calls = deletion_page
    page.goto(web + '/#customers/1')
    expect(page.locator('.deleteRecord')).to_have_text('고객사 삭제 영향 조회' if readonly else '고객사 삭제')
    page.locator('.deleteRecord').click()
    modal = page.locator('#deleteDialog')
    expect(modal).to_be_visible(timeout=3000)
    expect(modal.locator('p b')).to_have_text('테스트 전자')
    expect(modal.locator('.dependencies a[href="#products/1"]')).to_have_text('제품 · CTRL · 제어 ↗')
    expect(modal.locator('.dependencies a[href="#products/3"]')).to_have_text('제품 · PWR · 전원 ↗')
    expect(modal.locator('.confirmDelete')).to_have_count(0)
    expect(page.locator('#finder')).to_be_hidden()
    modal.get_by_role('button', name='닫기', exact=True).click()
    expect(modal).to_be_hidden()
    assert db.execute('SELECT 1 FROM customer WHERE id=1').fetchone() == (1,)
    assert not [url for method, url in calls if method == 'DELETE']
    assert not errors and not alerts
