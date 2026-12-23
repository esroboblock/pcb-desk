"""공통 기반의 공개 경로와 정적 자산 경계."""
from datetime import date, datetime

import pytest

import app

pytestmark = pytest.mark.contract

ASSETS = {
    'frontend/app.js': 'text/javascript',
    'frontend/common/api.js': 'text/javascript',
    'frontend/common/navigation.js': 'text/javascript',
    'frontend/common/common.css': 'text/css',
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
                     'frontend/common/../../app.py', 'frontend/missing.js', '.git/config']:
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
