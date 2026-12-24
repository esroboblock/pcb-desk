"""기존 제품 HTTP 경로. 공통 저장/오류/권한 정책은 조립자가 주입한다."""
from functools import partial
from flask import Blueprint


def create_blueprint(save, create, specs, size):
    web = Blueprint("products", __name__)
    actions = {"products": lambda db, data: create(db, data, data["customer_id"]),
               "product-specs": specs, "product-size": size}
    for resource, action in actions.items():
        change = partial(save, action, resource, "products", created=resource == "products")
        web.add_url_rule("/" + resource, resource, change, methods=["POST"])
    return web
