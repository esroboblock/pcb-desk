"""개인 저장 필터의 조회와 저장. 소유자는 서버가 확인한 사용자이고 요청에 적힌 소유자는 보지 않는다."""
from functools import partial

from flask import Blueprint, abort

import identity
from backend.common.request import connect, save
from backend.common.responses import json_response

from . import service

web = Blueprint("saved_filters", __name__)


@web.get("/saved-filters/<target>")
def filters(target):
    if target not in service.TARGETS:
        abort(404)
    with connect() as db:
        return json_response(service.list_filters(db, identity.current_user().actor_id, target))


@web.post("/saved-filters")
def change_filter():
    # 자기만 쓰는 설정이라 업무를 바꾸는 권한을 보지 않고 업무 이력에도 남기지 않는다.
    return save(partial(service.change_filter, owner=identity.current_user().actor_id), "saved-filters", None, header="Saved-Filter",
                duplicate="같은 이름의 필터가 이미 있습니다. 다른 이름을 적어 주세요.")
