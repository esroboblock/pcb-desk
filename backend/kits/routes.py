"""KIT의 기존 HTTP 계약. 공통 저장 어댑터를 주입받는다."""
from functools import partial
from flask import Blueprint


def create_blueprint(save, kit):
    web = Blueprint("kits", __name__)
    web.add_url_rule("/kits", "kits", partial(save, kit, "kits", "products", created=True), methods=["POST"])
    return web
