"""요청 한 건의 DB 연결과 입력, 변경 권한, 업무 이력."""
import json

import psycopg
from flask import abort, current_app, has_request_context, request

import history
import identity

from .responses import fail


def connect():
    return psycopg.connect(current_app.config["DATABASE_URL"])


def read_json():
    # 화면이 Content-Type을 지정하지 않고 JSON.stringify() 결과를 보낸다.
    return json.loads(request.get_data(cache=False))


def require_change(area):
    # 요청 밖 샘플 생성 등 기존 Python 호출에는 웹 사용자가 없다.
    if has_request_context() and area not in identity.current_user().permissions:
        abort(fail(403, "변경 권한이 없습니다. 권한을 확인해 주세요."))


def record(db, kind, target, action, *, related=None):
    # 같은 내부 함수를 사용하는 요청 밖의 샘플 입력은 사용자 업무가 아니다.
    if has_request_context():
        history.record(db, kind, target, action, related=related)
