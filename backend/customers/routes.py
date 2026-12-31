"""고객사의 HTTP 경로. 고객사 변경 권한을 확인하고 업무 이력을 남긴다."""
from functools import partial

from flask import Blueprint

from backend.common.request import record, save

from . import service


def create_blueprint():
    web = Blueprint("customers", __name__)
    change = partial(save, partial(service.change_contact, record=record), "customer-contacts", "customers", header="Contact-Id")
    web.add_url_rule("/customer-contacts", "customer-contacts", change, methods=["POST"])
    add = partial(save, partial(service.add_customer, record=record), "customers", "customers", created=True)
    web.add_url_rule("/customers", "customers", add, methods=["POST"])
    rename = partial(save, partial(service.rename_customer, record=record), "customer-names", "customers",
                     duplicate="이미 있는 고객사입니다. 새로고침해 확인해 주세요.")
    web.add_url_rule("/customer-names", "customer-names", rename, methods=["POST"])
    state = partial(save, partial(service.change_active, record=record), "customer-states", "customers")
    web.add_url_rule("/customer-states", "customer-states", state, methods=["POST"])
    return web
