import json

import pytest
from flask import Flask

import app


pytestmark = pytest.mark.contract


@pytest.mark.parametrize("path", ["next", "//", "/a//b", "/../", "/next?x=1", "/next/#", ""])
def test_invalid_path(path):
    with pytest.raises(app.StartupError, match="기준 경로"):
        app.create_app(base_path=path)


def test_independent_apps(db, quote, monkeypatch):
    monkeypatch.setenv("MAIL_DEMO", "1")
    monkeypatch.setenv("MAIL_MODE", "virtual")
    root = app.create_app()
    assert isinstance(root, Flask) and not root.debug
    monkeypatch.setenv("MAIL_MODE", "off")
    mounted = app.create_app(base_path="/next/").test_client()
    monkeypatch.delenv("DATABASE_URL")
    assert root.test_client().get("/guest").status_code == 200
    assert mounted.get("/next/guest").status_code == 404
    assert mounted.post("/next/messages/staff", data="{}").json == {"message": "메일 발송 불가"}
    assert root.test_client().get("/data").json[0]["qid"] == quote
    assert mounted.get("/next/data").json[0]["qid"] == quote


def test_wsgi_contract(db, quote):
    client = app.create_app(base_path="/next").test_client()
    for method in ("GET", "POST", "DELETE"):
        response = client.open("/next?x=1&x=%2F", method=method)
        assert response.status_code == 308
        assert response.location == "/next/?x=1&x=%2F"
        assert client.open("/products", method=method).status_code == 404
    for path in ("/next//products", "/next/products/", "/next/next/products", "/next/static/app.py"):
        assert client.get(path).status_code == 404
    for mime in (None, "text/plain;charset=UTF-8", "application/json"):
        response = client.post("/next/estimates", data=json.dumps({"quote": quote}), content_type=mime)
        assert response.status_code == 201
        assert response.location.startswith("/next/#estimates/")
        assert response.data == b""
    assert client.post("/next/products", data="{").status_code == 400
    assert client.delete("/next/records/products/1").status_code == 400
    error = client.post("/next/products", json={"customer_id": 1, "name": "합성", "rows": 1, "cols": 0})
    assert error.status_code == 400
    assert error.json == {"message": "가로와 세로 개수를 1 이상의 정수로 입력해 주세요."}
    assert client.get("/next/products").headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("args,port,path", [
    ([], 8765, "/"),
    (["--host", "127.0.0.1", "--port", "8766", "--base-path", "/next/"], 8766, "/next/"),
])
def test_cli(db, monkeypatch, args, port, path):
    calls = []
    monkeypatch.setattr("sys.argv", ["app.py", *args])
    monkeypatch.setattr(app, "run_simple", lambda *a, **kw: calls.append((a, kw)))
    app.main()
    ((host, bound_port, application), options), = calls
    assert (host, bound_port) == ("127.0.0.1", port)
    assert not options.get("use_debugger") and not options.get("use_reloader")
    assert options["request_handler"].timeout == 15
    assert application.test_client().get(path + "products").status_code == 200


@pytest.mark.parametrize("base", ["", "/next"])
def test_incomplete_routes(db, base):
    client = app.create_app(base_path=base + "/").test_client()
    for path in ("/records/", "/records/products", "/records/products/", "/records/products/1/"):
        assert client.get(base + path).status_code == 400
        assert client.delete(base + path).status_code == 400
    assert client.delete(base + "/products").status_code == 400
    assert client.delete(base + "/records/unknown/1").status_code == 404
    assert client.get(base + "/records/unknown/1").status_code == 404
    assert client.post(base + "/records/products/1").status_code == 404
    assert client.get(base + "/messages/staff/1").status_code == 404
    for path in ("1/", "/1", "1//view", "/1/view"):
        error = client.get(base + "/messages/staff/" + path)
        assert error.status_code == 400
        assert error.json == {"message": "이름과 주소, 제목, 첨부파일을 확인하세요."}
    if base:
        assert client.delete("/records/products/").status_code == 404
