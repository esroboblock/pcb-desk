"""요청 한 건의 DB 연결과 입력, 변경 권한, 업무 이력, 저장 응답."""
import json

import psycopg
from flask import abort, current_app, has_request_context, request, url_for

import history
import identity

from .documents import Conflict, Invalid
from .responses import empty_response, fail, json_response


def connect():
    """요청의 DB 연결. 앱을 띄우는 쪽이 연결 함수를 넘겼으면 그것만 쓰고, 그 함수가 거절하면 업무를 처리하지 않는다."""
    given = current_app.config["CONNECT"]
    if given is None:
        return psycopg.connect(current_app.config["DATABASE_URL"])
    try:
        return given()
    except (Exception, SystemExit):
        current_app.logger.exception("넘겨받은 함수가 DB 연결을 거절했습니다.")
        abort(fail(503, "데이터베이스에 연결할 수 없습니다. 관리자에게 알려 주세요."))


def read_json():
    # 화면이 Content-Type을 지정하지 않고 JSON.stringify() 결과를 보낸다.
    return json.loads(request.get_data(cache=False))


def require_change(area):
    # 요청 밖 샘플 생성 등 기존 Python 호출에는 웹 사용자가 없다.
    if has_request_context() and area not in identity.current_user().permissions:
        abort(fail(403, "변경 권한이 없습니다. 권한을 확인해 주세요."))


def require_quote_identity():
    """전환 전 열린 탭은 같은 ID와 버전으로도 다른 고객의 견적을 가리킬 수 있다."""
    if request.headers.get("X-Quote-Identity") != "unified-v1":
        abort(fail(409, "견적 번호 체계가 변경되었습니다. 새로고침한 뒤 견적을 다시 선택해 주세요."))


def current_actor():
    """바꾸는 사람. 요청 밖 샘플 생성에는 없다."""
    return identity.current_user() if has_request_context() else None


def record(db, kind, target, action, *, related=None):
    # 같은 내부 함수를 사용하는 요청 밖의 샘플 입력은 사용자 업무가 아니다.
    if has_request_context():
        history.record(db, kind, target, action, related=related)


def save(action, resource, area, *, created=False, duplicate="이미 저장된 내용입니다. 새로고침해 확인해 주세요.",
         target=None, header=None):
    """업무 함수 action(db, data)로 JSON 요청 한 건을 저장하고 응답을 만든다.

    area는 필요한 변경 권한이다. None이면 자기만 쓰는 필터이거나 처리 함수가 입력에 따라 권한을 확인한다.
    created면 돌려받은 번호의 주소를 201로 알린다. duplicate는 이미 있는 값을 다시 넣었을 때의 안내다.
    target은 고칠 문서로, 이 이름의 번호만 받는다. header는 돌려받은 값을 담을 응답 헤더의 이름이다."""
    if area is not None:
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
        return fail(409, str(error), **error.more)
    except psycopg.errors.UniqueViolation:
        return fail(409, duplicate)
    except Invalid as error:
        return fail(400, str(error))
    except (KeyError, ValueError, TypeError, psycopg.IntegrityError, psycopg.DataError, OverflowError):
        abort(400)
    if created and result is not None:
        return empty_response(201, Location=url_for("desk.index", _anchor=f"{resource}/{result}"))
    if isinstance(result, dict) and header is None:
        return json_response(result)
    response = empty_response(204)
    if header is not None and result is not None:
        response.headers[header] = result
    return response
