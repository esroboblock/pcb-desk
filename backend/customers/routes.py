"""고객사의 HTTP 경로. 고객사 변경 권한을 확인하고 업무 이력을 남긴다."""
from functools import partial

from flask import Blueprint

from backend.common.request import record, save

from . import service


def create_blueprint():
    web = Blueprint("customers", __name__)
    change = partial(save, partial(service.change_contact, record=record), "customer-contacts", "customers")
    web.add_url_rule("/customer-contacts", "customer-contacts", change, methods=["POST"])
    return web
