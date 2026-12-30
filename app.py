"""앱을 만들고 실행한다. 업무의 규칙과 경로는 backend에 있다."""
import argparse
import json
import os
import re
from functools import partial

from werkzeug.serving import WSGIRequestHandler, run_simple

import mail_sync
import virtual_mail
from backend import create_application, desk
from backend.common.request import current_actor, record, require_change, save
from backend.customers.routes import create_blueprint as customer_routes
from backend.estimates import service as estimates
from backend.estimates.routes import create_blueprint as estimate_routes
from backend.kits import service as kits
from backend.kits.routes import create_blueprint as kit_routes
from backend.mail import routes as mail_routes
from backend.orders import service as orders
from backend.orders.routes import create_blueprint as order_routes
from backend.processes import routes as process_routes
from backend.products import service as products
from backend.products.routes import create_blueprint as product_routes
from backend.quote_requests import service as quote_requests
from backend.quote_requests.routes import create_blueprint as quote_request_routes
from backend.saved_filters import routes as saved_filter_routes
from backend.specifications import routes as specification_routes, service as specifications
from database import check_database

# 옛 이름. 검사와 samples.py가 app.이름으로 읽는다. 새 코드는 담당 모듈에서 바로 가져온다.
from backend.common.documents import Conflict, Invalid
from backend.common.request import connect
from backend.common.responses import empty_response, fail, json_response
from backend.common.serialization import json_date
from backend.desk import FRONTEND_ASSETS, RECORDS, delete_record, deletion_info
from backend.estimates.service import (LATEST_REVISION, STATUS as ESTIMATE_STATUS, insert_line, models as estimate_models,
                                       order_model_row, product_row)
from backend.kits.service import kit_snapshot, parts
from backend.mail.routes import MAILBOX_PATH
from backend.orders.service import lock_current as lock_current_order, lock_order
from backend.products.service import PRODUCT_SPECS, product_specs
from mail_store import PostgresMailbox


# 이력과 권한을 채워 담당 서비스를 부르는 옛 이름. 구현은 서비스 한 곳에만 있다.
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


def analyze_model(db, data):
    return orders.analyze(db, data, authorize=require_change, record=record)


# 사양서에 넣고 뺄 때 수주를 잠그고 모델의 상태를 바꾸는 함수. 사양서는 수주를 부르지 않고 넘겨받는다.
move_models = partial(orders.move_models, record=record)


def save_spec(db, data, make_number=specifications.spec_number):
    return specifications.save(db, data, lock_models=orders.lock_models, move_models=move_models, record=record, actor=current_actor(), make_number=make_number)


def issue_spec(db, sheet):
    """샘플 자료도 화면과 같은 순서로 초안을 발행한다."""
    version, = db.execute("SELECT version FROM spec_sheet WHERE id=%s", (sheet,)).fetchone()
    save_spec(db, dict(sheet=sheet, version=version, action="issue"))


def recall_spec(db, data):
    return specifications.recall(db, data, lock_models=orders.lock_models, move_models=move_models, record=record)


class StartupError(RuntimeError):
    """WSGI 서버에 워커 기동 실패를 알린다."""


_UNSET = object()


def create_app(base_path="/", *, user_provider=_UNSET, candidate_provider=_UNSET, connect=None, mail_extension=None,
               spec_number=None, workday=None, mail_domains=(), documents=None):
    """화면과 API를 만든다. connect는 요청마다 DB 연결을 여는 함수, mail_extension은 직원 메일 화면에 붙일 모듈의 주소,
    spec_number는 날짜와 그날의 순번으로 작지번호를 만드는 함수, workday는 날짜를 받아 근무일인지 알려 주는 함수,
    mail_domains는 메일 화면에 사내 주소로 보일 회사의 도메인이다."""
    standalone = user_provider is _UNSET and candidate_provider is _UNSET
    if not standalone and not callable(user_provider):
        raise StartupError("현재 사용자 제공 함수가 필요합니다.")
    if candidate_provider is not _UNSET and not callable(candidate_provider):
        raise StartupError("담당자 후보 제공 함수를 확인하세요.")
    if not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]*", base_path):
        raise StartupError("기준 경로는 / 또는 /next/ 형식으로 지정하세요.")
    if connect is not None and not callable(connect):
        raise StartupError("DB 연결 함수를 확인하세요.")
    if spec_number is not None and not callable(spec_number):
        raise StartupError("작지번호를 만드는 함수를 확인하세요.")
    if workday is not None and not callable(workday):
        raise StartupError("근무일을 알려 주는 함수를 확인하세요.")
    if not isinstance(mail_domains, (list, tuple)) or not all(
            isinstance(domain, str) and re.fullmatch(r"(?:[A-Za-z0-9-]+\.)+[A-Za-z0-9-]+", domain) for domain in mail_domains):
        raise StartupError("회사의 메일 도메인은 example.com 형식의 목록으로 지정하세요.")
    # 다른 서버의 코드를 불러오지 않도록 같은 서버의 주소만 받는다.
    if mail_extension is not None and not (isinstance(mail_extension, str) and re.fullmatch(r"\.?/(?!/)[!-~]+", mail_extension)
                                           and "\\" not in mail_extension):
        raise StartupError("메일 화면에 붙일 모듈은 ./ 또는 /로 시작하는 주소로 지정하세요.")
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
        CONNECT=connect,
        MAIL_EXTENSION=mail_extension,
        WORKDAY=workday,
        MAIL_DOMAINS=sorted({domain.lower() for domain in mail_domains}),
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
                             blueprints=[desk.web, mail_routes.web, saved_filter_routes.web, customer_routes(), product_routes(save, create_product, update_specs, save_size),
                                         kit_routes(save, save_kit), quote_request_routes(), estimate_routes(), order_routes(),
                                         specification_routes.create_blueprint(
                                             partial(save_spec, make_number=spec_number or specifications.spec_number), recall_spec), process_routes.blueprint],
                             user_provider=None if standalone else user_provider)

    from backend.common.publication import Registry
    app.config["DOCUMENTS"] = {kind: (documents or {}).get(kind, Registry()) for kind in ("estimate", "spec")}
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
