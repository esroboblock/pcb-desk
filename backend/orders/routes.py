"""수주의 HTTP 경로. 변경 권한을 확인하고 업무 이력을 남긴다."""
from functools import partial

from flask import Blueprint

from backend.common.request import record, require_change, save

from . import service


def create_blueprint():
    web = Blueprint("orders", __name__)

    def add(resource, action, area="orders", **options):
        change = partial(save, partial(action, record=record), resource, area, **options)
        web.add_url_rule("/" + resource, resource, change, methods=["POST"])

    # 제품 창에서 고치거나 새로 적은 제품은 수주와 함께 저장하므로 제품 변경 권한도 확인한다.
    add("orders", partial(service.create, authorize=require_change), created=True)
    add("order-models", partial(service.save, authorize=require_change))
    add("order-status", service.change_model)
    # 발주 모델의 분석은 제품 분석을 하는 사람이 한다.
    add("order-analysis", partial(service.analyze, authorize=require_change), "quotes")
    add("order-mails", service.link_mail, target="order", header="Mail-Version")
    add("order-memo", service.save_memo, target="order")
    add("order-contacts", service.change_contact, target="order")
    return web
