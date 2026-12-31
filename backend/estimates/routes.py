"""견적서의 HTTP 경로. 저장은 견적서 변경 권한을 확인하고 업무 이력을 남긴다. 조회는 로그인한 사용자 모두가 쓴다."""
import re
from functools import partial

from flask import Blueprint, request

from backend.common.documents import Conflict, Invalid
from backend.common.request import connect, current_actor, record, require_change, require_quote_identity, save
from backend.common.responses import fail, json_response

from . import service


def create_blueprint():
    web = Blueprint("estimates", __name__)

    def add(resource, action, area="estimates", **options):
        def write(db, data):
            if resource == "estimate-sheet" and set(data) - {"estimate", "version", "head", "rows", "return_rows", "extensions"}:
                raise ValueError
            require_quote_identity()
            return action(db, data, record=record)

        change = partial(save, write, resource, area, **options)
        web.add_url_rule("/" + resource, resource, change, methods=["POST"])

    def create(db, data):
        if "quote" in data:
            require_change("quotes")
            if set(data) - {"quote", "version", "default_items"}:
                raise ValueError
        else:
            require_change("estimates")
            if "copy" in data:
                require_quote_identity()
        return service.create(db, data, record=record, authorize=require_change)

    web.add_url_rule("/estimates", "estimates", partial(save, create, "quote", None, created=True), methods=["POST"])
    add("estimate-sheet", service.save_sheet)
    def change_status(db, data, *, record):
        return service.change_status(db, data, record=record, actor=current_actor().actor_id)

    add("estimate-status", change_status)

    def link_mail(db, data, *, record):
        # 접수와 분석을 맡은 사람도 추가 자료를 잇는다. 둘 가운데 하나면 된다.
        if "quotes" not in current_actor().permissions:
            require_change("estimates")
        return service.link_mail(db, data, record=record)

    def correct_party(db, data, *, record):
        # 접수한 사람도 견적에 적힌 담당자를 바로잡는다. 둘 가운데 하나면 된다.
        if "quotes" not in current_actor().permissions:
            require_change("estimates")
        return service.correct_party(db, data, record=record)

    add("quote-party", correct_party, None, target="quote")
    add("estimate-mails", link_mail, None, target="estimate", header="Mail-Version")
    add("prices", service.save_prices)
    web.get("/estimate-rows/<id18:eid>/<id18:pid>")(product)
    web.get("/estimate-rows/<id18:eid>/orders/<id18:mid>")(order_model)
    web.get("/estimate-models/<id18:eid>")(models)
    return web


def product(eid, pid):
    return row(service.product_row, eid, pid, "이 고객사에 등록된 제품이 아닙니다. 새로고침해 확인해 주세요.")


def order_model(eid, mid):
    return row(service.order_model_row, eid, mid, "이 고객사의 수주에 없거나 취소한 모델입니다. 새로고침해 확인해 주세요.")


def row(find, eid, target, missing):
    """제품이나 수주 모델을 견적서의 한 줄로 바꿔 돌려준다."""
    try:
        with connect() as db:
            return json_response(find(db, eid, target), charset=True)
    except Invalid as error:
        return fail(400, str(error))
    except Conflict as error:
        return fail(409, str(error))
    except LookupError:
        return fail(404, missing)


def models(eid):
    """revision이 없으면 어느 리비전인지 서버가 고른다."""
    revision = request.args.get("revision")
    if revision is not None and not re.fullmatch("[1-9][0-9]{0,8}", revision):
        return fail(400, "리비전 번호를 확인해 주세요.")
    try:
        with connect() as db:
            return json_response(service.models(db, eid, revision and int(revision)), charset=True)
    except LookupError:
        return fail(404, "다른 화면에서 삭제한 견적서입니다. 새로고침해 확인해 주세요.")
    except Conflict as error:
        return fail(409, str(error))
