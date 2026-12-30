"""견적요청과 품목의 데이터 소유자. 연결과 트랜잭션은 호출자가 소유하고 권한과 이력은 넘겨받는다."""
from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb

from backend.common import documents
from backend.common.analysis import EVIDENCE, ITEM_SPECS, lock_sources
from backend.common.documents import Conflict, changed_fields, changed_first, read_cancel_reason, read_seen, shown
from backend.customers import service as customers
from backend.kits import service as kits
from backend.kits.service import check_single_size, item_array, kit_size
from backend.products import service as products
from backend.products.service import ITEM_GONE, item_type
from mail_store import incoming_sender, lock_incoming

# 조합한 품목은 가장 먼저 추가한 품목의 자리에 붙여 놓는다.
ITEM_ORDER = "min(i.id) OVER (PARTITION BY i.quote_id,coalesce(i.combo_id,-i.id)),i.id"


def receive(db, mid, customer_id, *, contact=False, person=None, record=None):
    """받은 메일을 견적요청으로 접수하고 번호를 돌려준다. 이미 접수했으면 그 요청의 번호다.

    person은 화면에서 고른 담당자다. contact면 보낸 사람을 고객사의 담당자로 함께 저장하고 그 담당자를 잇는다."""
    lock_incoming(db, mid)
    found = db.execute("SELECT id FROM quote WHERE mid=%s", (mid,)).fetchone()
    if found:
        if db.execute("SELECT canceled FROM quote WHERE id=%s", found).fetchone()[0]:
            raise Conflict("이미 접수한 메일입니다. 취소된 견적을 재개해 주세요.")
        return found[0]
    if db.execute("SELECT 1 FROM order_mail WHERE mid=%s", (mid,)).fetchone():
        raise Conflict("이미 수주에 이어진 메일이라 견적요청으로 등록할 수 없습니다. 새로고침해 확인해 주세요.")
    customers.open_customer(db, customer_id)
    if person is not None:
        customers.choose_contact(db, customer_id, person)
    qid = db.execute("INSERT INTO quote(mid,customer_id,party) VALUES(%s,%s,%s) RETURNING id",
                      (mid, customer_id, Jsonb(customers.party(db, customer_id)))).fetchone()[0]
    if record is not None:
        record(db, "quote", qid, "receive", related=mid)
    if contact:
        name, address = incoming_sender(db, mid)
        customers.save_contact(db, customer_id, name, address, record=record)
        person = customers.contact_at(db, customer_id, address)
    if person is not None:
        db.execute("UPDATE quote SET contact_id=%s,party=%s WHERE id=%s", (person, Jsonb(customers.party(db, customer_id, person)), qid))
    return qid


def register(db, data, *, record=None):
    """고객사의 번호나 이름으로 접수한다. 화면은 다시 읽어 확인하므로 번호를 돌려주지 않는다.

    이미 접수한 메일이면 고객사와 담당자가 저장된 것과 같을 때만 성공이다. 답을 받지 못해 다시 보낸 것은 거절하지 않고, 먼저 접수한 사람과 다르게 고른 것은 알린다."""
    owner, contact, person = data["customer"], data.get("contact", False), data.get("contact_id")
    if type(owner) is int:
        # 화면은 번호를 보낸다. 이름은 그사이 고쳤거나 다른 고객사가 쓰고 있을 수 있다.
        if not customers.get_customer(db, owner, lock=True):
            raise Conflict("다른 화면에서 삭제한 고객사입니다. 새로고침해 확인해 주세요.")
    elif isinstance(owner, str):
        owner = customers.find_customer(db, owner)
    else:
        raise ValueError
    if not owner or type(contact) is not bool or contact and person is not None:
        raise ValueError
    qid = receive(db, data["id"], owner, contact=contact, person=person, record=record)
    if contact:
        _, address = incoming_sender(db, data["id"])
        # 저장하려던 주소가 담당자로 없으면 0이다. 누구를 고른 것과도, 고르지 않은 것과도 다르다.
        person = customers.contact_at(db, owner, address) or (0 if address.strip() else None)
    number, *saved, name = db.execute("""
        SELECT q.number,q.customer_id,q.contact_id,c.name FROM quote q JOIN customer c ON c.id=q.customer_id WHERE q.id=%s
    """, (qid,)).fetchone()
    if saved != [owner, person]:
        raise Conflict(f"이미 견적 {number or f"초안 #{qid}"}, 고객사 {name}의 요청으로 접수한 메일입니다. 고른 고객사나 담당자와 달라 저장하지 않았습니다. 새로고침해 확인해 주세요.")


def lock_quote(db, qid):
    """상태 변경, 품목 저장, 견적서 생성이 같은 견적요청 행을 차례로 사용하게 한다."""
    if type(qid) is not int:
        raise ValueError
    quote = db.execute("SELECT customer_id,canceled,stage FROM quote WHERE id=%s FOR UPDATE", (qid,)).fetchone()
    if not quote:
        raise ValueError
    if quote[2] not in ("접수", "분석 중"):
        raise Conflict("이미 영업에 인계한 견적입니다. 영업 단계에서 처리해 주세요.")
    return quote[:2]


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
    if canceled and db.execute("SELECT 1 FROM quote_revision WHERE quote_id=%s", (qid,)).fetchone():
        raise Conflict("발행 이력이 있는 견적은 취소할 수 없습니다.")
    reason = ""
    if canceled:
        if before:
            raise Conflict("이미 취소한 견적요청입니다. 새로고침해 확인해 주세요.")
        reason = read_cancel_reason(data.get("reason", ""))
    if before != canceled:
        db.execute("UPDATE quote SET canceled=%s,cancel_reason=%s,version=version+1 WHERE id=%s", (canceled, reason, qid))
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


def apply_analysis_defaults(db, pid, kind, spec, *, selected=False, record=None):
    """분석 확정 시에만 호출한다. 명칭과 요청별 특이사항은 제품에 반영하지 않는다."""
    if kind == "신규" or kind in ("반복", "수정") and selected is True:
        products.write_product_fields(db, pid, {key: spec[key] for key in products.PRODUCT_SPECS}, record=record)


def edit_item(db, qid, data, *, record=None):
    """요청을 잠근 뒤 해당 품목의 사양과 배열을 한 번에 저장한다."""
    seen, kind, (width, height) = read_seen(data), item_type(data), kit_size(data)
    with db.cursor(row_factory=dict_row) as cursor:
        item = cursor.execute("""SELECT spec,combo_id,type,array_none,array_cols,array_rows,kit_width,kit_height
                                 FROM quote_item WHERE id=%s AND quote_id=%s""", (data["item"], qid)).fetchone()
    if not item:
        raise Conflict(ITEM_GONE)
    none, cols, rows = item_array(data if {"array_none", "array_cols", "array_rows"} & data.keys() else item)
    spec = {key: item["spec"][key] for key in products.MODEL_FIELDS}
    alone = item["combo_id"] is None
    whole = bool(spec.keys() & data.keys())
    values = products.read_values({**spec, **data}) if whole else spec
    if alone:
        check_single_size({**values, "array_none": none, "kit_width": data.get("kit_width", item["kit_width"])})
    # 반복 제품의 값을 고치면 제품 창이 구분을 수정으로 바꿔 보낸다. 여기서는 받은 구분을 그대로 저장한다.
    wanted = {"array_none": none, "array_cols": cols, "array_rows": rows, **({"type": kind} if kind else {})}
    # 조합한 품목의 KIT 크기는 조합에서 고친다. 원래 적은 크기는 조합을 풀 때까지 그대로 둔다.
    size = {"kit_width": width, "kit_height": height} if "kit_width" in data else {}
    if alone:
        wanted.update(size)
    current = {key: item[key] for key in wanted}
    # 보낸 값이 모두 이미 들어 있으면 답을 받지 못해 다시 보낸 것이므로 거절하지 않는다. 일부만 같으면 다른 사람이 먼저 바꾼 것일 수 있어 보낸 쪽을 모두 견준다.
    resent = values == spec and wanted == current
    changes = [] if resent else [*(products.changes_since(spec, seen) if whole else ()), *item_changes(current, seen)]
    # 화면을 연 뒤에 조합했으면 새로 적은 KIT 크기는 저장할 곳이 없다.
    if not alone and seen.get("combo_id") is None and any(value not in (item[key], seen.get(key)) for key, value in size.items()):
        changes.append("조합: 다른 제품과 묶음")
    if changes:
        raise changed_first("품목을", changes)
    if values != spec or wanted != current:
        if values != spec:
            wanted["spec"] = Jsonb(values)
        db.execute(f"UPDATE quote_item SET {','.join(f'{key}=%s' for key in wanted)} WHERE id=%s", (*wanted.values(), data["item"]))
        if record is not None:
            record(db, "quote", qid, "item_edit", related=data["item"])


def lock_editable_items(db, qid):
    owner = lock_open_quote(db, qid)
    if reanalysis_items(db, qid) or db.execute("SELECT 1 FROM quote_item WHERE quote_id=%s AND confirmed_at IS NOT NULL", (qid,)).fetchone():
        raise Conflict("이미 의뢰한 품목의 사양은 변경할 수 없습니다.")
    return owner


def update_item(db, data, *, authorize=None, record=None):
    """요청의 품목을 추가·등록·수정·삭제한다. 제품을 만들 때만 authorize로 제품 권한을 확인한다."""
    qid = data["quote"]
    pid = data.get("product")
    action = data["action"]
    lock_open_quote(db, qid)
    pending = reanalysis_items(db, qid)
    if pending:
        lock_review(db, data)
        if action != "update" or type(data.get("item")) is not int or data["item"] not in assigned(pending):
            raise Conflict("재분석을 요청한 품목만 수정할 수 있습니다.")
        edit_item(db, qid, data, record=record)
        db.execute("UPDATE quote SET version=version+1 WHERE id=%s", (qid,))
        return
    owner = lock_editable_items(db, qid)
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
        return edit_item(db, qid, data, record=record)
    # 등록된 제품을 추가할 때 ARRAY를 보내지 않으면 1×1로 시작한다.
    array = (False, 1, 1) if action == "add" and not {"array_none", "array_cols", "array_rows"} & data.keys() else item_array(data)
    kit = kit_size(data)
    if action == "create":
        # 견적요청에서 등록한 제품은 키트를 만들지 않는다.
        check_single_size(data)
        spec = products.read_values(data)
        pid = products.insert_product(db, owner, spec["name"], spec, spec["note"],
                                      copy=data.get("copy") is True, authorize=authorize, record=record)
    elif action == "add" and type(pid) is int:
        with db.cursor(row_factory=dict_row) as cursor:
            product = cursor.execute(f"""SELECT {','.join(products.MODEL_FIELDS)} FROM product
                                         WHERE id=%s AND customer_id=%s FOR SHARE""", (pid, owner)).fetchone()
        if not product:
            raise ValueError
        spec = products.read_values({**product, **data}) if product.keys() & data.keys() else product
        check_single_size({**data, **spec})
    else:
        raise ValueError
    # 제품 창에서 고른 구분이 없으면 찾아 넣은 제품은 반복, 새 제품은 신규다. 메일에 적힌 구분은 쓰지 않는다.
    item_id, = db.execute("""INSERT INTO quote_item(quote_id,product_id,array_none,array_cols,array_rows,kit_width,kit_height,type,spec)
                  VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
               (qid, pid, *array, *kit, item_type(data) or ("반복" if action == "add" else "신규"), Jsonb(spec))).fetchone()
    if record is not None:
        record(db, "quote", qid, "item_add", related=item_id)


def save_combo(db, data, *, record=None):
    """품목의 조합은 KIT 서비스가 저장한다. 여기서는 취소하지 않은 요청인지 잠가 확인한다."""
    kits.save_combo(db, data, lock_open_quote=lock_editable_items, record=record)


# 의뢰 전에는 품목별 검토 결과만 저장한다. 제품 갱신과 확정은 전 품목을 다시 확인한 뒤 한 번에 한다.
def reanalysis_items(db, qid):
    return db.execute("SELECT reanalysis FROM quote WHERE id=%s", (qid,)).fetchone()[0]


def assigned(pending):
    return [p["item"] for p in pending if p["state"] == "분석"]


def lock_review(db, data):
    qid = data["quote"]
    owner = lock_open_quote(db, qid)
    version, = db.execute("SELECT review_version FROM quote WHERE id=%s", (qid,)).fetchone()
    if type(data.get("version")) is not int or data["version"] != version:
        raise Conflict("다른 화면에서 요청을 먼저 바꿨습니다. 새로고침 후 품목을 확인해 주세요.")
    return owner


def review_items(db, qid=None):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(f"""
            SELECT i.*,q.review_version,CASE WHEN i.type='신규' THEN e.source END AS available_source
            FROM quote_item i JOIN quote q ON q.id=i.quote_id
            LEFT JOIN quote_combo c ON c.id=i.combo_id
            LEFT JOIN LATERAL (
                SELECT jsonb_build_object('kind',kind,'id',id) AS source FROM ({EVIDENCE}) proof
                WHERE proof.product_id=i.product_id AND proof.specs=({ITEM_SPECS})
                ORDER BY kind DESC,id LIMIT 1
            ) e ON i.type='신규'
            WHERE NOT i.sales_removed {'AND i.quote_id=%s' if qid is not None else ''} ORDER BY {ITEM_ORDER}
        """, (qid,) if qid is not None else ()).fetchall()


def review_item(db, data, *, record=None):
    qid, iid, decision = data["quote"], data["item"], data["decision"]
    selected = data.get("update_product", False)
    if type(iid) is not int or type(selected) is not bool or decision not in ("분석", "완료", "불필요", "승계"):
        raise ValueError
    lock_review(db, data)
    pending = reanalysis_items(db, qid)
    if pending:
        if iid not in assigned(pending) or decision == "불필요":
            raise Conflict("재분석을 요청한 품목만 분석해 주세요.")
        db.execute("UPDATE quote SET version=version+1 WHERE id=%s", (qid,))
    item = next((i for i in review_items(db, qid) if i["id"] == iid), None)
    if not item:
        raise Conflict(ITEM_GONE)
    new = item["type"] == "신규"
    if new and decision == "불필요":
        raise Conflict("신규 품목은 최초 분석을 생략할 수 없습니다.")
    if selected and (new or decision != "완료"):
        raise Conflict("반복·수정 품목의 분석을 마칠 때만 제품 기본 사양 갱신을 선택할 수 있습니다.")
    source = None
    if decision == "승계":
        source = item["available_source"]
        if not source:
            raise Conflict("이어 쓸 신규 분석 완료 근거가 없습니다.")
        seen = data.get("source")
        if not isinstance(seen, dict) or type(seen.get("id")) is not int or seen != source:
            raise Conflict("승계 근거가 바뀌었습니다. 근거를 다시 확인해 주세요.")
        lock_sources(db, [source])
        current = next(i for i in review_items(db, qid) if i["id"] == iid)
        if current["available_source"] != source:
            raise Conflict("승계 근거가 바뀌었습니다. 근거를 다시 확인해 주세요.")
    db.execute("""UPDATE quote_item SET analysis_required=%s,analysis_result=%s,analysis_source=%s,
                      update_product=%s,confirmed_at=NULL WHERE id=%s""",
               (decision in ("분석", "완료"), decision, Jsonb(source) if source else None, selected, iid))
    if record is not None:
        record(db, "quote", qid, "item_review", related=iid)


def default_conflicts(items):
    """의뢰할 신규 분석 중 제품 기본값이 다른 그룹과 차이 나는 필드만 찾는다."""
    groups = {}
    for item in items:
        if (item["product_id"] is not None and item["type"] == "신규" and item["analysis_required"]
                and item["analysis_result"] == "완료" and not item["confirmed_at"]):
            groups.setdefault((item["quote_id"], item["product_id"]), []).append(item)
    for group in groups.values():
        if len(group) > 1:
            fields = [k for k in products.PRODUCT_SPECS if len({i["spec"][k] for i in group}) > 1]
            if fields:
                yield group, fields


def selected_defaults(items, choices):
    """충돌하지 않는 신규는 자동 반영한다. 충돌하는 제품마다 의뢰자가 품목 하나를 고른다."""
    if not isinstance(choices, list) or any(type(i) is not int for i in choices):
        raise ValueError
    remaining = set(choices)
    if len(remaining) != len(choices):
        raise Conflict("제품별로 기본 사양을 한 번만 선택해 주세요.")
    selected = {i["id"] for i in items if i["type"] == "신규" and i["analysis_result"] == "완료"}
    for group, _ in default_conflicts(items):
        ids = {i["id"] for i in group}
        chosen = ids & remaining
        if len(chosen) != 1:
            raise Conflict(f"‘{group[0]['spec']['name']}’ 제품의 기본 사양으로 사용할 품목 하나를 선택해 주세요.")
        selected.difference_update(ids - chosen)
        remaining.difference_update(chosen)
    if remaining:
        raise Conflict("기본 사양 선택 대상이 바뀌었습니다. 새로고침 후 다시 선택해 주세요.")
    return selected


def confirm_items(db, data, *, record=None, authorize=None):
    owner = lock_review(db, data)
    qid = data["quote"]
    outstanding = reanalysis_items(db, qid)
    only = assigned(outstanding) if outstanding else None
    rows = db.execute("""SELECT product_id,analysis_source FROM quote_item
                         WHERE quote_id=%s AND NOT sales_removed AND (%s::int[] IS NULL OR id=ANY(%s))
                         ORDER BY id""", (qid, only, only)).fetchall()
    if not rows:
        raise documents.Invalid("견적요청에 제품을 추가해 주세요.")
    # 다른 요청과 수주에서도 같은 제품을 갱신할 수 있으므로 제품 번호 순으로 잠근다.
    ids = {pid for pid, _ in rows if pid is not None}
    locked = db.execute("""SELECT id FROM product WHERE customer_id=%s AND id=ANY(%s)
                           ORDER BY id FOR UPDATE""", (owner, list(ids))).fetchall()
    # 잠금을 기다리는 동안 원본의 사양·완료 상태가 바뀌거나 모델이 삭제될 수 있다.
    # 검토 때 선택한 원본을 확정까지 보호한 뒤 새 스냅샷에서 일치 여부를 확인한다.
    sources = [source for _, source in rows if source]
    lock_sources(db, sources)
    items = [i for i in review_items(db, qid) if only is None or i["id"] in only]
    if len(locked) != len(ids):
        owned = {pid for pid, in locked}
        names = [f"{i['spec']['name']} (품목 {i['id']})" for i in items if i["product_id"] not in owned]
        raise Conflict("고객사가 다른 제품입니다. " + ", ".join(names))
    defaults = selected_defaults(items, data.get("default_items", []))
    pending, updates = [], {}
    for item in items:
        kind, result, spec = item["type"], item["analysis_result"], item["spec"]
        pid = item["product_id"]
        if result == "완료" and item["analysis_required"] is True:
            if pid is None:
                values = products.read_values(spec)
                pid = products.insert_product(db, owner, values["name"], values, values["note"],
                                              authorize=authorize, record=record)
                db.execute("UPDATE quote_item SET product_id=%s WHERE id=%s", (pid, item["id"]))
                db.execute("""UPDATE quote_item SET analysis_required=true,analysis_result='완료',
                              update_product=%s WHERE id=%s""", (item["update_product"], item["id"]))
            elif item["id"] in defaults or (kind != "신규" and item["update_product"]):
                values = {key: spec[key] for key in products.PRODUCT_SPECS}
                if pid in updates and updates[pid][1] != values:
                    raise Conflict(f"‘{spec['name']}’ 제품에 반영할 사양이 여러 개입니다. 한 가지를 선택해 주세요.")
                updates[pid] = (kind, values)
        elif result == "승계" and kind == "신규" and item["analysis_source"] and item["analysis_source"] == item["available_source"]:
            continue
        elif result != "불필요" or kind == "신규" or item["analysis_required"] is not False:
            pending.append(f"{spec['name']} (품목 {item['id']})")
    if pending:
        raise Conflict("분석 또는 검토가 남은 품목입니다. " + ", ".join(pending))
    for pid, (kind, values) in updates.items():
        apply_analysis_defaults(db, pid, kind, values, selected=True, record=record)
    db.execute("""UPDATE quote_item SET confirmed_at=CURRENT_TIMESTAMP,
                  update_product=CASE WHEN type='신규' THEN id=ANY(%s) ELSE update_product END,
                  initial_done=initial_done OR analysis_result IN ('완료','승계'),
                  analysis_source=coalesce(analysis_source,jsonb_build_object('kind','quote_item','id',id))
                  WHERE quote_id=%s AND NOT sales_removed AND (%s::int[] IS NULL OR id=ANY(%s))""",
               (list(defaults), qid, only, only))
    return outstanding


def list_items(db):
    items = review_items(db)
    for group, fields in default_conflicts(items):
        for item in group:
            item["default_options"] = [
                f"{products.FIELD_NAMES[key]} {item['spec'][key] if item['spec'][key] is not None else '빈칸'}"
                for key in fields]
    for item in items:
        item.update(item.pop("spec"))
    return items


def deletion_info(db, rid, *, lock=False):
    clause = " FOR UPDATE" if lock else ""
    with db.cursor(row_factory=tuple_row) as cursor:
        if not cursor.execute(f"SELECT 1 FROM quote WHERE id=%s{clause}", (rid,)).fetchone():
            return None
        count = cursor.execute("SELECT count(*) FROM quote_item WHERE quote_id=%s AND NOT sales_removed", (rid,)).fetchone()[0]
        links = [{"kind": "orders", "id": oid} for oid, in cursor.execute("""
            SELECT id FROM sales_order WHERE estimate_id=%s
            UNION SELECT order_id FROM order_model WHERE estimate_id=%s ORDER BY 1""", (rid, rid))]
    return {"links": links, "count": count, "blocked": "견적은 삭제할 수 없습니다. 취소를 이용해 주세요."}


def delete_quote(db, rid, count, *, record=None):
    info = deletion_info(db, rid)
    return (409, info) if info else (404, {})
