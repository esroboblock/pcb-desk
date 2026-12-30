"""견적요청의 HTTP 경로. 모두 견적요청 변경 권한을 확인하고 업무 이력을 남긴다."""
from functools import partial

from flask import Blueprint

from backend.common.request import record, require_change, save

from . import service


def create_blueprint():
    web = Blueprint("quote_requests", __name__)

    def add(resource, action, **options):
        change = partial(save, partial(action, record=record), resource, "quotes", **options)
        web.add_url_rule("/" + resource, resource, change, methods=["POST"])

    add("quotes", service.register)
    add("quote-items", partial(service.update_item, authorize=require_change), duplicate="같은 제품과 사양의 품목이 이미 있습니다.")
    add("quote-review", service.review_item)
    add("quote-combos", service.save_combo)
    add("quote-memo", service.save_memo, target="quote")
    add("quote-status", service.set_canceled)
    return web
