"""여러 업무를 함께 다루는 경로: 통합 조회, 기록 삭제, 화면 파일. 업무의 규칙은 각 서비스에 있다."""
from functools import partial
from html import escape
from pathlib import Path

import psycopg
from flask import Blueprint, Response, abort, current_app, request
from psycopg.rows import dict_row

import history
import identity
from backend.common.request import connect, record, require_change
from backend.common.responses import json_response
from backend.customers import service as customers
from backend.estimates import service as estimates
from backend.kits import service as kits
from backend.mail import service as mail
from backend.orders import service as orders
from backend.processes import service as processes
from backend.products import service as products
from backend.quote_requests import service as quote_requests
from backend.specifications import holds, service as specifications
from mail_store import works_version

ROOT = Path(__file__).resolve().parent.parent
web = Blueprint("desk", __name__)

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
              partial(specifications.delete, lock_models=orders.lock_models, move_models=partial(orders.move_models, record=record))),
}


def deletion_info(db, kind, rid, *, lock=False):
    return RECORDS[kind][1](db, rid, lock=lock)


def delete_record(db, kind, rid, count):
    return RECORDS[kind][2](db, rid, count, record=record)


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
            "contacts": customers.list_contacts(db),
            **estimates.catalog(db),
            **orders.catalog(db),
            "specs": processes.with_places(db),
            "holds": holds.current(db),
            "processes": [{"code": code, "name": name} for code, name in processes.PROCESSES.items()],
        }
        catalog["kits"] = kits.list_kits(db)
        catalog["works_version"] = works_version(db)
    return json_response(catalog, charset=True)


# Explicit allowlist: never expose the repository or the whole frontend tree.
FRONTEND_ASSETS = ("app.js", "records.js", "common/api.js", "common/cancel.js", "common/finder.js", "common/memo.js", "common/navigation.js", "common/page.js", "common/party.js", "common/search.js",
                   "common/tokens.css", "common/common.css", "common/search.css", "mail/view.js", "mail/linked.js", "mail/list.js", "mail/thread.js", "mail/works.js", "mail/conditions.js", "mail/filters.js", "mail/tags.js", "mail/contacts.js",
                   "mail/guest.js", "mail/style.css",
                   "customers/view.js", "products/view.js", "products/editor.js", "products/style.css",
                   "kits/view.js", "kits/style.css", "quote_requests/view.js", "quote_requests/analysis.js", "common/publication.js", "estimates/view.js", "estimates/sheet.js", "estimates/style.css",
                   "orders/view.js", "orders/style.css",
                   "processes/view.js", "processes/style.css", "specifications/view.js", "specifications/holds.js", "specifications/ledger.js", "specifications/style.css")


@web.get('/frontend/<path:filename>')
def frontend_asset(filename):
    if filename not in FRONTEND_ASSETS:
        abort(404)
    mime = "text/css" if filename.endswith(".css") else "text/javascript"
    return Response((ROOT / "frontend" / filename).read_bytes(), mimetype=mime)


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
    body = (ROOT / filename).read_bytes()
    permissions = " ".join(sorted(identity.current_user().permissions))
    # 붙인 모듈은 직원 화면에서만 쓴다.
    extension = config["MAIL_EXTENSION"] if filename == "index.html" else None
    body = body.replace(b"<!--mail-settings-->", (
        f'<meta name="permissions" content="{permissions}">'
        f'<meta name="delivery" content="{config["MAIL_MODE"]}" data-address="{escape(config["MAIL_FROM"])}" '
        f'data-channel="{escape(config["CHANNEL_ID"] or "")}">'
        + (f'<meta name="mail-extension" content="{escape(extension)}">' if extension else "")
    ).encode())
    if config["MAIL_DEMO"]:
        body = body.replace(b"<!--guest-link-->", '<a href="./guest">가상 고객</a>'.encode())
    return Response(body, mimetype="text/html")
