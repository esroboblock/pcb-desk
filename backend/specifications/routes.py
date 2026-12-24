"""사양서의 HTTP 경로. 삭제는 여러 업무가 함께 쓰는 records 경로가 서비스를 부른다."""
import psycopg
from flask import Blueprint, Response, abort, url_for

from backend.common.documents import Conflict
from backend.common.request import connect, read_json, require_change
from backend.common.responses import empty_response, fail
from sheet import Invalid

from . import service


def create_blueprint(save):
    """save는 수주 모델의 상태를 바꾸는 함수까지 이어 둔 사양서 저장 함수다."""
    blueprint = Blueprint("specifications", __name__)

    @blueprint.post("/specs")
    def save_sheet():
        require_change("specifications")
        try:
            data = read_json()
            if not isinstance(data, dict):
                raise TypeError
            with connect() as db:
                created = save(db, data)
        except Conflict as error:
            return fail(409, str(error))
        except psycopg.errors.UniqueViolation:
            return fail(409, "이미 저장된 내용입니다. 새로고침해 확인해 주세요.")
        except Invalid as error:
            return fail(400, str(error))
        except (KeyError, ValueError, TypeError, psycopg.IntegrityError, psycopg.DataError, OverflowError):
            abort(400)
        if created is None:
            return empty_response(204)
        return empty_response(201, Location=url_for("desk.index", _anchor=f"specs/{created}"))

    @blueprint.get("/spec-qr/<rest:number>")
    def qr(number):
        try:
            with connect() as db:
                image = service.qr(db, number)
        except psycopg.DataError:  # 번호에 NUL이 든 주소
            image = None
        if image is None:
            abort(404)
        return Response(image, mimetype="image/svg+xml")

    return blueprint
