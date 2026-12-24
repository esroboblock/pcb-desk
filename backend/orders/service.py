"""수주와 발주 모델의 데이터 소유자. 연결과 트랜잭션은 호출자가 소유하고 권한(authorize)과 이력(record)은 넘겨받는다."""
from datetime import date

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from backend.common import documents
from backend.common.documents import MAX_TEXT, Conflict, Invalid, next_number, read_memo, read_text
from backend.customers import service as customers
from backend.kits.service import check_single_size, item_array, kit_size
from backend.mail import service as mail
from backend.products import service as products
from backend.products.service import (ITEM_GONE, MAX_INTEGER, MODEL_FIELDS, item_type, model_edits, product_name, product_note,
                                      product_specs)

MODEL_ACTIONS = {"투입": "model_release", "취소": "model_cancel", "대기": "model_resume"}


def lock_order(db, oid):
    if type(oid) is not int:
        raise ValueError
    with db.cursor(row_factory=dict_row) as cursor:
        order = cursor.execute("SELECT * FROM sales_order WHERE id=%s FOR UPDATE", (oid,)).fetchone()
    if not order:
        raise Conflict("다른 화면에서 삭제한 수주입니다. 수주 목록을 확인해 주세요.")
    return order


def lock_current(db, oid, version):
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


def prepare_models(db, owner, oid, raws, *, authorize=None):
    """수주·모델 번호를 발급하기 전에 모든 줄의 제품 변경을 잠근 원본과 비교한다."""
    allow = authorize or (lambda area: None)
    if not isinstance(raws, list):
        raise ValueError
    models = [read_model(raw) for raw in raws]
    # 같은 제품을 고치는 다른 발주와 서로 기다리지 않도록 번호 순서로 잠근다.
    chosen = {model["product"] for model in models} - {None}
    with db.cursor(row_factory=dict_row) as cursor:
        current = {row["id"]: row for row in cursor.execute(
            f"SELECT id,{','.join(MODEL_FIELDS)} FROM product WHERE id=ANY(%s) AND customer_id=%s ORDER BY id FOR UPDATE",
            (list(chosen), owner))}
    if len(current) != len(chosen):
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
            allow("products")
        elif before is not None:
            changes = model_edits(current[pid], before, spec)
            if changes:
                allow("products")
                current[pid].update(changes)
                edits.setdefault(pid, {}).update(changes)
    return models, list(waiting.keys() - set(kept)), edits


def save_models(db, order, raws, *, authorize=None, record=None):
    """대기 모델만 교체한다. 투입하거나 취소한 모델은 그대로 둔다."""
    prepared = prepare_models(db, order["customer_id"], order["id"], raws, authorize=authorize)
    write_models(db, order, *prepared, authorize=authorize, record=record)


def write_models(db, order, models, removed, edits, *, authorize=None, record=None):
    oid, owner = order["id"], order["customer_id"]
    for mid, in db.execute("DELETE FROM order_model WHERE id=ANY(%s) RETURNING id", (removed,)):
        if record is not None:
            record(db, "sales_order", oid, "model_remove", related=mid)
    for pid, changes in edits.items():
        products.write_product_fields(db, pid, changes, record=record)
    for model in models:
        spec, pid = model["spec"], model["product"]
        if pid is None:
            pid = products.insert_product(db, owner, spec["name"], spec, spec["note"], copy=model["copy"], authorize=authorize, record=record)
        values = (pid, model["type"], Jsonb(spec), model["quantity"], model["due"])
        if model["id"] is None:
            mid, = db.execute("""INSERT INTO order_model(product_id,type,spec,quantity,due_date,order_id,estimate_id,revision)
                          VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                              (*values, oid, model["estimate"], model["revision"])).fetchone()
            if record is not None:
                record(db, "sales_order", oid, "model_add", related=mid)
        else:
            changed, = db.execute("""UPDATE order_model SET product_id=%s,type=%s,spec=%s,quantity=%s,due_date=%s
                                     WHERE id=%s RETURNING old.* IS DISTINCT FROM new.*""",
                                  (*values, model["id"])).fetchone()
            if changed and record is not None:
                record(db, "sales_order", oid, "model_edit", related=model["id"])
    if not db.execute("SELECT 1 FROM order_model WHERE order_id=%s", (oid,)).fetchone():
        raise Invalid("모델을 하나 이상 추가해 주세요.")
    # 번호는 모델을 처음 올릴 때 붙는다.
    db.execute("UPDATE sales_order SET number=%s,version=version+1 WHERE id=%s",
               (order["number"] or next_number(db, "order_counter", "SO-"), oid))


def save(db, data, *, authorize=None, record=None):
    """수주 화면에서 고친 모델을 저장한다."""
    save_models(db, lock_current(db, data["order"], data["version"]), data["models"], authorize=authorize, record=record)


def create(db, data, *, authorize=None, record=None):
    """발주 모델 추가 화면의 고객사, 업무 메모, 메일, 모델을 한 번에 저장한다."""
    customer, mails = data["customer"], data["mails"]
    if type(customer) is not int or not isinstance(mails, list):
        raise ValueError
    memo = read_memo(data["memo"])
    # 같은 메일을 견적요청으로 등록하거나 다른 발주에 올리는 요청과 차례를 지킨다.
    for mid in sorted({link["mail"] for link in mails}):
        mail.lock_mail(db, mid)
        used = db.execute("SELECT number FROM order_mail JOIN sales_order ON id=order_id WHERE mid=%s ORDER BY id", (mid,)).fetchone()
        if used:
            raise Conflict(f"이어 둔 메일로 이미 올린 발주({used[0] or '번호 없음'})가 있습니다. 그 발주에 모델을 추가하거나 "
                           "이 화면에서 메일을 뺀 뒤 올려 주세요.")
    if not customers.get_customer(db, customer, lock=True):
        raise Conflict("다른 화면에서 삭제한 고객사입니다. 새로고침해 확인해 주세요.")
    prepared = prepare_models(db, customer, None, data["models"], authorize=authorize)
    oid = db.execute("INSERT INTO sales_order(customer_id,memo) VALUES(%s,%s) RETURNING id", (customer, memo)).fetchone()[0]
    if record is not None:
        record(db, "sales_order", oid, "create")
    for link in mails:
        link_mail(db, {"order": oid, "action": "link", "mail": link["mail"], "note": link["note"]}, record=record)
    write_models(db, {"id": oid, "customer_id": customer, "number": None}, *prepared, authorize=authorize, record=record)
    return oid


def change_model(db, data, *, record=None):
    """모델을 대기에서 투입이나 취소로 바꾸거나 대기로 되돌린다."""
    mid, status = data["model"], data["status"]
    if type(mid) is not int or status not in MODEL_ACTIONS:
        raise ValueError
    found = db.execute("SELECT order_id FROM order_model WHERE id=%s", (mid,)).fetchone()
    if not found:
        raise Conflict("다른 화면에서 삭제한 모델입니다. 새로고침해 확인해 주세요.")
    lock_current(db, found[0], data["version"])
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
    if record is not None:
        record(db, "sales_order", found[0], MODEL_ACTIONS[status], related=mid)


def lock_models(db, models):
    """사양서에 넣거나 뺄 모델의 수주를 번호 순서로 잠근다. 수주 화면의 상태 변경처럼 version을 올린다."""
    orders = [row[0] for row in db.execute("""SELECT id FROM sales_order WHERE id IN (SELECT order_id FROM order_model WHERE id=ANY(%s))
                                              ORDER BY id FOR UPDATE""", (list(models),))]
    db.execute("UPDATE sales_order SET version=version+1 WHERE id=ANY(%s)", (orders,))


def move_models(db, models, status, sid, *, record=None):
    """사양서에 넣은 모델은 투입, 뺀 모델은 대기로 바꾼다. 수주는 lock_models로 먼저 잠근다."""
    moved = db.execute("UPDATE order_model SET status=%s,sheet_id=%s WHERE id=ANY(%s) RETURNING order_id,id", (status, sid, list(models))).fetchall()
    if record is not None:
        for oid, mid in sorted(moved):
            record(db, "sales_order", oid, MODEL_ACTIONS[status], related=mid)


def save_memo(db, data, *, record=None):
    documents.save_memo(db, "sales_order", data["order"], data, lock=lock_order, record=record)


def link_mail(db, data, *, record=None):
    return mail.link_mail(db, "sales_order", data["order"], data, lock=lock_order, record=record)


def catalog(db):
    """화면이 처음에 읽는 수주와 모델, 이어 둔 메일. 바깥에서 dict_row를 정한다."""
    return {
        "orders": db.execute("SELECT id,customer_id,number,memo,version,created FROM sales_order ORDER BY id DESC").fetchall(),
        "order_models": db.execute("SELECT * FROM order_model ORDER BY id").fetchall(),
        "order_mails": db.execute("SELECT *, xmin::text AS version FROM order_mail ORDER BY order_id,linked,mid").fetchall(),
    }


def deletion_info(db, oid, *, lock=False):
    """이 수주를 지우지 못하게 하는 사양서와 함께 지우는 모델의 수, 투입한 모델이 있으면 막는 까닭이다. 없는 수주면 None."""
    if not db.execute(f"SELECT 1 FROM sales_order WHERE id=%s{' FOR UPDATE' if lock else ''}", (oid,)).fetchone():
        return None
    links = [{"kind": "specs", "id": sid} for sid, in db.execute(
        "SELECT DISTINCT sheet_id FROM order_model WHERE order_id=%s AND sheet_id IS NOT NULL ORDER BY 1", (oid,))]
    info = {"links": links, "count": db.execute("SELECT count(*) FROM order_model WHERE order_id=%s", (oid,)).fetchone()[0]}
    if db.execute("SELECT 1 FROM order_model WHERE order_id=%s AND status='투입'", (oid,)).fetchone():
        info["blocked"] = "투입한 모델이 있는 수주는 삭제할 수 없습니다. 대기로 되돌린 뒤 삭제해 주세요."
    return info


def remove(db, oid):
    db.execute("DELETE FROM order_model WHERE order_id=%s", (oid,))
    db.execute("DELETE FROM sales_order_item WHERE order_id=%s", (oid,))
    db.execute("DELETE FROM sales_order WHERE id=%s", (oid,))


def delete_order(db, oid, count, *, record=None):
    return documents.delete_document(db, "sales_order", oid, count, inspect=deletion_info, remove=remove, record=record)
