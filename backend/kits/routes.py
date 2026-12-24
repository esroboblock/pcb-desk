"""KIT 및 요청 조합의 기존 HTTP 계약. 공통 저장 어댑터를 주입받는다."""
from functools import partial
from flask import Blueprint


def create_blueprint(save, kit, combo):
    web = Blueprint("kits", __name__)
    for resource, action, area in [("kits", kit, "products"), ("quote-combos", combo, "quotes")]:
        change = partial(save, action, resource, area, created=resource == "kits")
        web.add_url_rule("/" + resource, resource, change, methods=["POST"])
    return web
