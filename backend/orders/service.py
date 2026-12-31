"""수주와 발주 모델의 데이터 소유자. 연결과 트랜잭션은 호출자가 소유하고 권한(authorize)과 이력(record)은 넘겨받는다."""
from datetime import date

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from backend.common import documents, quote_prices
from . import prices
from backend.common.documents import Conflict, Invalid, next_number, read_cancel_reason, read_memo
from backend.customers import party
from backend.customers import service as customers
from backend.kits.service import check_single_size, item_array, kit_size
from backend.mail import service as mail
from backend.products import service as products
from backend.products.service import (ITEM_GONE, MAX_INTEGER, MODEL_FIELDS, item_type, product_name, product_note,
                                      product_specs)
from mail_store import incoming_sender

MODEL_ACTIONS = {"투입": "model_release", "취소": "model_cancel", "대기": "model_resume"}
# '분석' 상태는 저장하지 않고 계산한다. analysis는 분석 대상이 아니면 빈 값, 분석 중이면 '분석', 마쳤으면 '완료'다.
STATUS = "CASE WHEN m.status='대기' AND m.analysis='분석' THEN '분석' ELSE m.status END AS status"
MODEL_GONE = "다른 화면에서 삭제한 모델입니다. 새로고침해 확인해 주세요."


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


def read_spec(values):
    """발주 모델의 사양(spec). 제품과 같은 이름의 값에 ARRAY와 KIT 크기를 더한 것이다."""
    name = product_name(values)
    try:
        spec = {"name": name, "note": product_note(values), **product_specs(values),
                **dict(zip(("array_none", "array_cols", "array_rows"), item_array(values))),
                **dict(zip(("kit_width", "kit_height"), kit_size(values)))}
    except Invalid as error:
        raise Invalid(f"‘{name}’ {error}") from None
    check_single_size(spec)
    return spec


def read_model(raw):
    """발주 모델 한 줄."""
    values, kind, pid, due = raw["spec"], item_type(raw), raw["product"], raw["due_date"]
    estimate, revision = raw.get("estimate"), raw.get("revision")
    iid, price_id = raw.get("quote_item_id"), raw.get("price_id")
    required = raw.get("analysis_required")
    if "analysis_required" in raw and type(required) is not bool:
        raise ValueError
    if not kind or any(n is not None and type(n) is not int for n in (raw.get("id"), pid, estimate, revision, iid, price_id)):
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
    if type(quantity) is not int or not 1 <= quantity <= MAX_INTEGER:
        raise Invalid(f"‘{name}’ 수량을 1 이상의 정수로 적어 주세요.")
    return {"id": raw.get("id"), "product": pid, "type": kind, "spec": read_spec(values), "quantity": quantity, "due": due,
            "quote_item_id": iid, "price_id": price_id, "analysis_required": required,
            "copy": raw.get("copy") is True, "estimate": estimate, "revision": revision}


def prepare_models(db, owner, oid, raws, *, authorize=None):
    """수주·모델 번호를 발급하기 전에 모든 줄의 제품 변경을 잠근 원본과 비교한다."""
    allow = authorize or (lambda area: None)
    if not isinstance(raws, list):
        raise ValueError
    models = [read_model(raw) for raw in raws]
    # 견적서의 저장, 완료와 같이 견적, 제품, 발주 모델의 차례로 잠근다. 차례가 다르면 서로를 기다리다 한쪽이 실패한다.
    # write_models가 견적의 단계를 바꿀 수 있으므로, 같은 견적의 발주끼리도 여기서 차례를 지키게 한다.
    estimates = {model["estimate"] for model in models} - {None}
    found = db.execute("""SELECT e.id,e.sheet IS NOT NULL,e.canceled FROM estimate e LEFT JOIN quote q ON q.id=e.quote_id
                          WHERE e.id=ANY(%s) AND coalesce(q.customer_id,e.customer_id)=%s ORDER BY 1 FOR NO KEY UPDATE OF e""",
                       (list(estimates), owner)).fetchall()
    if len(found) != len(estimates):
        raise Conflict("다른 화면에서 삭제한 견적서의 모델이 있습니다. 새로고침해 확인해 주세요.")
    # 한 주문에 두 번 고른 제품도 번호 순서로 한 번만 잠근다.
    chosen = {model["product"] for model in models} - {None}
    with db.cursor(row_factory=dict_row) as cursor:
        current = {row["id"] for row in cursor.execute(
            "SELECT id FROM product WHERE id=ANY(%s) AND customer_id=%s ORDER BY id FOR UPDATE",
            (list(chosen), owner))}
    if len(current) != len(chosen):
        raise Conflict(ITEM_GONE)
    with db.cursor(row_factory=dict_row) as cursor:
        waiting = {r["id"]: r for r in cursor.execute(
            "SELECT * FROM order_model WHERE order_id=%s AND status='대기' ORDER BY id FOR UPDATE", (oid,))}
    lines = quote_prices.load(db, estimates | {r["estimate_id"] for r in waiting.values() if r["estimate_id"]})
    indexed = {(eid, rev) for eid, rev, _, _ in lines}
    sheets = {eid for eid, sheet, _ in found if sheet}
    canceled = {eid for eid, _, stopped in found if stopped}
    kept = [model["id"] for model in models if model["id"] is not None]
    if len(set(kept)) != len(kept) or set(kept) - waiting.keys():
        raise ValueError
    for model in models:
        before = waiting.get(model["id"])
        if before and before["product_id"] != model["product"]:
            raise ValueError
        if model["product"] is None:
            allow("products")
        if not before and model["estimate"] in sheets and model["revision"] is None:
            raise Invalid("발행본을 선택해 주세요.")
        prices.bind(model, before, lines, indexed)
        if not before and model["estimate"] in canceled:
            raise Conflict("취소한 견적입니다. 새로고침해 확인해 주세요.")
        model["previous"] = before
    return models, list(waiting.keys() - set(kept))


def save_models(db, order, raws, *, authorize=None, record=None):
    """대기 모델만 교체한다. 투입하거나 취소한 모델은 그대로 둔다."""
    prepared = prepare_models(db, order["customer_id"], order["id"], raws, authorize=authorize)
    write_models(db, order, *prepared, authorize=authorize, record=record)


def write_models(db, order, models, removed, *, authorize=None, record=None):
    if db.execute("""SELECT 1 FROM spec_claim JOIN order_model ON model_id=id
                     WHERE order_id=%s AND model_id=ANY(%s)""", (order["id"], list(removed))).fetchone():
        raise Conflict("사양서 초안에서 모델을 먼저 빼 주세요.")
    oid, owner = order["id"], order["customer_id"]
    for mid, in db.execute("DELETE FROM order_model WHERE id=ANY(%s) RETURNING id", (removed,)):
        if record is not None:
            record(db, "sales_order", oid, "model_remove", related=mid)
    for model in models:
        spec, pid = model["spec"], model["product"]
        if pid is None:
            pid = products.insert_product(db, owner, spec["name"], spec, spec["note"], copy=model["copy"], authorize=authorize, record=record)
        values = (pid, model["type"], Jsonb(spec), model["quantity"], model["due"])
        analysis, source = prices.analysis(db, model, pid)
        evidence = Jsonb(source) if source else None
        if model["id"] is None:
            mid, = db.execute("""INSERT INTO order_model(product_id,type,spec,quantity,due_date,analysis,order_id,
                                 estimate_id,revision,quote_item_id,price_id,analysis_source)
                          VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                              (*values, analysis, oid, model["estimate"], model["revision"],
                               model["quote_item_id"], model["price_id"], evidence)).fetchone()
            # 발행본 표가 없던 키트 견적에서 발주를 받으면 기존 완료 상태를 유지한다.
            if model["estimate"] and model["revision"] is None:
                db.execute("""UPDATE quote SET stage='발행 완료',drafting=false,version=version+1
                              WHERE id=%s AND sheet IS NULL AND NOT canceled
                                AND stage IN ('견적 대기','작성 중')""", (model["estimate"],))
            if record is not None:
                record(db, "sales_order", oid, "model_add", related=mid)
        else:
            # 기존 분석 결과는 같은 제작 사양에만 유효하다. 수량·납기·이름·비고 변경은 제외한다.
            changed, = db.execute("""UPDATE order_model SET product_id=%s,type=%s,spec=%s,quantity=%s,due_date=%s,
                                         analysis=%s,analysis_source=%s
                                     WHERE id=%s RETURNING old.* IS DISTINCT FROM new.*""",
                                  (*values, analysis, evidence, model["id"])).fetchone()
            if changed and db.execute("SELECT 1 FROM spec_claim WHERE model_id=%s", (model["id"],)).fetchone():
                raise Conflict("사양서 초안에서 모델을 먼저 빼 주세요.")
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
    """발주 모델 추가 화면의 고객사, 업무 메모, 메일, 모델을 한 번에 저장한다.

    contact는 보낸 사람을 고객사의 담당자로 함께 저장하고 이을 메일이며 이은 메일 가운데 하나다. contact_id는 화면에서 고른 담당자다."""
    customer, mails, contact, person = data["customer"], data["mails"], data.get("contact"), data.get("contact_id")
    if type(customer) is not int or not isinstance(mails, list):
        raise ValueError
    if contact is not None and (person is not None or type(contact) is not int or contact not in [link["mail"] for link in mails]):
        raise ValueError
    memo = read_memo(data["memo"])
    # 같은 메일을 견적요청으로 등록하거나 다른 발주에 올리는 요청과 차례를 지킨다.
    for mid in sorted({link["mail"] for link in mails}):
        mail.lock_mail(db, mid)
        used = db.execute("SELECT number FROM order_mail JOIN sales_order ON id=order_id WHERE mid=%s ORDER BY id", (mid,)).fetchone()
        if used:
            raise Conflict(f"이어 둔 메일로 이미 올린 발주({used[0] or '번호 없음'})가 있습니다. 그 발주에 모델을 추가하거나 "
                           "이 화면에서 메일을 뺀 뒤 올려 주세요.")
    customers.open_customer(db, customer)
    if person is not None:
        customers.choose_contact(db, customer, person)
    prepared = prepare_models(db, customer, None, data["models"], authorize=authorize)
    oid = db.execute("INSERT INTO sales_order(customer_id,contact_id,memo,party) VALUES(%s,%s,%s,%s) RETURNING id",
                     (customer, person, memo, Jsonb(customers.party(db, customer, person)))).fetchone()[0]
    if record is not None:
        record(db, "sales_order", oid, "create")
    for link in mails:
        link_mail(db, {"order": oid, "action": "link", "mail": link["mail"], "note": link["note"]}, record=record)
    if contact is not None:
        name, address = incoming_sender(db, contact)
        customers.save_contact(db, customer, name, address, record=record)
        saved = customers.contact_at(db, customer, address)
        db.execute("UPDATE sales_order SET contact_id=%s,party=%s WHERE id=%s", (saved, Jsonb(customers.party(db, customer, saved)), oid))
    write_models(db, {"id": oid, "customer_id": customer, "number": None}, *prepared, authorize=authorize, record=record)
    return oid


def change_contact(db, data, *, record=None):
    """발주에 이은 담당자를 바꾸거나 뺀다(null). 발주에 적힌 담당자도 다시 적고, 이미 만든 견적서는 그대로다."""
    order, person = lock_current(db, data["order"], data["version"]), data["contact_id"]
    # 이은 뒤에 사용하지 않게 된 담당자도 그대로 두는 것은 거절하지 않는다.
    if type(person) in (int, type(None)) and person == order["contact_id"]:
        return
    if person is not None:
        customers.choose_contact(db, order["customer_id"], person)
    party.choose(db, "sales_order", order["id"], order["customer_id"], person)
    if record is not None:
        # 올릴 때 고른 담당자는 이력에 번호가 없으므로 빠지는 담당자도 남긴다. 이력에 남은 담당자는 지우지 않는다.
        if order["contact_id"] is not None:
            record(db, "sales_order", order["id"], "contact_release", related=order["contact_id"])
        record(db, "sales_order", order["id"], "contact", related=person)


def correct_party(db, data, *, record=None):
    """발주에 적힌 담당자 정보만 바로잡는다."""
    party.correct(db, "sales_order", lock_current(db, data["order"], data["version"])["id"], data, record=record)


def change_model(db, data, *, record=None):
    """모델을 대기에서 투입이나 취소로 바꾸거나 대기로 되돌린다."""
    mid, status = data["model"], data["status"]
    if type(mid) is not int or status not in MODEL_ACTIONS:
        raise ValueError
    found = db.execute("SELECT order_id FROM order_model WHERE id=%s", (mid,)).fetchone()
    if not found:
        raise Conflict(MODEL_GONE)
    lock_current(db, found[0], data["version"])
    if db.execute("SELECT 1 FROM spec_claim WHERE model_id=%s", (mid,)).fetchone():
        raise Conflict("사양서 초안에서 모델을 먼저 빼 주세요.")
    before, analysis, quantity, used = db.execute("""SELECT status,analysis,quantity,(SELECT number FROM spec_sheet WHERE id=sheet_id)
                                                     FROM order_model WHERE id=%s""", (mid,)).fetchone()
    if before == status or "대기" not in (before, status):
        raise Conflict("이미 바뀐 모델입니다. 새로고침해 확인해 주세요.")
    if used:
        raise Conflict(f"사양서 {used}에 들어 있는 모델입니다. 사양서 {used}에서 빼 주세요.")
    if status == "투입" and analysis == "분석":
        raise Conflict("제품 분석이 끝나지 않은 모델입니다. 제품 분석을 마친 뒤 투입해 주세요.")
    reason = read_cancel_reason(data["reason"]) if status == "취소" else ""
    if status == "투입" and quantity is None:
        raise Invalid("수량을 적고 저장한 뒤 투입해 주세요.")
    db.execute("UPDATE order_model SET status=%s,cancel_reason=%s WHERE id=%s", (status, reason, mid))
    db.execute("UPDATE sales_order SET version=version+1 WHERE id=%s", (found[0],))
    if record is not None:
        record(db, "sales_order", found[0], MODEL_ACTIONS[status], related=mid)


def analyze(db, data, *, authorize=None, record=None):
    """분석 중인 모델의 사양과 구분을 저장한다. done이면 분석을 마쳐 대기가 된다.

    한 발주의 다른 모델을 함께 분석할 수 있도록 발주의 version이 아니라 화면이 읽은 이 모델의 사양과 구분(seen)을 견준다."""
    mid, seen, kind, done = data["model"], data["seen"], item_type(data), data["done"]
    if type(mid) is not int or not kind or type(done) is not bool:
        raise ValueError
    spec = read_spec(data["spec"])
    found = db.execute("SELECT order_id FROM order_model WHERE id=%s", (mid,)).fetchone()
    if not found:
        raise Conflict(MODEL_GONE)
    order = lock_order(db, found[0])
    with db.cursor(row_factory=dict_row) as cursor:
        model = cursor.execute(f"SELECT m.product_id,m.type,m.spec,{STATUS} FROM order_model m WHERE m.id=%s", (mid,)).fetchone()
        if not model:
            raise Conflict(MODEL_GONE)
        if model["status"] != "분석":
            raise Conflict("분석 중인 모델이 아닙니다. 새로고침해 확인해 주세요.")
        if (seen["spec"], seen["type"]) != (model["spec"], model["type"]):
            raise Conflict("다른 화면에서 이 모델을 먼저 바꿨습니다. 적은 값을 따로 복사해 두고 새로고침해 확인해 주세요.")
        product = cursor.execute(f"SELECT {','.join(MODEL_FIELDS)} FROM product WHERE id=%s FOR UPDATE", (model["product_id"],)).fetchone()
    selected = data.get("update_product", False)
    if type(selected) is not bool or selected and (not done or kind == "신규"):
        raise Invalid("반복·수정 분석 완료 시에만 기본 사양 갱신을 선택해 주세요.")
    if done and (kind == "신규" or selected):
        values = {key: spec[key] for key in products.PRODUCT_SPECS}
        if any(product[k] != v for k, v in values.items()):
            if authorize is not None:
                authorize("products")
            products.write_product_fields(db, model["product_id"], values, record=record)
    edited = (spec, kind) != (model["spec"], model["type"])
    analysis = "완료" if done else "분석"
    if not edited and analysis == "분석":
        return
    ref = Jsonb(dict(kind="order_model", id=mid)) if done else None
    db.execute("UPDATE order_model SET type=%s,spec=%s,analysis=%s,analysis_source=%s WHERE id=%s",
               (kind, Jsonb(spec), analysis, ref, mid))
    db.execute("UPDATE sales_order SET version=version+1 WHERE id=%s", (order["id"],))
    if record is not None:
        if edited:
            record(db, "sales_order", order["id"], "model_edit", related=mid)
        if analysis == "완료":
            record(db, "sales_order", order["id"], "model_analyze", related=mid)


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
    result = {
        "orders": db.execute("SELECT id,customer_id,contact_id,party,number,memo,version,created FROM sales_order ORDER BY id DESC").fetchall(),
        # 올린 날은 DB 연결의 시간대와 상관없이 한국 날짜로 보낸다.
        "order_models": db.execute(f"SELECT m.*,(SELECT c.sheet_id FROM spec_claim c WHERE c.model_id=m.id) AS draft_id,to_char(m.created AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD') AS created_day,{STATUS} FROM order_model m ORDER BY m.id").fetchall(),
        "order_mails": db.execute("SELECT *, xmin::text AS version FROM order_mail ORDER BY order_id,linked,mid").fetchall(),
    }
    models = result["order_models"]
    lines = quote_prices.load(db, {m["estimate_id"] for m in models if m["price_id"]})
    for model in models:
        key = tuple(model[k] for k in ("estimate_id", "revision", "quote_item_id", "price_id"))
        if key in lines:
            model["price_line"] = quote_prices.display(lines[key])
    return result


def deletion_info(db, oid, *, lock=False):
    """이 수주를 지우지 못하게 하는 사양서와 함께 지우는 모델의 수, 투입한 모델이 있으면 막는 까닭이다. 없는 수주면 None."""
    if not db.execute(f"SELECT 1 FROM sales_order WHERE id=%s{' FOR UPDATE' if lock else ''}", (oid,)).fetchone():
        return None
    links = [{"kind": "specs", "id": sid} for sid, in db.execute(
        "SELECT DISTINCT sheet_id FROM order_model WHERE order_id=%s AND sheet_id IS NOT NULL ORDER BY 1", (oid,))]
    info = {"links": links, "count": db.execute("SELECT count(*) FROM order_model WHERE order_id=%s", (oid,)).fetchone()[0]}
    if db.execute("SELECT 1 FROM spec_claim JOIN order_model ON model_id=id WHERE order_id=%s", (oid,)).fetchone():
        info["blocked"] = "사양서 초안에서 모델을 먼저 빼 주세요."
    if db.execute("SELECT 1 FROM order_model WHERE order_id=%s AND status='투입'", (oid,)).fetchone():
        info["blocked"] = "투입한 모델이 있는 수주는 삭제할 수 없습니다. 대기로 되돌린 뒤 삭제해 주세요."
    return info


def remove(db, oid):
    db.execute("DELETE FROM order_model WHERE order_id=%s", (oid,))
    db.execute("DELETE FROM sales_order_item WHERE order_id=%s", (oid,))
    db.execute("DELETE FROM sales_order WHERE id=%s", (oid,))


def delete_order(db, oid, count, *, record=None):
    def remove_order(db, oid):
        contact, = db.execute("SELECT contact_id FROM sales_order WHERE id=%s", (oid,)).fetchone()
        remove(db, oid)
        if contact is not None and record is not None:
            record(db, "sales_order", oid, "contact_release", related=contact)

    return documents.delete_document(db, "sales_order", oid, count, inspect=deletion_info, remove=remove_order, record=record)
