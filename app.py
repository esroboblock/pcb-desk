import argparse
import json
import os
import re
from functools import partial
from html import escape
from pathlib import Path

import psycopg
from flask import Blueprint, Response, abort, current_app, request
from psycopg.rows import dict_row
from werkzeug.serving import WSGIRequestHandler, run_simple

import history
import identity
import mail_sync
import virtual_mail
from mail_store import PostgresMailbox
from backend import EstimateId, create_application, history_failure
from backend.common.documents import Conflict, Invalid
from backend.common.request import connect, record, require_change, save
from backend.common.responses import empty_response, fail, json_response
from backend.common.serialization import json_date
from backend.customers import service as customers
from backend.estimates import service as estimates
from backend.estimates.routes import create_blueprint as estimate_routes
from backend.estimates.service import STATUS as ESTIMATE_STATUS, LATEST_REVISION, insert_line, order_model_row, product_row
from backend.estimates.service import models as estimate_models
from backend.products import service as products
from backend.kits import service as kits
from backend.mail import routes as mail_routes, service as mail
from backend.mail.routes import MAILBOX_PATH
from backend.orders import service as orders
from backend.orders.routes import create_blueprint as order_routes
from backend.orders.service import lock_current as lock_current_order, lock_order
from backend.products.service import BASIC_SPECS, DETAIL_SPECS, PRODUCT_SPECS, ITEM_TYPES, dimensions, product_specs
from backend.kits.service import parts, kit_snapshot, validate_grid
from backend.products.routes import create_blueprint as product_routes
from backend.kits.routes import create_blueprint as kit_routes
from backend.quote_requests import service as quote_requests
from backend.quote_requests.routes import create_blueprint as quote_request_routes
from backend.processes import routes as process_routes, service as processes
from backend.specifications import routes as specification_routes, service as specifications
from database import check_database

root = Path(__file__).resolve().parent


# 공개 Python 경로 호환. 구현은 담당 서비스 한 곳에만 둔다.
def insert_product(db, owner, name, specs, note, code=None, *, copy=False):
    return products.insert_product(db, owner, name, specs, note, code, copy=copy,
                                   authorize=require_change, record=record)


def create_product(db, data, owner, code=None):
    return kits.create_product(db, data, owner, code, authorize=require_change, record=record)


def write_product_fields(db, pid, values, action="edit"):
    return products.write_product_fields(db, pid, values, action, record=record)


def update_specs(db, data):
    return products.update_specs(db, data, record=record)


def save_size(db, data):
    return products.save_size(db, data, record=record)


def save_kit(db, data):
    return kits.save_kit(db, data, record=record)


def save_combo(db, data):
    return quote_requests.save_combo(db, data, record=record)


def create_quote(db, mid, customer_id):
    return quote_requests.receive(db, mid, customer_id, record=record)


def register_quote(db, data):
    return quote_requests.register(db, data, record=record)


def update_item(db, data):
    return quote_requests.update_item(db, data, authorize=require_change, record=record)


def set_canceled(db, data):
    return quote_requests.set_canceled(db, data, record=record)


def save_memo(db, data):
    """견적요청이나 수주의 업무 메모를 저장한다."""
    if "order" in data:
        return orders.save_memo(db, data, record=record)
    return quote_requests.save_memo(db, data, record=record)


def create_estimate(db, data):
    return estimates.create(db, data, record=record)


def copy_estimate(db, eid):
    return estimates.copy(db, eid, record=record)


def insert_estimate(db, qid, document, customer=None, *, copied_from=None):
    return estimates.insert(db, qid, document, customer, copied_from=copied_from, record=record)


def save_sheet(db, data):
    return estimates.save_sheet(db, data, record=record)


def save_prices(db, data):
    return estimates.save_prices(db, data, record=record)


def change_status(db, data):
    return estimates.change_status(db, data, record=record)


def link_mail(db, data):
    """견적서나 수주에 메일을 잇거나 메모를 고치거나 뺀다."""
    if "order" in data:
        return orders.link_mail(db, data, record=record)
    return estimates.link_mail(db, data, record=record)


def create_order(db, data):
    return orders.create(db, data, authorize=require_change, record=record)


def save_models(db, order, raws):
    return orders.save_models(db, order, raws, authorize=require_change, record=record)


def change_model(db, data):
    return orders.change_model(db, data, record=record)


# 사양서에 넣고 뺄 때 수주를 잠그고 모델의 상태를 바꾸는 함수. 사양서는 수주를 부르지 않고 넘겨받는다.
move_models = partial(orders.move_models, record=record)


def save_spec(db, data):
    return specifications.save(db, data, lock_models=orders.lock_models, move_models=move_models, record=record)


# 주소의 종류마다 이력에 적는 종류, 영향 조회, 삭제다. 업무의 규칙은 각 서비스에 있다.
RECORDS = {
    "mail": ("mail", mail.deletion_info, mail.delete_mail),
    "customers": ("customer", customers.deletion_info, customers.delete_customer),
    "products": ("product", products.deletion_info, products.delete_product),
    "kits": ("kit", kits.deletion_info, kits.delete_kit),
    "quotes": ("quote", quote_requests.deletion_info, quote_requests.delete_quote),
    "estimates": ("estimate", estimates.deletion_info, estimates.delete_estimate),
    "orders": ("sales_order", orders.deletion_info, orders.delete_order),
    # 사양서를 지우면 넣은 모델이 수주 대기로 돌아간다.
    "specs": ("spec_sheet", specifications.deletion_info,
              partial(specifications.delete, lock_models=orders.lock_models, move_models=move_models)),
}


def deletion_info(db, kind, rid, *, lock=False):
    return RECORDS[kind][1](db, rid, lock=lock)


def delete_record(db, kind, rid, count):
    return RECORDS[kind][2](db, rid, count, record=record)


web = Blueprint("desk", __name__)


@web.after_request
def disable_cache(response):
    # Legacy deletion checks remain uncached even when they return an error.
    # Successful responses on every business blueprint use the app-wide policy.
    if request.endpoint == "desk.record_action":
        response.cache_control.no_store = True
    return response


@web.route("/records/<kind>/<string(minlength=0):raw_id>", methods=["GET", "DELETE"])
def record_action(kind, raw_id):
    if kind not in RECORDS:
        abort(404)
    try:
        rid = int(raw_id)
        with connect() as db:
            if request.method == "DELETE":
                require_change(history.AREAS[RECORDS[kind][0]])
                count = int(request.headers.get("X-Item-Count"))
                code, info = delete_record(db, kind, rid, count)
            else:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                info = deletion_info(db, kind, rid)
                code = 200 if info else 404
    except (TypeError, ValueError, OverflowError):
        abort(400)
    except psycopg.IntegrityError:
        abort(409)
    return json_response(info, code)


@web.get("/products")
def catalog():
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        db.row_factory = dict_row
        catalog = {
            "products": products.list_products(db),
            "items": quote_requests.list_items(db),
            "combos": kits.list_combos(db),
            "customers": customers.list_customers(db),
            **estimates.catalog(db),
            **orders.catalog(db),
            "specs": processes.with_places(db),
            "processes": [{"code": code, "name": name} for code, name in processes.PROCESSES.items()],
        }
        catalog["kits"] = kits.list_kits(db)
    return json_response(catalog, charset=True)


@web.get('/<any("mail.css","mail.js","related.js","search.js"):filename>')
def asset(filename):
    mime = "text/css" if filename.endswith(".css") else "text/javascript"
    return Response((root / filename).read_bytes(), mimetype=mime)


# Explicit allowlist: never expose the repository or the whole frontend tree.
FRONTEND_ASSETS = ("app.js", "common/api.js", "common/memo.js", "common/navigation.js", "common/common.css", "customers/view.js",
                   "products/view.js", "products/editor.js", "products/style.css",
                   "kits/view.js", "kits/style.css", "quote_requests/view.js", "estimates/view.js", "estimates/sheet.js", "estimates/style.css",
                   "orders/view.js", "orders/style.css",
                   "processes/view.js", "processes/style.css", "specifications/view.js", "specifications/style.css")


@web.get('/frontend/<path:filename>')
def frontend_asset(filename):
    if filename not in FRONTEND_ASSETS:
        abort(404)
    mime = "text/css" if filename.endswith(".css") else "text/javascript"
    return Response((root / "frontend" / filename).read_bytes(), mimetype=mime)


@web.get("/")
def index():
    return page("index.html")


@web.get("/guest")
def guest():
    if not current_app.config["MAIL_DEMO"]:
        abort(404)
    return page("guest.html")


def page(filename):
    config = current_app.config
    body = (root / filename).read_bytes()
    permissions = " ".join(sorted(identity.current_user().permissions))
    body = body.replace(b"<!--mail-settings-->", (
        f'<meta name="permissions" content="{permissions}">'
        f'<meta name="delivery" content="{config["MAIL_MODE"]}" data-address="{escape(config["MAIL_FROM"])}" '
        f'data-channel="{escape(config["CHANNEL_ID"] or "")}">'
    ).encode())
    if config["MAIL_DEMO"]:
        body = body.replace(b"<!--guest-link-->", '<a href="./guest">가상 고객</a>'.encode())
    return Response(body, mimetype="text/html")


class StartupError(RuntimeError):
    """WSGI 서버에 워커 기동 실패를 알린다."""


_UNSET = object()


def create_app(base_path="/", *, user_provider=_UNSET, candidate_provider=_UNSET):
    standalone = user_provider is _UNSET and candidate_provider is _UNSET
    if not standalone and not callable(user_provider):
        raise StartupError("현재 사용자 제공 함수가 필요합니다.")
    if candidate_provider is not _UNSET and not callable(candidate_provider):
        raise StartupError("담당자 후보 제공 함수를 확인하세요.")
    if not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]*", base_path):
        raise StartupError("기준 경로는 / 또는 /next/ 형식으로 지정하세요.")
    prefix = base_path.rstrip("/")
    try:
        check_database(allow_demo=not prefix)
    except SystemExit as error:
        raise StartupError(str(error)) from None
    mode = os.getenv("MAIL_MODE", "virtual")
    sender, deliver, channel = "", None, None
    if mode == "virtual":
        sender, deliver = virtual_mail.STAFF, virtual_mail.deliver
    elif mode == "external":
        try:
            sender = mail_sync.external_address(os.getenv("MAIL_FROM", ""))
            source, account = (os.getenv(k, "").strip() for k in ("MAIL_SOURCE", "MAIL_ACCOUNT"))
            if source and account:
                channel = (source, account)
                deliver = partial(mail_sync.enqueue, source=source, account=account, sender_address=sender)
        except ValueError:
            pass
    if not deliver:
        mode, sender = "off", ""
    config = dict(
        DATABASE_URL=os.environ["DATABASE_URL"],
        MAIL_MODE=mode,
        MAIL_FROM=sender,
        MAIL_DEMO=mode == "virtual" and os.environ.get("MAIL_DEMO") == "1",
        DELIVER=deliver,
        CHANNEL=channel,
        CHANNEL_ID=json.dumps([*channel, sender]) if channel else None,
        CANDIDATE_PROVIDER=None if candidate_provider is _UNSET else candidate_provider,
        PROVIDE_AUTOMATIC_OPTIONS=False,
    )
    app = create_application(config, base_path=base_path,
                             blueprints=[web, mail_routes.web, product_routes(save, create_product, update_specs, save_size),
                                         kit_routes(save, save_kit), quote_request_routes(), estimate_routes(), order_routes(),
                                         specification_routes.create_blueprint(save_spec), process_routes.blueprint],
                             user_provider=None if standalone else user_provider)

    return app


class StandaloneRequestHandler(WSGIRequestHandler):
    timeout = 15


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--base-path", default="/")
    args = parser.parse_args(argv)
    try:
        app = create_app(args.base_path)
    except StartupError as error:
        raise SystemExit(str(error)) from None
    run_simple(args.host, args.port, app, threaded=True, request_handler=StandaloneRequestHandler)


if __name__ == "__main__":
    main()
