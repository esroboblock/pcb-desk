"""요청 한 건의 DB 연결과 입력, 변경 권한, 업무 이력, 저장 응답."""
import json

import psycopg
from flask import abort, current_app, has_request_context, request, url_for

import history
import identity

from .documents import Conflict, Invalid
from .responses import empty_response, fail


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


def save(action, resource, area, *, created=False, duplicate="이미 저장된 내용입니다. 새로고침해 확인해 주세요.",
         target=None, header=None):
    """업무 함수 action(db, data)로 JSON 요청 한 건을 저장하고 응답을 만든다.

    created면 돌려받은 번호의 주소를 201로 알린다. duplicate는 이미 있는 값을 다시 넣었을 때의 안내다.
    target은 고칠 문서로, 이 이름의 번호만 받는다. header는 돌려받은 값을 담을 응답 헤더의 이름이다."""
    require_change(area)
    try:
        data = read_json()
        if not isinstance(data, dict):
            raise TypeError
        if target is not None and {"order", "quote", "estimate"}.intersection(data) != {target}:
            return fail(400, "저장 경로와 대상 문서가 일치하지 않습니다.")
        with connect() as db:
            result = action(db, data)
    except Conflict as error:
        return fail(409, str(error))
    except psycopg.errors.UniqueViolation:
        return fail(409, duplicate)
    except Invalid as error:
        return fail(400, str(error))
    except (KeyError, ValueError, TypeError, psycopg.IntegrityError, psycopg.DataError, OverflowError):
        abort(400)
    if created and result is not None:
        return empty_response(201, Location=url_for("desk.index", _anchor=f"{resource}/{result}"))
    response = empty_response(204)
    if header is not None and result is not None:
        response.headers[header] = result
    return response
