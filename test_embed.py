"""다른 앱에 넣어 실행하는 방법. 넘겨받은 DB 연결, 실행에 필요한 파일, 메일 화면에 붙일 모듈의 주소."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

import app
import database

pytestmark = pytest.mark.contract
ROOT = Path(__file__).parent
SCREENS = {"/next/", "/next/guest", "/next/frontend/<path:filename>", "/next"}


@pytest.mark.parametrize("refusal", [RuntimeError, SystemExit])
def test_refused_connection_stops_every_request(db, quote, monkeypatch, refusal):
    """넘긴 함수가 연결을 거절하면 화면 파일 말고는 어느 경로도 업무를 처리하지 않고, 다른 길로 DB에 닿지도 않는다."""
    asked = []

    def refuse():
        asked.append(1)
        raise refusal("소유자가 다릅니다.")

    monkeypatch.setenv("MAIL_DEMO", "1")
    client_app = app.create_app("/next/", connect=refuse)
    for owner in (psycopg, database):
        monkeypatch.setattr(owner, "connect", lambda *_, **__: pytest.fail("넘긴 함수를 거치지 않았습니다."))
    client = client_app.test_client()
    values = {"kind": "orders", "raw_id": "1", "box": "staff", "number": "W-1", "section": "overview", "target": "mail"}
    values.update(action="preview")
    seen = 0
    for rule in client_app.url_map.iter_rules():
        if rule.rule in SCREENS:
            continue
        with client_app.test_request_context("/next/"):
            address = client_app.url_for(rule.endpoint, **{key: ("estimate" if key=="kind" and rule.endpoint.startswith("documents.") else values.get(key, 1)) for key in rule.arguments})
        if rule.endpoint.startswith("documents.") and not rule.endpoint.endswith(".output"):
            # 설정과 편집은 DB를 열지 않는다. 사용자 확인 실패는 별도로 확인한다.
            continue
        for method in rule.methods & {"GET", "POST", "DELETE"}:
            # 저장 경로는 연결하기 전에 대상 문서의 종류를 본다.
            answers = [client.open(address, method=method, json=body, headers={"X-Item-Count": "0"})
                       for body in ({}, {"estimate": 1}, {"quote": 1}, {"order": 1})]
            refused = [answer for answer in answers if answer.status_code == 503]
            assert refused and all(answer.status_code in (400, 503) for answer in answers), (method, address, [a.status_code for a in answers])
            assert "소유자" not in refused[0].get_data(as_text=True)
            seen += 1
    assert seen > 30 and len(asked) >= seen


def test_given_connection_is_used(db, quote):
    """넘긴 함수가 연 연결로 읽고 쓴다. 넘기지 않으면 DATABASE_URL로 연결한다."""
    opened = []

    def connect():
        opened.append(database.connect())
        return opened[-1]

    client = app.create_app("/next/", connect=connect).test_client()
    assert client.get("/next/products").status_code == 200
    assert client.post("/next/quote-memo", json={"quote": 1, "before": "", "memo": "참고"}).status_code == 204
    assert len(opened) == 2 and all(one.closed for one in opened)
    assert app.create_app().test_client().get("/products").json["items"] and len(opened) == 2
    with pytest.raises(app.StartupError, match="DB 연결 함수"):
        app.create_app(connect="postgresql:///")


@pytest.mark.parametrize("address", ["", "staff.js", "//other.example/staff.js", "/\\other.example/staff.js", "https://other.example/staff.js", "./a b.js", 1])
def test_extension_from_this_server_only(db, address):
    with pytest.raises(app.StartupError, match="모듈"):
        app.create_app(mail_extension=address)


def test_extension_is_for_staff_only(db, monkeypatch):
    monkeypatch.setenv("MAIL_DEMO", "1")
    client = app.create_app("/next/", mail_extension='./staff.js?a="1"').test_client()
    assert b'<meta name="mail-extension" content="./staff.js?a=&quot;1&quot;">' in client.get("/next/").data
    assert b"mail-extension" not in client.get("/next/guest").data
    assert b"mail-extension" not in app.create_app().test_client().get("/").data


RUN = """
import importlib, os, sys
from pathlib import Path
here = Path.cwd()
for path in here.glob("*.py"):
    assert Path(importlib.import_module(path.stem).__file__).parent == here
import app
client = app.create_app("/next/").test_client()
for path in ("", "guest", "products", "messages/staff/overview", *("frontend/" + name for name in app.FRONTEND_ASSETS)):
    assert client.get("/next/" + path).status_code == 200, path
"""


def test_listed_files_are_enough(db, quote, tmp_path):
    """runtime-files.txt에 적힌 것만 복사해 DB를 올리고 화면과 API를 연다."""
    for name in (ROOT / "runtime-files.txt").read_text().split():
        if name.endswith("/"):
            shutil.copytree(ROOT / name, tmp_path / name, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copyfile(ROOT / name, tmp_path / name)
    env = {**os.environ, "MAIL_DEMO": "1", "MAIL_MODE": "virtual", "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("PYTHONPATH", None)
    for command in (["-m", "alembic", "upgrade", "head"], ["-c", RUN]):
        done = subprocess.run([sys.executable, *command], cwd=tmp_path, env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[-2000:]
