"""견적서와 품목, 리비전의 데이터 소유자. 연결과 트랜잭션은 호출자가 소유하고 이력은 넘겨받는다. 수주는 읽기만 한다."""
from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb

from backend.common import documents
from backend.common.documents import MAX_TEXT, Conflict, Invalid, next_number, read_reason
from backend.customers import service as customers
from backend.kits.service import kit_snapshot, parts
from backend.mail import service as mail
from backend.products.service import FIELD_NAMES, ITEM_TYPES, MAX_INTEGER, MODEL_FIELDS
from backend.quote_requests.service import ITEM_ORDER, confirm_items, lock_open_quote

from . import sheet

# 견적서의 상태는 저장하지 않고 계산한다. 키트 견적서는 리비전이 없고 수주를 등록하면 완료다.
LATEST_REVISION = """LEFT JOIN LATERAL (SELECT revision,sent FROM estimate_revision
                         WHERE estimate_id=e.id ORDER BY revision DESC LIMIT 1) r ON true"""
STATUS = """CASE WHEN e.canceled THEN '취소'
                 WHEN NOT e.drafting THEN CASE WHEN r.sent IS NULL THEN '완료' ELSE '발신' END
                 WHEN e.sheet IS NULL AND EXISTS(SELECT 1 FROM order_model o WHERE o.estimate_id=e.id) THEN '완료'
                 WHEN e.version>1 OR r.revision IS NOT NULL THEN '작성중' ELSE '접수' END AS status"""


def insert_line(db, eid, kid, qty, price=None):
    db.execute("""INSERT INTO estimate_item(estimate_id,kit_id,quantity,price,code,name,composition,parts)
                  VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
               (eid,kid,qty,price,*kit_snapshot(db,kid),Jsonb(parts(db,kid))))


def insert(db, qid, document, customer=None, *, copied_from=None, record=None):
    """document가 없으면 이전 방식의 키트 견적서다. customer는 견적요청 없이 만들 때만 받는다."""
    eid = db.execute("INSERT INTO estimate(quote_id,customer_id,number,sheet) VALUES(%s,%s,%s,%s) RETURNING id",
                     (qid, customer, next_number(db, "estimate_counter", "E-"), document and Jsonb(document))).fetchone()[0]
    # 견적요청의 메일을 이어 둔다. 그 뒤로는 다른 메일과 똑같이 메모를 적고 뺄 수 있다.
    db.execute("INSERT INTO estimate_mail(estimate_id,mid) SELECT %s,mid FROM quote WHERE id=%s", (eid, qid))
    if record is not None:
        record(db, "estimate", eid, "copy" if copied_from is not None else "create", related=copied_from)
    return eid


def lock_estimate(db, eid, version):
    """견적서를 고치거나 상태를 바꾸기 전에 견적요청, 견적서 순서로 잠그고 확인한 버전인지 본다."""
    if type(eid) is not int:
        raise ValueError
    source = db.execute("SELECT quote_id,customer_id,false FROM estimate WHERE id=%s", (eid,)).fetchone()
    if source and source[0]:
        source = db.execute("SELECT id,customer_id,canceled FROM quote WHERE id=%s FOR SHARE", source[:1]).fetchone()
    if not source or not db.execute("SELECT 1 FROM estimate WHERE id=%s FOR UPDATE", (eid,)).fetchone():
        raise Conflict("다른 화면에서 삭제한 견적서입니다. 견적서 목록을 확인해 주세요.")
    with db.cursor(row_factory=dict_row) as cursor:
        estimate = cursor.execute(f"""
            SELECT e.sheet,e.version,r.revision,{STATUS} FROM estimate e {LATEST_REVISION} WHERE e.id=%s
        """, (eid,)).fetchone()
    estimate.update(quote=source[0], customer=source[1], quote_canceled=source[2], changed=estimate["version"] != version)
    return estimate


def lock_editable(db, eid, version=None):
    estimate = lock_estimate(db, eid, version)
    if estimate["status"] not in ("접수", "작성중"):
        raise Conflict(f"{estimate['status']} 상태의 견적서는 고칠 수 없습니다. 새로고침해 확인해 주세요.")
    return estimate


def lock_draft(db, eid, version):
    estimate = lock_editable(db, eid, version)
    if estimate["changed"]:
        raise Conflict("다른 화면에서 이 견적서를 먼저 저장했습니다.")
    return estimate


def check_complete(rows):
    if not rows:
        raise Invalid("견적서에 품목을 입력해 주세요.")
    missing = sheet.missing(rows)
    if missing:
        raise Invalid("빠진 값을 입력해 주세요: " + ", ".join(missing))


def unsend(db, data, *, record=None):
    """잘못 누른 발신 기록을 사유를 남기고 지운다. 새 리비전을 작성하는 중에 앞 리비전의 것도 지울 수 있다.

    undone은 화면에서 본 되돌린 횟수다. 다시 보내려면 먼저 되돌려야 하므로 이 수가 같으면 화면에서 본 바로 그 발신이다.
    orders는 화면에서 본, 이 리비전으로 올린 발주다. 못 본 발주가 있으면 바꾸지 않고 지금의 발주를 모두 돌려준다.
    견적서의 내용이 아니므로 버전을 보지도 올리지도 않는다. 그사이 새 리비전을 적던 다른 화면의 저장을 막지 않는다."""
    eid, revision, undone, seen = data["estimate"], data["revision"], data["undone"], data["orders"]
    reason = read_reason(data["reason"], "되돌리는 사유")
    if type(seen) is not list or any(type(number) is not int for number in (revision, undone, *seen)) or undone < 0:
        raise ValueError
    # 발주를 올릴 때도 이 견적서를 잠그므로, 잠근 뒤에 읽은 발주는 되돌릴 때까지 늘지 않는다.
    lock_estimate(db, eid, None)
    found = db.execute("""SELECT sent,(SELECT count(*) FROM estimate_unsend u WHERE u.estimate_id=r.estimate_id AND u.revision=r.revision)
                          FROM estimate_revision r WHERE estimate_id=%s AND revision=%s""", (eid, revision)).fetchone()
    if not found or not found[0] or found[1] != undone:
        raise Conflict("다른 화면에서 이 발신 기록을 먼저 바꿨습니다. 새로고침해 확인해 주세요.")
    orders = db.execute("""SELECT id,number FROM sales_order WHERE id IN (SELECT order_id FROM order_model WHERE estimate_id=%s AND revision=%s)
                           ORDER BY id DESC""", (eid, revision)).fetchall()
    added = [number or "번호 없음" for oid, number in orders if oid not in seen]
    if added:
        raise Conflict(f"이 리비전으로 올린 발주가 더 있어 되돌리지 않았습니다: {', '.join(added)}. 발주 번호를 확인하고 다시 눌러 주세요.",
                       orders=[{"id": oid, "number": number} for oid, number in orders])
    unsent, = db.execute("""INSERT INTO estimate_unsend(estimate_id,revision,sent,reason) VALUES(%s,%s,%s,%s) RETURNING id""",
                         (eid, revision, found[0], reason)).fetchone()
    db.execute("UPDATE estimate_revision SET sent=NULL WHERE estimate_id=%s AND revision=%s", (eid, revision))
    if record is not None:
        record(db, "estimate", eid, "unsend", related=unsent)


def change_status(db, data, *, record=None):
    """견적서를 취소·재개하거나 완료하고, 발신을 기록하거나 되돌리고, 새 리비전을 시작하거나 버린다."""
    eid, action = data["estimate"], data["action"]
    if action == "unsend":
        return unsend(db, data, record=record)
    if action == "complete":
        draft = lock_draft(db, eid, data["version"])
        if not draft["sheet"]:
            raise ValueError
        check_complete(draft["sheet"]["rows"])
        draft["sheet"].pop("removed_items", None)
        products = customer_products(db, draft["customer"])
        linked = set()
        for row in draft["sheet"]["rows"]:
            pid = None if row.get("fee") else link_product(row, products)
            if pid is not None:
                linked.add(pid)
                # 이름으로 이은 제품은 번호를 적어 둔다. 나중에 제품의 이름을 바꾸거나 같은 이름의 제품을 더해도 같은 제품이다.
                row.setdefault("product", pid)
        # 잠근 뒤에 읽은 사양을 남긴다. 그사이 삭제가 먼저 끝났으면 없는 제품의 번호를 남기지 않는다.
        specs = lock_products(db, draft["customer"], linked)
        if len(specs) != len(linked):
            raise Conflict("그사이 견적서에 이어진 제품이 삭제되었습니다. 새로고침해 확인한 뒤 다시 완료해 주세요.")
        # 견적서에 없는 세부 사양도 나중에 제품을 고치기 전의 값으로 발주를 받도록 함께 남긴다.
        db.execute("INSERT INTO estimate_revision(estimate_id,revision,sheet,specs) VALUES(%s,%s,%s,%s)",
                   (eid, (draft["revision"] or 0) + 1, Jsonb(draft["sheet"]), Jsonb(specs)))
        db.execute("UPDATE estimate SET drafting=false,version=version+1,sheet=%s WHERE id=%s", (Jsonb(draft["sheet"]), eid))
        if record is not None:
            record(db, "estimate", eid, action)
        return
    estimate = lock_estimate(db, eid, data["version"])
    status, revision = estimate["status"], estimate["revision"]
    drafting = status in ("접수", "작성중")
    allowed = {
        "cancel": (drafting and not revision, "완료하거나 발신한 견적서는 취소할 수 없습니다."),
        "resume": (status == "취소", "취소한 견적서가 아닙니다."),
        "send": (status == "완료" and revision, "완료한 견적서만 발신을 한 번 기록할 수 있습니다."),
        "revise": (status in ("완료", "발신") and revision, "완료한 견적서만 새 리비전을 작성할 수 있습니다."),
        "discard": (drafting and revision, "작성 중인 새 리비전이 없습니다."),
    }
    if action not in allowed:
        raise ValueError
    possible, message = allowed[action]
    if not possible:
        raise Conflict(message + " 새로고침해 확인해 주세요.")
    if estimate["changed"]:
        raise Conflict("다른 화면에서 이 견적서를 먼저 바꿨습니다. 새로고침해 확인해 주세요.")
    if action == "resume" and estimate["quote_canceled"]:
        raise Conflict("취소한 견적요청의 견적서는 재개할 수 없습니다. 견적요청을 먼저 재개해 주세요.")
    # 취소와 재개는 내용을 바꾸지 않으므로 버전을 그대로 두어 접수와 작성중을 구분한다.
    if action in ("cancel", "resume"):
        db.execute("UPDATE estimate SET canceled=%s WHERE id=%s", (action == "cancel", eid))
        if record is not None:
            record(db, "estimate", eid, action)
        return
    if action == "send":
        db.execute("UPDATE estimate_revision SET sent=CURRENT_TIMESTAMP WHERE estimate_id=%s AND revision=%s",
                   (eid, revision))
    if action == "discard":
        db.execute("""UPDATE estimate SET sheet=r.sheet FROM estimate_revision r
                      WHERE id=%s AND r.estimate_id=id AND r.revision=%s""", (eid, revision))
    db.execute("UPDATE estimate SET drafting=%s,version=version+1 WHERE id=%s", (action == "revise", eid))
    if record is not None:
        record(db, "estimate", eid, action)


def copy(db, eid, *, record=None):
    """저장한 내용을 새 번호의 견적서로 복사한다. 작성일은 오늘로 바꾼다."""
    if type(eid) is not int:
        raise ValueError
    found = db.execute("SELECT quote_id,customer_id FROM estimate WHERE id=%s", (eid,)).fetchone()
    if not found:
        raise ValueError
    if found[0]:
        lock_open_quote(db, found[0])
    source = db.execute("SELECT sheet FROM estimate WHERE id=%s FOR SHARE", (eid,)).fetchone()
    if not source or not source[0]:
        raise ValueError
    document = source[0]
    document.pop("removed_items", None)
    document["head"]["date"] = today(db)
    # 복사한 견적서는 수주 모델과 잇지 않는다.
    for row in document["rows"]:
        row.pop("order_model", None)
    return insert(db, found[0], document, found[1], copied_from=eid, record=record)


def lock_linkable(db, eid):
    """메일을 이을 수 있는 견적서인지 본다. 표가 없는 이전 키트 견적서에는 잇지 않는다."""
    if not lock_editable(db, eid)["sheet"]:
        raise ValueError


def link_mail(db, data, *, record=None):
    """견적서에 메일을 잇거나 메모를 고치거나 뺀다."""
    return mail.link_mail(db, "estimate", data["estimate"], data, lock=lock_linkable, record=record)


def product_row(db, eid, pid):
    """같은 고객사의 제품을 견적서의 한 줄로 바꾼다. 수량과 단가는 비워 둔다.

    ARRAY와 KIT 크기는 이 견적서의 견적요청에 든 제품이면 그 값, 아니면 취소하지 않은 가장 최근 견적요청의 값이다.
    구분은 이 견적요청에 든 제품이면 그 값이고 아니면 반복이다."""
    with db.cursor(row_factory=dict_row) as cursor:
        product = cursor.execute("""
            SELECT p.*,i.array_none,i.array_cols,i.array_rows,i.kit_width,i.kit_height,NULL AS combo,
                   i.quote_id IS NULL AS never,CASE WHEN i.quote_id=e.quote_id THEN i.type ELSE '반복' END AS type
            FROM estimate e LEFT JOIN quote q ON q.id=e.quote_id
            JOIN product p ON p.customer_id=coalesce(q.customer_id,e.customer_id)
            LEFT JOIN LATERAL (
                SELECT l.* FROM quote_item l JOIN quote o ON o.id=l.quote_id WHERE l.product_id=p.id AND NOT o.canceled
                ORDER BY (o.id=e.quote_id) DESC NULLS LAST,o.id DESC,l.id DESC LIMIT 1
            ) i ON true WHERE e.id=%s AND p.id=%s
        """, (eid, pid)).fetchone()
    if not product:
        raise LookupError
    if product["never"]:
        # 견적요청에 넣은 적이 없으면 견적요청에서처럼 1×1로 시작한다.
        product.update(array_none=False, array_cols=1, array_rows=1)
    return sheet.product_rows([product])[0]


def order_rows(models):
    """수주 모델을 사양과 수량이 든 견적서의 줄로 바꾼다. 단가는 비워 둔다."""
    return sheet.product_rows([{**model["spec"], "id": model["product_id"], "type": model["type"], "combo": None,
                                "quantity": model["quantity"], "order_model": model["id"]} for model in models])


def check_analyzed(models):
    """견적서는 그 순간의 사양을 복사하므로 분석 중인 모델은 넣지 않는다."""
    waiting = [model["spec"]["name"] for model in models if model["analysis"] == "분석"]
    if waiting:
        raise Conflict("제품 분석이 끝나지 않은 모델은 견적서에 넣을 수 없습니다: " + ", ".join(waiting))


def order_model_row(db, eid, mid):
    """견적서와 같은 고객사의 수주 모델을 견적서의 한 줄로 바꾼다."""
    with db.cursor(row_factory=dict_row) as cursor:
        model = cursor.execute("""
            SELECT m.* FROM estimate e LEFT JOIN quote q ON q.id=e.quote_id
            JOIN sales_order o ON o.customer_id=coalesce(q.customer_id,e.customer_id)
            JOIN order_model m ON m.order_id=o.id WHERE e.id=%s AND m.id=%s AND m.status<>'취소'
        """, (eid, mid)).fetchone()
    if not model:
        raise LookupError
    check_analyzed([model])
    return order_rows([model])[0]


def linked_person(db, kind, ids):
    """견적요청(quote)이나 발주(sales_order)에 이은 담당자의 이름과 전화. 여럿이면 먼저 만든 것이고, 이름을 적지 않은 담당자는 쓰지 않는다."""
    return db.execute(f"""SELECT k.name,k.phone FROM {kind} d JOIN customer_contact k ON k.id=d.contact_id
                          WHERE d.id=ANY(%s) AND k.name<>'' ORDER BY d.id LIMIT 1""", (ids,)).fetchone()


def from_orders(db, ids, *, record=None):
    """수주 목록에서 고른 모델로 견적서를 만들고 그 발주의 메일을 함께 잇는다."""
    if not isinstance(ids, list) or not ids or any(type(n) is not int for n in ids) or len(set(ids)) != len(ids):
        raise ValueError
    # 만드는 동안 모델을 고치거나 취소하지 못하게 발주를 잠근 뒤 읽는다.
    db.execute("""SELECT 1 FROM sales_order WHERE id IN (SELECT order_id FROM order_model WHERE id=ANY(%s))
                  ORDER BY id FOR SHARE""", (ids,))
    with db.cursor(row_factory=dict_row) as cursor:
        models = cursor.execute("""
            SELECT m.*,o.customer_id,c.name AS company FROM order_model m JOIN sales_order o ON o.id=m.order_id
            JOIN customer c ON c.id=o.customer_id WHERE m.id=ANY(%s) ORDER BY m.id
        """, (ids,)).fetchall()
    if len(models) != len(ids):
        raise Conflict("다른 화면에서 삭제한 모델이 있습니다. 새로고침해 확인해 주세요.")
    companies = list(dict.fromkeys(model["company"] for model in models))
    if len(companies) > 1:
        raise Invalid("고객사가 다른 모델은 견적서 한 장에 넣을 수 없습니다: " + ", ".join(companies))
    canceled = [model["spec"]["name"] for model in models if model["status"] == "취소"]
    if canceled:
        raise Conflict("취소한 모델은 견적서에 넣을 수 없습니다: " + ", ".join(canceled))
    check_analyzed(models)
    orders = list({model["order_id"] for model in models})
    # 담당자는 발주에 이은 담당자고, 없으면 가장 먼저 이은 받은 메일의 보낸 사람이다. 그 주소를 고객사의 담당자로 저장했으면 저장한 이름과 전화를 쓴다.
    person = linked_person(db, "sales_order", orders) or db.execute("""
        SELECT coalesce(nullif(k.name,''),m.sender),coalesce(k.phone,'') FROM order_mail l JOIN mail m ON m.id=l.mid
        LEFT JOIN customer_contact k ON k.customer_id=%s AND k.address=lower(btrim(m.sender_address)) AND k.address<>''
        WHERE l.order_id=ANY(%s) AND coalesce(nullif(k.name,''),m.sender) IS NOT NULL
        AND NOT EXISTS(SELECT 1 FROM mailbox_entry b WHERE b.mid=m.id AND b.mailbox='staff' AND b.sent) ORDER BY l.linked,l.mid LIMIT 1
    """, (models[0]["customer_id"], orders)).fetchone()
    eid = insert(db, None, new_document(db, companies[0], *(person or ("", "")), order_rows(models)),
                 models[0]["customer_id"], record=record)
    db.execute("INSERT INTO estimate_mail(estimate_id,mid) SELECT DISTINCT %s::bigint,mid FROM order_mail WHERE order_id=ANY(%s)",
               (eid, orders))
    return eid


def customer_products(db, customer):
    """고객사의 제품 번호와 사양."""
    with db.cursor(row_factory=dict_row) as cursor:
        return {row.pop("id"): row for row in cursor.execute(
            f"SELECT id,{','.join(MODEL_FIELDS)} FROM product WHERE customer_id=%s", (customer,)).fetchall()}


def lock_products(db, customer, ids):
    """견적서에 이을 제품을 제품 삭제와 겹치지 않게 잠그고 번호와 사양을 읽는다. 이미 삭제했거나 다른 고객사의 제품이면 빠진다."""
    with db.cursor(row_factory=dict_row) as cursor:
        return {row.pop("id"): row for row in cursor.execute(f"""
            SELECT id,{','.join(MODEL_FIELDS)} FROM product WHERE id=ANY(%s) AND customer_id=%s ORDER BY id FOR SHARE
        """, (list(ids), customer)).fetchall()}


def link_product(row, products):
    """견적서의 줄에 이어진 제품. 이어지지 않은 줄은 같은 이름의 제품이 하나일 때만 잇는다."""
    pid = row.get("product")
    if pid in products:
        return pid
    same = [key for key, product in products.items() if product["name"] == sheet.text(row, "model").strip()]
    return same[0] if len(same) == 1 else None


def shown(value):
    value = "없음" if value is None else sheet.plain_number(value) if isinstance(value, (int, float)) else value
    return value if len(value) <= 40 else value[:40] + "…"


def changes_since(spec, quoted, product):
    """견적한 뒤에 바뀐 제품의 항목. spec은 발주에 넣을 값, quoted와 product는 견적할 때와 지금의 제품이다."""
    return [f"{name} {shown(spec[key])} (지금 {shown(product[key])})" for key, name in FIELD_NAMES.items()
            if quoted[key] != product[key] and spec[key] != product[key]]


def models(db, eid, revision=None):
    """완료한 견적서의 모델을 발주 화면에 넣을 값으로 바꾼다. 별도 비용은 빼고, 읽지 못한 칸은 비우고 알린다.

    리비전을 정하지 않으면 마지막으로 보낸 것, 보낸 것이 없으면 마지막으로 완료한 것이다. 새 리비전을 작성하는 중이어도 된다."""
    with db.cursor(row_factory=dict_row) as cursor:
        estimate = cursor.execute(f"""
            SELECT e.sheet IS NULL AS from_kits,coalesce(q.customer_id,e.customer_id) AS customer,{STATUS}
            FROM estimate e LEFT JOIN quote q ON q.id=e.quote_id {LATEST_REVISION} WHERE e.id=%s
        """, (eid,)).fetchone()
        if not estimate:
            raise LookupError
        chosen = cursor.execute("""SELECT revision,sheet,specs FROM estimate_revision WHERE estimate_id=%(id)s AND revision=coalesce(%(revision)s,revision)
                                   ORDER BY sent IS NULL,revision DESC LIMIT 1""", {"id": eid, "revision": revision}).fetchone()
        if estimate["status"] == "취소" or not chosen and (revision or not estimate["from_kits"]):
            raise Conflict("완료하거나 발신한 견적서만 불러올 수 있습니다. 새로고침해 확인해 주세요.")
        kits = [] if chosen else cursor.execute(
            "SELECT name,quantity,composition FROM estimate_item WHERE estimate_id=%s ORDER BY id", (eid,)).fetchall()
    products = customer_products(db, estimate["customer"])
    # 이전 키트 견적서의 구성은 특이사항에 적는다.
    rows = chosen["sheet"]["rows"] if chosen else [
        {"cells": {"model": kit["name"], "pcs": str(kit["quantity"]), "note": kit["composition"][:MAX_TEXT]}} for kit in kits]
    specs = chosen and chosen["specs"]
    models, notices = [], []
    for i, row in enumerate(rows):
        if row.get("fee"):
            continue
        pid = link_product(row, products)
        # 견적할 때의 제품 사양에 견적서의 값을 덮어쓴다. 그때의 사양이 없으면 지금 제품의 값이다.
        # 줄에 적힌 제품으로 먼저 찾는다. 그 제품을 지우고 같은 이름으로 다시 만들었으면 지금 이은 제품과 다르다.
        quoted = row.get("spec") or (specs or {}).get(str(row.get("product"))) or (specs or {}).get(str(pid))
        if quoted:
            quoted = {key: quoted.get(key) for key in MODEL_FIELDS}
        kind, spec, quantity, unread = sheet.order_model(rows, i, quoted or products.get(pid) or dict.fromkeys(MODEL_FIELDS))
        models.append({"product_id": pid, "type": kind if kind in ITEM_TYPES else "반복" if pid else "신규", "spec": spec,
                       "quantity": quantity, "estimate_id": eid, "revision": chosen and chosen["revision"]})
        line = f"{i + 1}번 줄 {spec['name']}".strip()
        changed = changes_since(spec, quoted, products[pid]) if quoted and pid else []
        if changed:
            notices.append(f"{line}: 견적한 뒤에 제품이 바뀌어 견적할 때의 값을 넣었습니다. " + ", ".join(changed))
        if specs is not None and pid and not quoted:
            notices.append(f"{line}: 견적을 완료할 때 이어진 제품이 없어 견적서에 없는 사양은 지금 제품의 값을 넣었습니다. 확인해 주세요.")
        notices += [f"{i + 1}번 줄의 {name} 읽지 못해 비웠습니다: {value}" for name, value in unread]
    for start, end in sheet.combo_blocks(rows):
        if sheet.text(rows[start], "kit_size"):
            notices.append(f"{start + 1}~{end}번 줄은 조합이라 낱개 모델로 넣고 KIT 크기를 비웠습니다.")
    if chosen and specs is None and any(model["product_id"] for model in models):
        notices.append("완료할 때의 세부 사양이 저장되지 않은 이전 견적서라 견적서에 없는 사양은 지금 제품의 값을 넣었습니다. 확인해 주세요.")
    return {"models": models, "notices": notices}


def today(db):
    return db.execute("SELECT to_char(CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD')").fetchone()[0]


def new_document(db, company, person, phone, rows):
    return {"head": {"date": today(db), "company": company, "person": person, "contact": phone,
                     "valid_days": "3", "valid_off": False, "notice": ""}, "rows": rows}


def create(db, data, *, record=None):
    if "copy" in data:
        return copy(db, data["copy"], record=record)
    if "order_models" in data:
        return from_orders(db, data["order_models"], record=record)
    if "customer" in data:
        # 견적요청 없이 고객사만 정해 빈 견적서를 만든다.
        customer = data["customer"]
        if type(customer) is not int:
            raise ValueError
        company = customers.get_customer(db, customer, lock=True)
        if not company:
            raise Conflict("다른 화면에서 삭제한 고객사입니다. 새로고침해 확인해 주세요.")
        # 고른 담당자는 견적서에 글자로만 남긴다.
        person = data.get("contact_id")
        named = ("", "") if person is None else customers.choose_contact(db, customer, person)
        return insert(db, None, new_document(db, company["name"], *named, []), customer, record=record)
    with db.transaction():
        confirm_items(db, data, record=record)
        eid = draft_from_items(db, data["quote"], record=record)
        if record is not None:
            record(db, "quote", data["quote"], "handoff", related=eid)
        return eid


def draft_from_items(db, qid, *, record=None):
    """확정한 요청의 품목을 영업 양식에 복사한다. 의뢰와 권한 검사는 호출자가 맡는다."""
    lock_open_quote(db, qid)
    # 이후 제품이나 요청을 고쳐도 견적서가 바뀌지 않도록 지금 값을 복사한다. 표에 보이지 않는 세부 사양도 품목별로 남긴다.
    # 업체명과 담당자는 요청의 고객사와 이은 담당자로 채워 두고 견적서에서 고친다. 이은 담당자가 없으면 보낸 사람(담당자로 저장했으면 그 이름과 전화)이다.
    with db.cursor(row_factory=dict_row) as cursor:
        items = cursor.execute(f"""
            SELECT i.product_id AS id,i.id AS quote_item,i.spec,i.type,
                   i.array_none,i.array_cols,i.array_rows,i.combo_id AS combo,
                   CASE WHEN c.id IS NULL THEN i.kit_width ELSE c.kit_width END AS kit_width,
                   CASE WHEN c.id IS NULL THEN i.kit_height ELSE c.kit_height END AS kit_height
            FROM quote_item i LEFT JOIN quote_combo c ON c.id=i.combo_id
            WHERE i.quote_id=%s ORDER BY {ITEM_ORDER}
        """, (qid,)).fetchall()
    for item in items:
        item.update(item["spec"])
    if not items:
        raise Invalid("견적요청에 제품을 추가해 주세요.")
    company, *sender = db.execute("""
        SELECT c.name,coalesce(nullif(k.name,''),m.sender,''),coalesce(k.phone,'') FROM quote q JOIN customer c ON c.id=q.customer_id JOIN mail m ON m.id=q.mid
        LEFT JOIN customer_contact k ON k.customer_id=c.id AND k.address=lower(btrim(m.sender_address)) AND k.address<>'' WHERE q.id=%s
    """, (qid,)).fetchone()
    return insert(db, qid, new_document(db, company, *(linked_person(db, "quote", [qid]) or sender), sheet.product_rows(items)), record=record)


def save_sheet(db, data, *, record=None):
    eid = data["estimate"]
    document = {"head": sheet.read_head(data["head"]), "rows": sheet.read_rows(data["rows"])}
    with db.transaction():
        draft = lock_draft(db, eid, data["version"])
        if not draft["sheet"]:
            raise ValueError
        # 사양은 최초 복사한 값을 유지한다. 클라이언트가 보낸 사양이나 이후 변경된 요청을 쓰지 않는다.
        # 이름을 고쳐 연결이 끊긴 줄도 저장 후 실행 취소로 돌아올 수 있다.
        originals = draft["sheet"].get("removed_items", {})
        originals.update({str(row["quote_item"]): {"product": row["product"], "spec": row["spec"]}
                          for row in draft["sheet"]["rows"] if "quote_item" in row})
        used = set()
        for row in document["rows"]:
            if "quote_item" in row:
                key = str(row["quote_item"])
                original = originals.get(key)
                if not original or original["product"] != row.get("product"):
                    raise ValueError
                row["spec"] = original["spec"]
                used.add(key)
        if removed := {key: value for key, value in originals.items() if key not in used}:
            document["removed_items"] = removed
        # 그 사이 삭제한 수주 모델과의 연결은 버린다. 견적서의 내용은 그대로다.
        linked = [row["order_model"] for row in document["rows"] if "order_model" in row]
        kept = {row[0] for row in db.execute("""SELECT m.id FROM order_model m JOIN sales_order o ON o.id=m.order_id
                                                WHERE m.id=ANY(%s) AND o.customer_id=%s""", (linked, draft["customer"]))}
        for row in document["rows"]:
            if row.get("order_model") not in kept:
                row.pop("order_model", None)
        db.execute("UPDATE estimate SET version=version+1,sheet=%s WHERE id=%s", (Jsonb(document), eid))
        # 제품 삭제와 겹치지 않도록 줄에 연결한 제품을 잠근다.
        products = {row["product"] for row in document["rows"] if "product" in row}
        if len(lock_products(db, draft["customer"], products)) != len(products):
            raise ValueError
        if (draft["sheet"] != document or draft["status"] == "접수") and record is not None:
            record(db, "estimate", eid, "sheet")


def save_prices(db, data, *, record=None):
    eid, lines = data["estimate"], data["lines"]
    if not isinstance(lines, list) or not lines:
        raise ValueError
    with db.transaction():
        # 삭제와 같은 견적서 행을 잠근다. 이전 버전의 변경은 거부한다. 키트 견적서는 수주 뒤에도 고칠 수 있다.
        estimate = lock_estimate(db, eid, data["version"])
        if estimate["changed"] or estimate["sheet"] or estimate["status"] == "취소":
            raise Conflict
        db.execute("UPDATE estimate SET version=version+1 WHERE id=%s", (eid,))
        changed = save_lines(db, eid, estimate["customer"], lines)
        if (changed or estimate["status"] == "접수") and record is not None:
            record(db, "estimate", eid, "prices")


def line_values(line):
    qty, price = line["quantity"], line["price"]
    if type(qty) is not int or not 1 <= qty <= MAX_INTEGER:
        raise ValueError
    if price is not None and (type(price) is not int or not 0 <= price <= MAX_INTEGER):
        raise ValueError
    return qty, price


def save_lines(db, eid, customer_id, lines):
    existing = {kid: (line, qty, price) for kid, line, qty, price in db.execute(
        "SELECT kit_id,id,quantity,price FROM estimate_item WHERE estimate_id=%s", (eid,))}
    changed = False
    used = set()
    for line in lines:
        kid = line["kit_id"]
        qty, price = line_values(line)
        if type(kid) is not int or kid in used:
            raise ValueError
        used.add(kid)
        if kid in existing:
            line_id, old_qty, old_price = existing[kid]
            if (qty, price) != (old_qty, old_price):
                db.execute("UPDATE estimate_item SET quantity=%s,price=%s WHERE id=%s", (qty, price, line_id))
                changed = True
        else:
            if not db.execute("SELECT 1 FROM kit WHERE id=%s AND customer_id=%s FOR SHARE",
                              (kid, customer_id)).fetchone():
                raise ValueError
            if line["parts"] != parts(db,kid):
                raise ValueError
            insert_line(db,eid,kid,qty,price)
            changed = True
    for kid in existing.keys()-used:
        db.execute("DELETE FROM estimate_item WHERE id=%s", (existing[kid][0],))
    return changed or used != existing.keys()


def catalog(db):
    """통합 조회에 담는 견적서, 리비전, 이은 메일, 이전 키트 견적서의 품목."""
    with db.cursor(row_factory=dict_row) as cursor:
        return {
            "estimates": cursor.execute(f"""SELECT e.*,{STATUS} FROM estimate e {LATEST_REVISION}
                                            ORDER BY e.id DESC""").fetchall(),
            "revisions": cursor.execute("""SELECT estimate_id,revision,sheet,completed,sent FROM estimate_revision
                                           ORDER BY estimate_id,revision DESC""").fetchall(),
            "unsends": cursor.execute("SELECT * FROM estimate_unsend ORDER BY id").fetchall(),
            "mails": cursor.execute("SELECT *, xmin::text AS version FROM estimate_mail ORDER BY estimate_id,mid").fetchall(),
            "lines": cursor.execute("SELECT * FROM estimate_item ORDER BY id").fetchall(),
        }


def deletion_info(db, rid, *, lock=False):
    clause = " FOR UPDATE" if lock else ""
    with db.cursor(row_factory=tuple_row) as cursor:
        if not cursor.execute(f"SELECT 1 FROM estimate WHERE id=%s{clause}", (rid,)).fetchone():
            return None
        links = [{"kind": "orders", "id": row[0]} for row in cursor.execute("""
            SELECT id FROM sales_order WHERE estimate_id=%s
            UNION SELECT order_id FROM order_model WHERE estimate_id=%s ORDER BY 1""", (rid, rid))]
        count = cursor.execute("SELECT count(*) FROM estimate_item WHERE estimate_id=%s", (rid,)).fetchone()[0]
        count += cursor.execute("SELECT coalesce(jsonb_array_length(sheet->'rows'),0) FROM estimate WHERE id=%s", (rid,)).fetchone()[0]
        revisions, sent = cursor.execute("SELECT count(*),count(sent) FROM estimate_revision WHERE estimate_id=%s", (rid,)).fetchone()
        handed_off = cursor.execute("""SELECT 1 FROM estimate e JOIN quote_item i ON i.quote_id=e.quote_id
                                       WHERE e.id=%s AND i.confirmed_at IS NOT NULL
                                       AND e.id=(SELECT min(id) FROM estimate WHERE quote_id=e.quote_id) LIMIT 1""", (rid,)).fetchone()
        undone = cursor.execute("SELECT 1 FROM estimate_unsend WHERE estimate_id=%s LIMIT 1", (rid,)).fetchone()
    info = {"links": links, "count": count + revisions, "revisions": revisions}
    if sent:
        info["blocked"] = "고객에게 보낸 기록이 있는 견적서는 삭제할 수 없습니다."
    elif undone:
        info["blocked"] = "발신을 기록했다가 되돌린 견적서는 삭제할 수 없습니다."
    elif handed_off:
        info["blocked"] = "견적의뢰로 인계한 견적서는 삭제할 수 없습니다. 취소를 이용해 주세요."
    return info


def _remove(db, rid):
    db.execute("DELETE FROM estimate_item WHERE estimate_id=%s", (rid,))
    db.execute("DELETE FROM estimate WHERE id=%s", (rid,))


def delete_estimate(db, rid, count, *, record=None):
    return documents.delete_document(db, "estimate", rid, count, inspect=deletion_info, remove=_remove, record=record)
