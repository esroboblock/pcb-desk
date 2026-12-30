"""사양서의 HTTP 경로. 삭제는 여러 업무가 함께 쓰는 records 경로가 서비스를 부른다."""
import psycopg
from flask import Blueprint, Response, abort, url_for

from backend.common.documents import Conflict, Invalid
from backend.common.request import connect, current_actor, read_json, require_change, record
from backend.common.responses import empty_response, fail, json_response

from . import holds, service


def create_blueprint(save, recall):
    """save와 recall은 수주 모델의 상태를 바꾸는 함수까지 이어 둔 사양서 저장과 회수 함수다."""
    blueprint = Blueprint("specifications", __name__)

    @blueprint.post("/specs/<int:sid>/cancel")
    def cancel(sid):
        def discard(db, data):
            if set(data) != {"version"}:
                raise ValueError
            service.cancel(db, sid, data["version"], record)
        change(discard)
        return empty_response(204)

    def change(action):
        """바꾸고 결과를 돌려준다. 거절하면 저장하지 않고 그 까닭을 보낸다."""
        require_change("specifications")
        try:
            data = read_json()
            if not isinstance(data, dict):
                raise TypeError
            with connect() as db:
                return action(db, data)
        except service.NumberTaken as error:
            abort(fail(409, str(error), sheet=error.sheet))
        except Conflict as error:
            abort(fail(409, str(error)))
        except psycopg.errors.UniqueViolation:
            abort(fail(409, "이미 저장된 내용입니다. 새로고침해 확인해 주세요."))
        except Invalid as error:
            abort(fail(400, str(error)))
        except (KeyError, ValueError, TypeError, psycopg.IntegrityError, psycopg.DataError, OverflowError):
            abort(400)

    @blueprint.post("/specs")
    def save_sheet():
        created = change(save)
        if created is None:
            return empty_response(204)
        return empty_response(201, Location=url_for("desk.index", _anchor=f"specs/{created}"))

    @blueprint.post("/spec-recall")
    def recall_sheet():
        change(recall)
        return empty_response(204)

    @blueprint.post("/spec-holds")
    def hold_models():
        return json_response(change(lambda db, data: holds.hold(db, data, current_actor())))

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
