"""공정의 HTTP 경로. 찾기와 현황은 누구나, 찍기와 빼기는 공정 권한이 있어야 한다."""
import psycopg
from flask import Blueprint, abort

from backend.common.documents import Conflict
from backend.common.request import connect, read_json, record, require_change
from backend.common.responses import empty_response, fail, json_response
from sheet import Invalid

from . import service

blueprint = Blueprint("processes", __name__)


def change(action):
    """바꾸고 결과를 돌려준다. 거절하면 기록하지 않고 그 까닭을 보낸다."""
    require_change("processes")
    try:
        data = read_json()
        if not isinstance(data, dict):
            raise TypeError
        with connect() as db:
            return action(db, data, record=record)
    except Conflict as error:
        abort(fail(409, str(error)))
    except psycopg.errors.UniqueViolation:
        abort(fail(409, "이미 저장된 내용입니다. 새로고침해 확인해 주세요."))
    except Invalid as error:
        abort(fail(400, str(error)))
    except (KeyError, ValueError, TypeError, psycopg.IntegrityError, psycopg.DataError, OverflowError):
        abort(400)


@blueprint.post("/process-scan")
def scan():
    return json_response(change(service.scan))


@blueprint.post("/process-removal")
def remove():
    change(service.remove)
    return empty_response(204)


@blueprint.get("/process-board")
@blueprint.get("/process-board/<id18:seen>")
def board(seen=None):
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        places = service.board(db, seen)
    return empty_response(204) if places is None else json_response(places)


@blueprint.get("/process-find/<rest:text>")
def find(text):
    try:
        with connect() as db:
            return json_response(service.find(db, text))
    except Invalid as error:
        return fail(400, str(error))
    except psycopg.DataError:
        abort(400)
