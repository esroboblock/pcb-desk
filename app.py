import argparse
import json
import os
import re
from datetime import date
from functools import partial, wraps
from html import escape
from pathlib import Path
from urllib.parse import quote

import psycopg
from flask import Blueprint, Response, abort, current_app, request
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from werkzeug.serving import WSGIRequestHandler, run_simple

import history
import identity
import preview
import mail_sync
import virtual_mail
from mail_store import Mailbox, PostgresMailbox, ReplyBlocked, RetryConflict, address, reply_allowed
from backend import EstimateId, create_application, history_failure
from backend.common import documents
from backend.common.documents import MAX_TEXT, Conflict, Invalid, next_number, read_memo, read_text
from backend.common.request import connect, read_json, record, require_change, save
from backend.common.responses import empty_response, fail, json_response
from backend.common.serialization import json_date
from backend.customers import service as customers
from backend.estimates import service as estimates
from backend.estimates.routes import create_blueprint as estimate_routes
from backend.estimates.service import STATUS as ESTIMATE_STATUS, LATEST_REVISION, insert_line, order_model_row, product_row
from backend.estimates.service import models as estimate_models
from backend.products import service as products
from backend.kits import service as kits
from backend.mail import service as mail
from backend.mail.service import lock_mail
from backend.products.service import (MAX_INTEGER, BASIC_SPECS, DETAIL_SPECS, PRODUCT_SPECS,
                                      ITEM_GONE, ITEM_TYPES, MODEL_FIELDS, dimensions, item_type,
                                      product_specs, product_name, product_note, model_edits)
from backend.kits.service import check_single_size, item_array, parts, kit_snapshot, validate_grid, kit_size
from backend.products.routes import create_blueprint as product_routes
from backend.kits.routes import create_blueprint as kit_routes
from backend.quote_requests import service as quote_requests
from backend.quote_requests.routes import create_blueprint as quote_request_routes
from backend.processes import routes as process_routes, service as processes
from backend.specifications import routes as specification_routes, service as specifications
from database import check_database

root = Path(__file__).resolve().parent
RECENT_REQUESTS = 25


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
        return documents.save_memo(db, "sales_order", data["order"], data, lock=lock_order, record=record)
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
        return mail.link_mail(db, "sales_order", data["order"], data, lock=lock_order, record=record)
    return estimates.link_mail(db, data, record=record)


def lock_order(db, oid):
    if type(oid) is not int:
        raise ValueError
    with db.cursor(row_factory=dict_row) as cursor:
        order = cursor.execute("SELECT * FROM sales_order WHERE id=%s FOR UPDATE", (oid,)).fetchone()
    if not order:
        raise Conflict("다른 화면에서 삭제한 수주입니다. 수주 목록을 확인해 주세요.")
    return order


def lock_current_order(db, oid, version):
    order = lock_order(db, oid)
    if order["version"] != version:
        raise Conflict("다른 화면에서 이 수주를 먼저 바꿨습니다. 새로고침해 확인해 주세요.")
    return order


def read_model(raw):
    """발주 모델 한 줄. 사양(spec)은 제품과 같은 이름의 값에 ARRAY와 KIT 크기를 더한 것이다."""
    values, kind, pid, due = raw["spec"], item_type(raw), raw["product"], raw["due_date"]
    estimate, revision = raw.get("estimate"), raw.get("revision")
    if not kind or any(n is not None and type(n) is not int for n in (raw.get("id"), pid, estimate, revision)):
        raise ValueError
    initial = raw.get("initial")
    if initial is not None and not isinstance(initial, dict):
        raise ValueError
    if type(raw.get("changed", False)) is not bool:
        raise ValueError
    if due is not None and date.fromisoformat(due).isoformat() != due:
        raise ValueError
    if pid and raw.get("id") is None and initial is None and raw.get("changed"):
        raise Invalid("처음 불러온 사양이 없습니다. 화면을 새로고침한 뒤 다시 수정해 주세요.")
    name = product_name(values)
    quantity = raw["quantity"]
    try:
        if type(quantity) is not int or not 1 <= quantity <= MAX_INTEGER:
            raise Invalid("수량을 1 이상의 정수로 적어 주세요.")
        spec = {"name": name, "note": product_note(values), **product_specs(values),
                **dict(zip(("array_none", "array_cols", "array_rows"), item_array(values))),
                **dict(zip(("kit_width", "kit_height"), kit_size(values)))}
    except Invalid as error:
        raise Invalid(f"‘{name}’ {error}") from None
    check_single_size(spec)
    return {"id": raw.get("id"), "product": pid, "type": kind, "spec": spec, "quantity": quantity, "due": due,
            "initial": initial, "copy": raw.get("copy") is True, "estimate": estimate, "revision": revision}


def prepare_models(db, owner, oid, raws):
    """수주·모델 번호를 발급하기 전에 모든 줄의 제품 변경을 잠근 원본과 비교한다."""
    if not isinstance(raws, list):
        raise ValueError
    models = [read_model(raw) for raw in raws]
    # 같은 제품을 고치는 다른 발주와 서로 기다리지 않도록 번호 순서로 잠근다.
    products = {model["product"] for model in models} - {None}
    with db.cursor(row_factory=dict_row) as cursor:
        current = {row["id"]: row for row in cursor.execute(
            f"SELECT id,{','.join(MODEL_FIELDS)} FROM product WHERE id=ANY(%s) AND customer_id=%s ORDER BY id FOR UPDATE",
            (list(products), owner))}
    if len(current) != len(products):
        raise Conflict(ITEM_GONE)
    estimates = {model["estimate"] for model in models} - {None}
    found = db.execute("""SELECT e.id FROM estimate e LEFT JOIN quote q ON q.id=e.quote_id
                          WHERE e.id=ANY(%s) AND coalesce(q.customer_id,e.customer_id)=%s ORDER BY 1 FOR KEY SHARE OF e""",
                       (list(estimates), owner)).fetchall()
    if len(found) != len(estimates):
        raise Conflict("다른 화면에서 삭제한 견적서의 모델이 있습니다. 새로고침해 확인해 주세요.")
    waiting = {mid: (pid, spec) for mid, pid, spec in db.execute(
        "SELECT id,product_id,spec FROM order_model WHERE order_id=%s AND status='대기'", (oid,))}
    kept = [model["id"] for model in models if model["id"] is not None]
    if len(set(kept)) != len(kept) or set(kept) - waiting.keys():
        raise ValueError
    edits = {}
    for model in models:
        spec, pid = model["spec"], model["product"]
        # 기존 줄은 잠근 발주의 사양, 새 줄은 화면에 처음 담은 사양이 비교 기준이다.
        before = model["initial"]
        if model["id"] is not None:
            old_pid, before = waiting[model["id"]]
            if old_pid != pid:
                raise ValueError
        if pid is None:
            require_change("products")
        elif before is not None:
            changes = model_edits(current[pid], before, spec)
            if changes:
                require_change("products")
                current[pid].update(changes)
                edits.setdefault(pid, {}).update(changes)
    return models, list(waiting.keys() - set(kept)), edits


def save_models(db, order, raws):
    """대기 모델만 교체한다. 투입하거나 취소한 모델은 그대로 둔다."""
    prepared = prepare_models(db, order["customer_id"], order["id"], raws)
    write_models(db, order, *prepared)


def write_models(db, order, models, removed, edits):
    oid, owner = order["id"], order["customer_id"]
    for mid, in db.execute("DELETE FROM order_model WHERE id=ANY(%s) RETURNING id", (removed,)):
        record(db, "sales_order", oid, "model_remove", related=mid)
    for pid, changes in edits.items():
        write_product_fields(db, pid, changes)
    for model in models:
        spec, pid = model["spec"], model["product"]
        if pid is None:
            pid = insert_product(db, owner, spec["name"], spec, spec["note"], copy=model["copy"])
        values = (pid, model["type"], Jsonb(spec), model["quantity"], model["due"])
        if model["id"] is None:
            mid, = db.execute("""INSERT INTO order_model(product_id,type,spec,quantity,due_date,order_id,estimate_id,revision)
                          VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                              (*values, oid, model["estimate"], model["revision"])).fetchone()
            record(db, "sales_order", oid, "model_add", related=mid)
        else:
            changed, = db.execute("""UPDATE order_model SET product_id=%s,type=%s,spec=%s,quantity=%s,due_date=%s
                                     WHERE id=%s RETURNING old.* IS DISTINCT FROM new.*""",
                                  (*values, model["id"])).fetchone()
            if changed:
                record(db, "sales_order", oid, "model_edit", related=model["id"])
    if not db.execute("SELECT 1 FROM order_model WHERE order_id=%s", (oid,)).fetchone():
        raise Invalid("모델을 하나 이상 추가해 주세요.")
    # 번호는 모델을 처음 올릴 때 붙는다.
    db.execute("UPDATE sales_order SET number=%s,version=version+1 WHERE id=%s",
               (order["number"] or next_number(db, "order_counter", "SO-"), oid))


def create_order(db, data):
    """발주 모델 추가 화면의 고객사, 업무 메모, 메일, 모델을 한 번에 저장한다."""
    customer, mails = data["customer"], data["mails"]
    if type(customer) is not int or not isinstance(mails, list):
        raise ValueError
    memo = read_memo(data["memo"])
    # 같은 메일을 견적요청으로 등록하거나 다른 발주에 올리는 요청과 차례를 지킨다.
    for mid in sorted({link["mail"] for link in mails}):
        lock_mail(db, mid)
        used = db.execute("SELECT number FROM order_mail JOIN sales_order ON id=order_id WHERE mid=%s ORDER BY id", (mid,)).fetchone()
        if used:
            raise Conflict(f"이어 둔 메일로 이미 올린 발주({used[0] or '번호 없음'})가 있습니다. 그 발주에 모델을 추가하거나 "
                           "이 화면에서 메일을 뺀 뒤 올려 주세요.")
    if not customers.get_customer(db, customer, lock=True):
        raise Conflict("다른 화면에서 삭제한 고객사입니다. 새로고침해 확인해 주세요.")
    prepared = prepare_models(db, customer, None, data["models"])
    oid = db.execute("INSERT INTO sales_order(customer_id,memo) VALUES(%s,%s) RETURNING id", (customer, memo)).fetchone()[0]
    record(db, "sales_order", oid, "create")
    for link in mails:
        link_mail(db, {"order": oid, "action": "link", "mail": link["mail"], "note": link["note"]})
    write_models(db, {"id": oid, "customer_id": customer, "number": None}, *prepared)
    return oid


MODEL_ACTIONS = {"투입": "model_release", "취소": "model_cancel", "대기": "model_resume"}


def change_model(db, data):
    """모델을 대기에서 투입이나 취소로 바꾸거나 대기로 되돌린다."""
    mid, status = data["model"], data["status"]
    if type(mid) is not int or status not in MODEL_ACTIONS:
        raise ValueError
    found = db.execute("SELECT order_id FROM order_model WHERE id=%s", (mid,)).fetchone()
    if not found:
        raise Conflict("다른 화면에서 삭제한 모델입니다. 새로고침해 확인해 주세요.")
    lock_current_order(db, found[0], data["version"])
    before, quantity, used = db.execute("""SELECT status,quantity,(SELECT number FROM spec_sheet WHERE id=sheet_id)
                                           FROM order_model WHERE id=%s""", (mid,)).fetchone()
    if before == status or "대기" not in (before, status):
        raise Conflict("이미 바뀐 모델입니다. 새로고침해 확인해 주세요.")
    if used:
        raise Conflict(f"사양서 {used}에 들어 있는 모델입니다. 사양서 {used}에서 빼 주세요.")
    reason = read_text(data["reason"], MAX_TEXT, "취소 사유는") if status == "취소" else ""
    if status == "취소" and not reason:
        raise Invalid("취소 사유를 적어 주세요.")
    if status == "투입" and quantity is None:
        raise Invalid("수량을 적고 저장한 뒤 투입해 주세요.")
    db.execute("UPDATE order_model SET status=%s,cancel_reason=%s WHERE id=%s", (status, reason, mid))
    db.execute("UPDATE sales_order SET version=version+1 WHERE id=%s", (found[0],))
    record(db, "sales_order", found[0], MODEL_ACTIONS[status], related=mid)


def lock_model_orders(db, models):
    """사양서에 넣거나 뺄 모델의 수주를 번호 순서로 잠근다. 수주 화면의 상태 변경처럼 version을 올린다."""
    orders = [row[0] for row in db.execute("""SELECT id FROM sales_order WHERE id IN (SELECT order_id FROM order_model WHERE id=ANY(%s))
                                              ORDER BY id FOR UPDATE""", (list(models),))]
    db.execute("UPDATE sales_order SET version=version+1 WHERE id=ANY(%s)", (orders,))


def move_models(db, models, status, sid):
    moved = db.execute("UPDATE order_model SET status=%s,sheet_id=%s WHERE id=ANY(%s) RETURNING order_id,id", (status, sid, list(models))).fetchall()
    for oid, mid in sorted(moved):
        record(db, "sales_order", oid, MODEL_ACTIONS[status], related=mid)


def save_spec(db, data):
    return specifications.save(db, data, lock_models=lock_model_orders, move_models=move_models, record=record)


# 상세 화면별 직접 참조와 함께 삭제되는 구성 행을 구분한다.
RECORDS = {
    "mail": ("mail", None, [
        ("quotes", "SELECT id FROM quote WHERE mid=%s"),
        ("estimates", "SELECT estimate_id FROM estimate_mail WHERE mid=%s ORDER BY 1"),
        ("orders", "SELECT order_id FROM order_mail WHERE mid=%s ORDER BY 1"),
        ("sent", """SELECT r.id FROM mail m JOIN mail r ON r.reply_to=m.id
                    WHERE m.id=%s AND m.source='legacy'""")]),
    "customers": ("customer", None, []),  # 처리와 관계 검사는 customers 서비스가 소유한다.
    "products": ("product", None, []),
    "kits": ("kit", None, []),
    "quotes": ("quote", None, []),
    "estimates": ("estimate", None, []),
    "orders": ("sales_order", ("order_model", "order_id"), [
        ("specs", "SELECT DISTINCT sheet_id FROM order_model WHERE order_id=%s AND sheet_id IS NOT NULL ORDER BY 1")]),
    "specs": ("spec_sheet", None, []),  # 삭제는 사양서 서비스가 맡는다.
}


def deletion_info(db, kind, rid, *, lock=False):
    if kind == "customers":
        return customers.deletion_info(db, rid, lock=lock)
    if kind in ("products", "kits"):
        return (products if kind == "products" else kits).deletion_info(db, rid, lock=lock)
    if kind == "quotes":
        return quote_requests.deletion_info(db, rid, lock=lock)
    if kind == "estimates":
        return estimates.deletion_info(db, rid, lock=lock)
    if kind == "specs":
        return specifications.deletion_info(db, rid, lock=lock)
    table, child, checks = RECORDS[kind]
    clause = " FOR UPDATE" if lock else ""
    if not db.execute(f"SELECT 1 FROM {table} WHERE id=%s{clause}", (rid,)).fetchone():
        return None
    if kind == "mail" and not db.execute(
        "SELECT 1 FROM mailbox_entry WHERE mailbox='staff' AND NOT sent AND mid=%s", (rid,)
    ).fetchone():
        return None
    links = [{"kind": target, "id": row[0]} for target, sql in checks
             for row in db.execute(sql, (rid,) * sql.count("%s"))]
    count = 0
    if child:
        child_table, key = child
        count = db.execute(f"SELECT count(*) FROM {child_table} WHERE {key}=%s", (rid,)).fetchone()[0]
    info = {"links": links, "count": count}
    if kind == "orders" and db.execute("SELECT 1 FROM order_model WHERE order_id=%s AND status='투입'", (rid,)).fetchone():
        info["blocked"] = "투입한 모델이 있는 수주는 삭제할 수 없습니다. 대기로 되돌린 뒤 삭제해 주세요."
    return info


def delete_record(db, kind, rid, count):
    if kind == "customers":
        return customers.delete_customer(db, rid, count, record=record)
    if kind == "products":
        return products.delete_product(db, rid, count, record=record)
    if kind == "kits":
        return kits.delete_kit(db, rid, count, record=record)
    if kind == "quotes":
        return quote_requests.delete_quote(db, rid, count, record=record)
    if kind == "estimates":
        return estimates.delete_estimate(db, rid, count, record=record)
    if kind == "specs":
        return specifications.delete(db, rid, count, lock_models=lock_model_orders, move_models=move_models, record=record)
    with db.transaction():
        info = deletion_info(db, kind, rid, lock=True)
        if info is None:
            return 404, {}
        if info["links"] or info.get("blocked") or info["count"] != count:
            return 409, info
        table, child, _ = RECORDS[kind]
        if kind == "mail" and db.execute(
            """SELECT 1 FROM mail WHERE id=%s AND
               (source!='legacy' OR EXISTS(SELECT 1 FROM mail_dispatch WHERE parent=mail.id))""", (rid,)
        ).fetchone():
            db.execute("DELETE FROM mailbox_entry WHERE mailbox='staff' AND mid=%s", (rid,))
            record(db, table, rid, "delete")
            return 200, {}
        if child:
            child_table, key = child
            db.execute(f"DELETE FROM {child_table} WHERE {key}=%s", (rid,))
        if kind == "orders":
            db.execute("DELETE FROM sales_order_item WHERE order_id=%s", (rid,))
        db.execute(f"DELETE FROM {table} WHERE id=%s", (rid,))
        record(db, table, rid, "delete")
        return 200, {}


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


def mailbox(view):
    @wraps(view)
    def handle(box, **params):
        config = current_app.config
        if box != "staff" and not config["MAIL_DEMO"]:
            abort(404)
        try:
            if box != "staff":
                box = address(box).lower()
                if box == virtual_mail.STAFF:
                    raise ValueError
            with connect() as db:
                service: Mailbox = PostgresMailbox(db, box, config["DELIVER"])
                result = view(db, box, service, **params)
                return result if isinstance(result, Response) else json_response(result)
        except preview.Refused as error:
            return fail(403, str(error))
        except PermissionError:
            return fail(403, "이 요청과 발신 원본을 연결할 수 없습니다.")
        except ReplyBlocked:
            return fail(403, "현재 발송 방식이나 계정으로 이 메일에 답장할 수 없습니다.")
        except mail_sync.LinkConflict as error:
            return fail(409, str(error))
        except RetryConflict:
            if config["CHANNEL"]:
                return fail(409, "발송 요청이 이미 저장되었거나 상태가 바뀌었습니다. 보낸 메일을 확인하세요.")
            return fail(409, "이전 내용은 이미 발송됐습니다. 변경한 내용을 별도 메일로 보내려면 새 메일로 발송을 누르세요.")
        except OverflowError:
            return fail(413, "첨부 합계 10 MiB 또는 요청 15 MiB를 초과했습니다.")
        except (KeyError, TypeError, ValueError, AttributeError, psycopg.DataError):
            return fail(400, "이름과 주소, 제목, 첨부파일을 확인하세요.")
        except LookupError:
            abort(404)
        except psycopg.Error:
            return fail(500, "메일을 저장하거나 불러오지 못했습니다.")
    return handle


# 빈 주소도 mailbox에서 가상 고객 사용 여부를 먼저 확인한 뒤 검증한다.
MAILBOX_PATH = "/messages/<string(minlength=0):box>"


@web.get(MAILBOX_PATH + "/<string(minlength=0):mid>/<string(minlength=0):fid>")
@web.get(MAILBOX_PATH + "/<string(minlength=0):mid>/<string(minlength=0):fid>/view", defaults={"inline": True})
@mailbox
def mail_file(db, box, service, mid, fid, inline=False):
    file = service.attachment(int(mid), int(fid))
    # 내려받기는 종류를 밝히지 않고, 미리 보기는 서버가 정한 종류로만 보낸다.
    if inline:
        way, (mime, body) = "inline", preview.view(file["filename"], file["content"])
    else:
        preview.check(file["filename"])
        way, mime, body = "attachment", "application/octet-stream", file["content"]
    response = Response(body, content_type=mime)
    response.headers["Content-Disposition"] = f"{way}; filename*=UTF-8''" + quote(file["filename"])
    response.headers["X-Content-Type-Options"] = "nosniff"
    if mime != "application/pdf":  # 브라우저의 PDF 보기는 이 제한 안에서 열리지 않는다.
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


@web.get(MAILBOX_PATH)
@mailbox
def mail_list(db, box, service):
    return service.messages()


@web.get(MAILBOX_PATH + "/bodies")
@mailbox
def mail_bodies(db, box, service):
    return service.bodies()


@web.post(MAILBOX_PATH + "/<int:mid>")
@mailbox
def mail_detail(db, box, service, mid):
    config = current_app.config
    result = service.detail(mid)
    result["can_reply"] = "mail" in identity.current_user().permissions and config["DELIVER"] is not None and reply_allowed(
        result["source"], result["provider"], result["account"], config["CHANNEL"]
    )
    return result


@web.get("/messages/staff/<any(progress,overview,requests,history):section>", defaults={"box": "staff"})
@mailbox
def mail_requests(db, box, service, section):
    config = current_app.config
    mail_sync.recover(db)
    if section == "progress":
        return mail_sync.progress(db, RECENT_REQUESTS)
    db.commit()
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    limit = None if section == "history" else RECENT_REQUESTS
    items = mail_sync.requests(db, limit=limit + 1 if limit else None)
    result = {"requests": items[:limit], "more_requests": limit is not None and len(items) > limit}
    can_send = "mail" in identity.current_user().permissions
    for item in result["requests"]:
        allowed = (item.pop("matching_parent") and item["requester"] == box and
                   item["sender_address"] == config["MAIL_FROM"] and not item["mid"] and
                   (item["source"], item["account"]) == config["CHANNEL"])
        item["can_retry"] = can_send and allowed and item["state"] == "failed" and not item["retry_blocked"]
        item["can_compare"] = item.pop("visible_parent") and allowed and item["state"] in ("success", "unknown")
        item["can_link"] = can_send and item["can_compare"]
    if section == "overview":
        result["messages"] = service.messages()
    return result


@web.post(MAILBOX_PATH)
@mailbox
def mail_send(db, box, service):
    config = current_app.config
    channel = config["CHANNEL"]
    if not config["DELIVER"]:
        return fail(503, "메일 발송 불가")
    if request.content_length is None:
        raise ValueError
    if request.content_length > 15 * 1024 * 1024:
        raise OverflowError
    draft = read_json()
    if "compare" in draft and any(key in draft for key in ("link", "retry", "reply_to")):
        raise ValueError
    if "compare" not in draft:
        require_change("mail")
    if draft.get("mode", "virtual") != config["MAIL_MODE"] or draft.get("channel") != config["CHANNEL_ID"]:
        return fail(400, "발송 설정이 변경되었습니다. 새로고침하세요.")
    if "link" in draft or "compare" in draft:
        if not channel or box != "staff":
            raise PermissionError
        compare = "compare" in draft
        return mail_sync.link_original(
            db, box, *channel, config["MAIL_FROM"],
            draft["compare" if compare else "link"], draft["attempt"], draft["mid"], compare=compare)
    if "retry" in draft and channel:
        return mail_sync.retry(db, *channel, config["MAIL_FROM"], draft["retry"], draft["attempt"])
    if "reply_to" in draft:
        return service.reply(draft["reply_to"], draft)
    return service.send(draft)


def edit_models(db, data):
    save_models(db, lock_current_order(db, data["order"], data["version"]), data["models"])


def add_change(area, resource, action, **options):
    """업무를 저장하는 POST 경로. options는 save가 응답과 대상 문서를 정하는 인자다."""
    web.add_url_rule("/" + resource, resource, partial(save, action, resource, area, **options), methods=["POST"])


add_change("orders", "orders", create_order, created=True)
add_change("orders", "order-models", edit_models)
add_change("orders", "order-status", change_model)
add_change("orders", "order-mails", link_mail, target="order", header="Mail-Version")
add_change("orders", "order-memo", save_memo, target="order")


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
            "orders": db.execute("SELECT id,customer_id,number,memo,version,created FROM sales_order ORDER BY id DESC").fetchall(),
            "order_models": db.execute("SELECT * FROM order_model ORDER BY id").fetchall(),
            "order_mails": db.execute("SELECT *, xmin::text AS version FROM order_mail ORDER BY order_id,linked,mid").fetchall(),
            "specs": processes.with_places(db),
            "processes": [{"code": code, "name": name} for code, name in processes.PROCESSES.items()],
        }
        catalog["kits"] = kits.list_kits(db)
    return json_response(catalog, charset=True)


@web.get("/data")
def data():
    with connect() as db:
        rows = PostgresMailbox(db, "staff").messages()
    return json_response([r for r in rows if not r["sent"]], charset=True)


@web.get('/<any("mail.css","mail.js","order.js","related.js","search.js"):filename>')
def asset(filename):
    mime = "text/css" if filename.endswith(".css") else "text/javascript"
    return Response((root / filename).read_bytes(), mimetype=mime)


# Explicit allowlist: never expose the repository or the whole frontend tree.
FRONTEND_ASSETS = ("app.js", "common/api.js", "common/navigation.js", "common/common.css", "customers/view.js",
                   "products/view.js", "products/editor.js", "products/style.css",
                   "kits/view.js", "kits/style.css", "quote_requests/view.js", "estimates/view.js", "estimates/sheet.js", "estimates/style.css",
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
                             blueprints=[web, product_routes(save, create_product, update_specs, save_size),
                                         kit_routes(save, save_kit), quote_request_routes(), estimate_routes(),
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
