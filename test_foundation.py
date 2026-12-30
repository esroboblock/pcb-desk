"""공통 기반의 공개 경로와 정적 자산 경계."""
from datetime import date, datetime

import pytest

import app

pytestmark = pytest.mark.contract

ASSETS = {
    'frontend/app.js': 'text/javascript',
    'frontend/products/view.js': 'text/javascript',
    'frontend/products/editor.js': 'text/javascript',
    'frontend/products/style.css': 'text/css',
    'frontend/kits/view.js': 'text/javascript',
    'frontend/kits/style.css': 'text/css',
    'frontend/quote_requests/view.js': 'text/javascript',
    'frontend/quote_requests/analysis.js': 'text/javascript',
    'frontend/common/api.js': 'text/javascript',
    'frontend/common/cancel.js': 'text/javascript',
    'frontend/common/memo.js': 'text/javascript',
    'frontend/common/navigation.js': 'text/javascript',
    'frontend/common/tokens.css': 'text/css',
    'frontend/common/common.css': 'text/css',
    'frontend/customers/view.js': 'text/javascript',
    'frontend/estimates/view.js': 'text/javascript',
    'frontend/estimates/sheet.js': 'text/javascript',
    'frontend/estimates/style.css': 'text/css',
    'frontend/common/finder.js': 'text/javascript',
    'frontend/common/page.js': 'text/javascript',
    'frontend/common/search.js': 'text/javascript',
    'frontend/common/search.css': 'text/css',
    'frontend/mail/view.js': 'text/javascript',
    'frontend/mail/linked.js': 'text/javascript',
    'frontend/mail/list.js': 'text/javascript',
    'frontend/mail/filters.js': 'text/javascript',
    'frontend/mail/tags.js': 'text/javascript',
    'frontend/mail/contacts.js': 'text/javascript',
    'frontend/mail/works.js': 'text/javascript',
    'frontend/mail/guest.js': 'text/javascript',
    'frontend/mail/style.css': 'text/css',
    'frontend/orders/view.js': 'text/javascript',
    'frontend/orders/style.css': 'text/css',
    'frontend/processes/view.js': 'text/javascript',
    'frontend/processes/style.css': 'text/css',
    'frontend/specifications/view.js': 'text/javascript',
    'frontend/specifications/ledger.js': 'text/javascript',
    'frontend/specifications/style.css': 'text/css',
}


@pytest.mark.parametrize('path', ['/', '/next/'])
def test_frontend_assets(db, path):
    client = app.create_app(path).test_client()
    html = client.get(path).text
    assert '<script type="module" src="./frontend/app.js"></script>' in html
    for filename, mime in ASSETS.items():
        response = client.get(path + filename)
        assert response.status_code == 200
        assert response.mimetype == mime
        assert response.cache_control.no_store
    for filename in ['app.py', 'backend/__init__.py', 'frontend/../app.py',
                     'frontend/common/../../app.py', 'frontend/missing.js', '.git/config',
                     'frontend/customers/../../app.py', 'backend/customers/service.py',
                     'backend/products/service.py', 'backend/kits/service.py',
                     'backend/quote_requests/routes.py', 'sheet.js', 'backend/estimates/sheet.py', 'backend/estimates/service.py', 'order.js', 'backend/orders/service.py', 'frontend/quote_requests/style.css',
                     'mail.js', 'related.js', 'search.js', 'mail.css', 'backend/mail/routes.py', 'mail_store.py',
                     'frontend/products/../../app.py', 'frontend/kits/editor.js',
                     'backend/processes/service.py', 'backend/specifications/routes.py',
                     'frontend/specifications/../../app.py', 'frontend/processes/', 'spec.js', 'process.css']:
        assert client.get(path + filename).status_code == 404
    if path != '/':
        assert client.get('/frontend/app.js').status_code == 404


def test_response_compatibility():
    from backend.common.responses import empty_response, fail, json_response
    from backend.common.serialization import json_date

    assert app.json_response is json_response
    assert app.json_date is json_date
    assert json_response({'date': date(2026, 1, 2)}).json == {'date': '2026-01-02'}
    assert json_date(datetime(2026, 1, 2, 3, 4, 5)) == '2026-01-02 03:04:05'
    with pytest.raises(TypeError):
        json_date(object())
    assert json_response({}, charset=True).content_type == 'application/json; charset=utf-8'
    assert 'Content-Type' not in empty_response(204).headers
    assert fail(409, '충돌').json == {'message': '충돌'}


def test_register_blueprints(db):
    from backend import create_application
    from flask import Blueprint

    sample = Blueprint('sample', __name__)
    sample.get('/ping')(lambda: 'pong')
    application = create_application({}, base_path='/next/', blueprints=[sample])
    client = application.test_client()
    assert client.get('/next/ping').text == 'pong'
    assert client.get('/ping').status_code == 404
    assert client.get('/next?x=1').headers['Location'] == '/next/?x=1'
    assert client.open('/next/ping', method='OPTIONS').status_code == 501


@pytest.fixture(params=['/', '/next/'])
def policy_application(monkeypatch, request):
    """실제 공개 factory에 후속 업무를 대신할 blueprint를 함께 등록한다."""
    from flask import Blueprint, request as http_request
    import history
    import identity

    sample = Blueprint('policy_probe', __name__)
    child = Blueprint('child', __name__, url_prefix='/nested')

    def actor():
        user = identity.current_user()
        assert identity.current_user() is user
        return app.json_response({'id': user.actor_id, 'permissions': sorted(user.permissions),
                                  'candidates': [c.user_id for c in identity.assignee_candidates()]})

    sample.get('/probe/actor')(actor)
    child.get('/actor')(actor)
    sample.register_blueprint(child)
    sample.get('/probe/ok', endpoint='ok')(lambda: 'ok')

    @sample.post('/probe/change')
    def change():
        app.require_change('customers')
        return 'changed'

    @sample.post('/probe/memo')
    def memo():
        app.require_change('quotes')
        with app.connect() as db:
            app.save_memo(db, {'quote': 1, **http_request.json})
        return app.empty_response(204)

    @sample.get('/probe/history')
    def history_error():
        raise history.WriteError('화면에 노출하면 안 되는 오류 상세')

    sample.get('/probe/conflict', endpoint='conflict')(lambda: app.fail(409, '충돌'))
    sample.post('/probe/created', endpoint='created')(lambda: app.empty_response(201))
    original = app.create_application

    def assemble(config, **options):
        options['blueprints'] = [*options['blueprints'], sample]
        return original(config, **options)

    monkeypatch.setattr(app, 'create_application', assemble)
    monkeypatch.setattr(app, 'check_database', lambda **options: None)
    monkeypatch.setenv('DATABASE_URL', 'postgresql:///unused_policy_test')
    monkeypatch.setenv('MAIL_MODE', 'off')
    return request.param, lambda **options: app.create_app(request.param, **options).test_client()


@pytest.mark.parametrize('mode', ['standalone', 'external'])
def test_registered_blueprint_users(policy_application, mode):
    import identity

    path, create_client = policy_application
    calls = []
    actor = identity.Actor('module-user', '합성 사용자', {'customers'})

    def provider():
        calls.append(True)
        return actor

    options = {} if mode == 'standalone' else {
        'user_provider': provider,
        'candidate_provider': lambda user: [identity.Candidate(user.actor_id, user.display_name)],
    }
    client = create_client(**options)
    for endpoint in ['probe/actor', 'nested/actor']:
        response = client.get(path + endpoint)
        expected = identity.DEFAULT_USER if mode == 'standalone' else actor
        assert response.status_code == 200
        assert response.json == {'id': expected.actor_id, 'permissions': sorted(expected.permissions),
                                 'candidates': [] if mode == 'standalone' else [actor.actor_id]}
        assert response.cache_control.no_store
    assert len(calls) == (0 if mode == 'standalone' else 2)


@pytest.mark.parametrize('provider,status', [
    (lambda: None, 401),
    (lambda: (_ for _ in ()).throw(RuntimeError('외부 오류 상세')), 503),
    (lambda: {}, 503),
])
def test_registered_blueprint_denials(policy_application, provider, status):
    path, create_client = policy_application
    client = create_client(user_provider=provider)
    for endpoint in ['probe/actor', 'nested/actor', 'probe/history']:
        response = client.get(path + endpoint)
        assert response.status_code == status
        assert response.json == {'message': '인증이 필요합니다.' if status == 401 else '사용자 정보를 확인할 수 없습니다.'}


@pytest.mark.parametrize('allowed', [False, True])
def test_registered_blueprint_permissions(policy_application, allowed):
    import identity

    path, create_client = policy_application
    user = identity.Actor('module-user', '합성 사용자', {'customers'} if allowed else set())
    response = create_client(user_provider=lambda: user).post(path + 'probe/change')
    assert response.status_code == (200 if allowed else 403)
    if allowed:
        assert response.text == 'changed'
        assert response.cache_control.no_store
    else:
        assert response.json == {'message': '변경 권한이 없습니다. 권한을 확인해 주세요.'}


def test_registered_blueprint_response_policies(policy_application):
    path, create_client = policy_application
    client = create_client()
    assert client.get(path + 'probe/ok').cache_control.no_store
    error = client.get(path + 'probe/history')
    assert error.status_code == 500
    assert error.json == {'message': '업무 이력을 저장하지 못했습니다.'}
    assert not error.cache_control.no_store
    assert not client.get(path + 'probe/conflict').cache_control.no_store
    assert not client.post(path + 'probe/created').cache_control.no_store
    # 기존 삭제 경로는 오류에도 no-store를 붙이는 별도 계약을 유지한다.
    legacy = client.get(path + 'records/unknown/1')
    assert legacy.status_code == 404
    assert legacy.cache_control.no_store


@pytest.mark.parametrize('unavailable', [False, True])
def test_unregistered_routes_keep_http_contract(policy_application, unavailable):
    path, create_client = policy_application
    calls = []

    def provider():
        calls.append(True)
        if unavailable:
            raise RuntimeError('외부 오류 상세')
        return None

    client = create_client(user_provider=provider)
    for method, endpoint, status in [
        ('GET', path + 'missing', 404), ('POST', path + 'probe/ok', 404),
        ('DELETE', path + 'missing', 400), ('OPTIONS', path + 'probe/ok', 501),
    ]:
        response = client.open(endpoint, method=method)
        assert response.status_code == status
        assert response.mimetype == 'text/html'
        assert not response.cache_control.no_store
    if path != '/':
        assert client.get('/probe/actor').status_code == 404
        redirect = client.get(path.rstrip('/') + '?x=1')
        assert redirect.status_code == 308
        assert redirect.location == path + '?x=1'
        assert not redirect.cache_control.no_store
    assert not calls


@pytest.mark.common
@pytest.mark.parametrize('mode', ['standalone', 'external'])
def test_registered_blueprint_history_transaction(policy_application, db, quote, empty_database, monkeypatch, mode):
    import identity

    path, create_client = policy_application
    monkeypatch.setenv('DATABASE_URL', empty_database)
    actor = identity.Actor('module-editor', '합성 작성자', {'quotes'})
    client = create_client(**({} if mode == 'standalone' else {'user_provider': lambda: actor}))
    expected = identity.DEFAULT_USER if mode == 'standalone' else actor
    response = client.post(path + 'probe/memo', json={'memo': '첫 메모', 'before': ''})
    assert response.status_code == 204
    assert db.execute("SELECT memo FROM quote WHERE id=1").fetchone() == ('첫 메모',)
    assert db.execute("SELECT actor_id,display_name,action FROM business_history").fetchall() == [
        (expected.actor_id, expected.display_name, 'memo')]

    db.execute("ALTER TABLE business_history ADD CONSTRAINT reject_memo CHECK (action <> 'memo') NOT VALID")
    failed = client.post(path + 'probe/memo', json={'memo': '롤백 대상', 'before': '첫 메모'})
    assert failed.status_code == 500
    assert failed.json == {'message': '업무 이력을 저장하지 못했습니다.'}
    assert db.execute("SELECT memo FROM quote WHERE id=1").fetchone() == ('첫 메모',)
    assert db.execute("SELECT count(*) FROM business_history").fetchone() == (1,)
