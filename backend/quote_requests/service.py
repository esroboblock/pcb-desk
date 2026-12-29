"""견적요청과 품목의 데이터 소유자. 연결과 트랜잭션은 호출자가 소유하고 권한과 이력은 넘겨받는다."""
from psycopg.rows import dict_row, tuple_row

from backend.common import documents
from backend.common.documents import Conflict, changed_fields, changed_first, next_number, read_cancel_reason, read_seen, shown
from backend.customers import service as customers
from backend.kits import service as kits
from backend.kits.service import check_single_size, item_array, kit_size
from backend.products import service as products
from backend.products.service import ITEM_GONE, item_type, product_name, product_note, product_specs
from mail_store import incoming_sender, lock_incoming

# 조합한 품목은 가장 먼저 추가한 품목의 자리에 붙여 놓는다.
ITEM_ORDER = "min(i.id) OVER (PARTITION BY i.quote_id,coalesce(i.combo_id,-i.id)),i.id"


def receive(db, mid, customer_id, *, contact=False, person=None, record=None):
    """받은 메일을 견적요청으로 접수하고 번호를 돌려준다. 이미 접수했으면 그 요청의 번호다.

    person은 화면에서 고른 담당자다. contact면 보낸 사람을 고객사의 담당자로 함께 저장하고 그 담당자를 잇는다."""
    lock_incoming(db, mid)
    found = db.execute("SELECT id FROM quote WHERE mid=%s", (mid,)).fetchone()
    if found:
        return found[0]
    if db.execute("SELECT 1 FROM order_mail WHERE mid=%s", (mid,)).fetchone():
        raise Conflict("이미 수주에 이어진 메일이라 견적요청으로 등록할 수 없습니다. 새로고침해 확인해 주세요.")
    if person is not None:
        customers.choose_contact(db, customer_id, person)
    qid = db.execute("INSERT INTO quote(mid,customer_id,number) VALUES(%s,%s,%s) RETURNING id",
                      (mid, customer_id, next_number(db, "quote_counter", "Q"))).fetchone()[0]
    if record is not None:
        record(db, "quote", qid, "receive", related=mid)
    if contact:
        name, address = incoming_sender(db, mid)
        customers.save_contact(db, customer_id, name, address, record=record)
        person = customers.contact_at(db, customer_id, address)
    if person is not None:
        db.execute("UPDATE quote SET contact_id=%s WHERE id=%s", (person, qid))
    return qid


def register(db, data, *, record=None):
    """고객사의 번호나 이름으로 접수한다. 화면은 다시 읽어 확인하므로 번호를 돌려주지 않는다."""
    owner, contact, person = data["customer"], data.get("contact", False), data.get("contact_id")
    if type(owner) is int:
        # 화면은 번호를 보낸다. 이름은 그사이 고쳤거나 다른 고객사가 쓰고 있을 수 있다.
        if not customers.get_customer(db, owner, lock=True):
            raise Conflict("다른 화면에서 삭제한 고객사입니다. 새로고침해 확인해 주세요.")
    else:
        owner = customers.find_customer(db, owner)
    if not owner or type(contact) is not bool or contact and person is not None:
        raise ValueError
    receive(db, data["id"], owner, contact=contact, person=person, record=record)


def lock_quote(db, qid):
    """상태 변경, 품목 저장, 견적서 생성이 같은 견적요청 행을 차례로 사용하게 한다."""
    if type(qid) is not int:
        raise ValueError
    quote = db.execute("SELECT customer_id,canceled FROM quote WHERE id=%s FOR UPDATE", (qid,)).fetchone()
    if not quote:
        raise ValueError
    return quote


def lock_open_quote(db, qid):
    customer_id, canceled = lock_quote(db, qid)
    if canceled:
        raise Conflict("취소한 견적요청입니다. 재개한 뒤 다시 시도해 주세요.")
    return customer_id


def set_canceled(db, data, *, record=None):
    """취소하면서 사유를 적고 재개하면 지운다. 먼저 취소한 사람의 사유는 덮어쓰지 않는다."""
    qid, canceled = data["quote"], data["canceled"]
    if type(canceled) is not bool:
        raise ValueError
    _, before = lock_quote(db, qid)
    reason = ""
    if canceled:
        if before:
            raise Conflict("이미 취소한 견적요청입니다. 새로고침해 확인해 주세요.")
        if db.execute("SELECT 1 FROM estimate WHERE quote_id=%s AND NOT canceled", (qid,)).fetchone():
            raise Conflict("이미 견적서를 만들어 취소할 수 없습니다.")
        # 사유를 적는 창이 생기기 전에 열어 둔 화면은 사유를 보내지 않는다.
        reason = read_cancel_reason(data.get("reason", ""))
    if before != canceled:
        db.execute("UPDATE quote SET canceled=%s,cancel_reason=%s WHERE id=%s", (canceled, reason, qid))
        if record is not None:
            record(db, "quote", qid, "cancel" if canceled else "resume")


def save_memo(db, data, *, record=None):
    documents.save_memo(db, "quote", data["quote"], data, lock=lock_open_quote, record=record)


def item_changes(current, seen):
    """화면이 읽은 뒤에 바뀐 품목의 칸 이름과 지금 값. current에는 이번에 저장하는 칸만 있다."""
    def tidy(before):
        array = dict(zip(("array_none", "array_cols", "array_rows"), item_array(before)))
        return {**before, **array}

    def pair(w, h):
        return "빈칸" if current[w] is None else f"{shown(current[w])}×{shown(current[h])}"

    changed = changed_fields(current, seen, tidy)
    changes = [f"구분: {current['type']}"] if "type" in changed else []
    if any(key.startswith("array_") for key in changed):
        changes.append(f"ARRAY: {'없음' if current['array_none'] else pair('array_cols', 'array_rows')}")
    if any(key.startswith("kit_") for key in changed):
        changes.append(f"KIT 크기: {pair('kit_width', 'kit_height')}")
    return changes


def edit_item(db, qid, data, *, authorize=None, record=None):
    """품목과 그 제품을 고친다. 화면이 읽은 뒤에 어느 하나라도 바뀌었으면 둘 다 저장하지 않는다."""
    seen, kind, (none, cols, rows), (width, height) = read_seen(data), item_type(data), item_array(data), kit_size(data)
    with db.cursor(row_factory=dict_row) as cursor:
        item = cursor.execute("""SELECT product_id,combo_id,type,array_none,array_cols,array_rows,kit_width,kit_height
                                 FROM quote_item WHERE id=%s AND quote_id=%s""", (data["item"], qid)).fetchone()
    if not item:
        raise Conflict(ITEM_GONE)
    pid, alone = item["product_id"], item["combo_id"] is None
    product = products.lock_product(db, pid)
    # 품목만 저장할 때는 제품 필드를 생략한다. 기존 전체 양식도 실제 차이가 있을 때만 쓴다.
    whole = bool(product.keys() & data.keys())
    values = products.read_values(data) if whole else product
    if alone:
        check_single_size({**data, **values, "kit_width": data.get("kit_width", item["kit_width"])})
    # 반복 제품의 값을 고치면 제품 창이 구분을 수정으로 바꿔 보낸다. 여기서는 받은 구분을 그대로 저장한다.
    wanted = {"array_none": none, "array_cols": cols, "array_rows": rows, **({"type": kind} if kind else {})}
    # 조합한 품목의 KIT 크기는 조합에서 고친다. 원래 적은 크기는 조합을 풀 때까지 그대로 둔다.
    size = {"kit_width": width, "kit_height": height} if "kit_width" in data else {}
    if alone:
        wanted.update(size)
    current = {key: item[key] for key in wanted}
    if values != product and authorize is not None:
        authorize("products")
    # 보낸 값이 모두 이미 들어 있으면 답을 받지 못해 다시 보낸 것이므로 거절하지 않는다. 일부만 같으면 다른 사람이 먼저 바꾼 것일 수 있어 보낸 쪽을 모두 견준다.
    resent = values == product and wanted == current
    changes = [] if resent else [*(products.changes_since(product, seen) if whole else ()), *item_changes(current, seen)]
    # 화면을 연 뒤에 조합했으면 새로 적은 KIT 크기는 저장할 곳이 없다.
    if not alone and seen.get("combo_id") is None and any(value not in (item[key], seen.get(key)) for key, value in size.items()):
        changes.append("조합: 다른 제품과 묶음")
    if changes:
        raise changed_first("제품을", changes)
    if values != product:
        products.write_product_fields(db, pid, values, record=record)
    if wanted != current:
        db.execute(f"UPDATE quote_item SET {','.join(f'{key}=%s' for key in wanted)} WHERE id=%s", (*wanted.values(), data["item"]))
        if record is not None:
            record(db, "quote", qid, "item_edit", related=data["item"])


def update_item(db, data, *, authorize=None, record=None):
    """요청의 품목을 추가·등록·수정·삭제한다. 제품을 만들거나 제품 값을 바꿀 때만 authorize로 제품 권한을 확인한다."""
    qid = data["quote"]
    pid = data.get("product")
    owner = lock_open_quote(db, qid)
    action = data["action"]
    if action in ("remove", "update") and type(data["item"]) is not int:
        raise ValueError
    if action == "remove":
        if not db.execute("DELETE FROM quote_item WHERE id=%s AND quote_id=%s", (data["item"], qid)).rowcount:
            raise Conflict(ITEM_GONE)
        if record is not None:
            record(db, "quote", qid, "item_remove", related=data["item"])
        # 하나만 남은 조합은 푼다.
        kits.release_incomplete_combos(db, qid)
        return
    if action == "update":
        return edit_item(db, qid, data, authorize=authorize, record=record)
    # 등록된 제품을 추가할 때 ARRAY를 보내지 않으면 1×1로 시작한다.
    array = (False, 1, 1) if action == "add" and "array_none" not in data else item_array(data)
    kit = kit_size(data)
    if action == "create":
        # 견적요청에서 등록한 제품은 키트를 만들지 않는다.
        check_single_size(data)
        pid = products.insert_product(db, owner, product_name(data), product_specs(data), product_note(data),
                                      copy=data.get("copy") is True, authorize=authorize, record=record)
    elif action == "add" and type(pid) is int:
        product = db.execute("SELECT name,width FROM product WHERE id=%s AND customer_id=%s FOR SHARE", (pid, owner)).fetchone()
        if not product:
            raise ValueError
        check_single_size({**data, "name": product[0], "width": product[1]})
    else:
        raise ValueError
    # 제품 창에서 고른 구분이 없으면 찾아 넣은 제품은 반복, 새 제품은 신규다. 메일에 적힌 구분은 쓰지 않는다.
    item_id, = db.execute("""INSERT INTO quote_item(quote_id,product_id,array_none,array_cols,array_rows,kit_width,kit_height,type)
                  VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
               (qid, pid, *array, *kit, item_type(data) or ("반복" if action == "add" else "신규"))).fetchone()
    if record is not None:
        record(db, "quote", qid, "item_add", related=item_id)


def save_combo(db, data, *, record=None):
    """품목의 조합은 KIT 서비스가 저장한다. 여기서는 취소하지 않은 요청인지 잠가 확인한다."""
    kits.save_combo(db, data, lock_open_quote=lock_open_quote, record=record)


def list_items(db):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(f"SELECT i.* FROM quote_item i ORDER BY {ITEM_ORDER}").fetchall()


def deletion_info(db, rid, *, lock=False):
    clause = " FOR UPDATE" if lock else ""
    with db.cursor(row_factory=tuple_row) as cursor:
        if not cursor.execute(f"SELECT 1 FROM quote WHERE id=%s{clause}", (rid,)).fetchone():
            return None
        links = [{"kind": "estimates", "id": row[0]}
                 for row in cursor.execute("SELECT id FROM estimate WHERE quote_id=%s", (rid,))]
        count = cursor.execute("SELECT count(*) FROM quote_item WHERE quote_id=%s", (rid,)).fetchone()[0]
    return {"links": links, "count": count}


def _remove(db, rid):
    db.execute("DELETE FROM quote_item WHERE quote_id=%s", (rid,))
    db.execute("DELETE FROM quote WHERE id=%s", (rid,))


def delete_quote(db, rid, count, *, record=None):
    return documents.delete_document(db, "quote", rid, count, inspect=deletion_info, remove=_remove, record=record)
