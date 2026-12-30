"""제품 데이터 소유자. Flask 없이 호출자의 연결·권한·이력 문맥을 사용한다."""
import re
from psycopg.rows import dict_row, tuple_row
from backend.common import documents
from backend.common.documents import MAX_TEXT, Conflict, Invalid, changed_fields, changed_first, read_seen, shown

MAX_INTEGER = 9007199254740991  # 브라우저가 정확히 다루는 가장 큰 정수

BASIC_SPECS = ("material", "layers", "thickness", "cu_inner", "cu_outer",
               "psr_top", "psr_bottom", "silk_top", "silk_bottom", "finish", "width", "height")
DETAIL_SPECS = ("drill_holes", "min_drill", "min_line", "min_gap", "vcut", "via")
PRODUCT_SPECS = BASIC_SPECS + DETAIL_SPECS
MODEL_FIELDS = ("name", "note", *PRODUCT_SPECS)
FIELD_NAMES = dict(zip(MODEL_FIELDS, ("제품명", "특이사항", "재질", "층수", "두께", "내층 동박", "외층 동박", "PSR TOP", "PSR BOT", "SILK TOP", "SILK BOT",
                                       "표면처리", "가로", "세로", "드릴 타수", "최소드릴", "최소회로", "최소간격", "Vcut", "비아공법"), strict=True))
ITEM_TYPES = ("신규", "반복", "수정")
ITEM_GONE = "다른 화면에서 삭제한 제품입니다. 새로고침해 확인해 주세요."


def dimensions(data):
    w, h = data["width"], data["height"]
    if any(type(v) not in (float, int) or not 0 < v < float("inf") for v in (w, h)):
        raise Invalid("가로와 세로 크기를 모두 0보다 크게 입력해 주세요.")
    return w, h


def product_specs(data):
    """PRODUCT_SPECS의 저장값을 만든다. 보내지 않은 값과 빈칸은 미입력(None)이다."""
    specs = {key: data.get(key) for key in PRODUCT_SPECS}
    numbers = ("layers", "thickness", "width", "height", "drill_holes", "min_drill")
    for key in PRODUCT_SPECS:
        value = specs[key]
        if key in numbers or value is None:
            continue
        if not isinstance(value, str) or len(value.strip()) > 100:
            raise Invalid("사양은 100자 이내로 입력해 주세요.")
        specs[key] = value.strip() or None
    layers, thickness = specs["layers"], specs["thickness"]
    if layers is not None and (type(layers) is not int or not 1 <= layers <= MAX_INTEGER):
        raise Invalid("층수는 1 이상의 정수로 입력해 주세요.")
    if thickness is not None and (type(thickness) not in (float, int) or not 0 < thickness < float("inf")):
        raise Invalid("두께는 0보다 크게 입력해 주세요.")
    if specs["width"] is not None or specs["height"] is not None:
        dimensions(data)
    # 단위 oz는 화면과 견적서에서 붙인다. 내층이 없는 2층 이하는 내층 동박을 저장하지 않는다.
    for key in ("cu_inner", "cu_outer"):
        specs[key] = re.sub(r"\s*oz$", "", specs[key] or "", flags=re.IGNORECASE) or None
    if layers is not None and layers <= 2:
        specs["cu_inner"] = None
    holes, drill = specs["drill_holes"], specs["min_drill"]
    if holes is not None and (type(holes) is not int or not 0 <= holes <= MAX_INTEGER):
        raise Invalid("드릴 타수는 0 이상의 정수로 입력해 주세요.")
    if drill is not None and (type(drill) not in (float, int) or not 0 < drill < float("inf")
                              or round(drill, 3) != drill):
        raise Invalid("최소드릴은 0보다 큰 수를 소수 셋째 자리까지 입력해 주세요.")
    return specs


def product_name(data):
    name = data["name"]
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise Invalid("제품명을 100자 이내로 입력해 주세요.")
    return name.strip()


def product_note(data):
    note = data.get("note")
    if note is None:
        return None
    if not isinstance(note, str) or len(note := note.replace("\r\n", "\n").strip()) > MAX_TEXT:
        raise Invalid(f"특이사항은 {MAX_TEXT}자 이내로 입력해 주세요.")
    return note or None


def item_type(data):
    """제품 창이 보여 준 구분. 보내지 않았으면 None이다."""
    value = data.get("type")
    if value is not None and value not in ITEM_TYPES:
        raise ValueError
    return value


def insert_product(db, owner, name, specs, note, code=None, *, copy=False, authorize=None, record=None):
    if authorize is not None:
        authorize("products")
    pid = db.execute("SELECT nextval(pg_get_serial_sequence('product','id'))").fetchone()[0]
    if code is None:
        # 예전에 직접 적은 코드와 겹치면 뒤에 번호를 더 붙인다.
        base = code = f"P-{pid:04}"
        extra = 1
        while db.execute('SELECT 1 FROM product WHERE customer_id=%s AND lower(code COLLATE "C")=lower(%s)',
                         (owner, code)).fetchone():
            extra += 1
            code = f"{base}-{extra}"
    db.execute(f"""INSERT INTO product(id,customer_id,code,name,note,{",".join(PRODUCT_SPECS)})
                   OVERRIDING SYSTEM VALUE VALUES(%s,%s,%s,%s,%s{",%s" * len(PRODUCT_SPECS)})""",
               (pid, owner, code, name, note, *(specs[key] for key in PRODUCT_SPECS)))
    if record is not None:
        record(db, "product", pid, "copy" if copy else "create")
    return pid


def write_product_fields(db, pid, values, action="edit", *, record=None):
    """검사한 제품 필드만 정규화된 값 그대로 저장한다."""
    fields = [key for key in MODEL_FIELDS if key in values]
    assignments = ",".join(f"{key}=%s" for key in fields)
    row = db.execute(f"UPDATE product SET {assignments} WHERE id=%s RETURNING old.* IS DISTINCT FROM new.*",
                     (*(values[key] for key in fields), pid)).fetchone()
    if not row:
        raise ValueError
    if row[0] and record is not None:
        record(db, "product", pid, action)


def lock_product(db, pid, fields=MODEL_FIELDS):
    """제품을 잠그고 지금 값을 읽는다."""
    with db.cursor(row_factory=dict_row) as cursor:
        product = cursor.execute(f"SELECT {','.join(fields)} FROM product WHERE id=%s FOR UPDATE", (pid,)).fetchone()
    if not product:
        raise Conflict(ITEM_GONE)
    return product


def read_values(data):
    """제품 창이 보낸 제품의 저장값. MODEL_FIELDS와 이름이 같다."""
    return {"name": product_name(data), "note": product_note(data), **product_specs(data)}


def changes_since(current, seen, tidy=read_values):
    """화면이 읽은 뒤에 바뀐 제품의 칸 이름과 지금 값."""
    return [f"{FIELD_NAMES[key]}: {shown(current[key])}" for key in changed_fields(current, seen, tidy)]


def update_specs(db, data, *, record=None):
    """제품의 사양과 특이사항을 저장한다. 화면이 읽은 뒤에 바뀐 제품은 저장하지 않는다."""
    def read(source):
        return {"note": product_note(source), **product_specs(source)}

    pid, values, seen = data["product"], read(data), read_seen(data)
    if type(pid) is not int:
        raise ValueError
    current = lock_product(db, pid, values)
    # 저장할 값이 이미 들어 있으면 답을 받지 못해 다시 보낸 것이므로 거절하지 않는다.
    if values == current:
        return
    changes = changes_since(current, seen, read)
    if changes:
        raise changed_first("제품을", changes)
    write_product_fields(db, pid, values, record=record)


def save_size(db, data, *, record=None):
    w, h = dimensions(data)
    pid = data["product"]
    if type(pid) is not int:
        raise ValueError
    write_product_fields(db, pid, {"width": w, "height": h}, "resize", record=record)


def model_edits(product, before, spec):
    """잠근 제품에 이 발주에서 반영할 항목만 계산한다."""
    # 예전 자료의 공백이나 단위가 저장 형식에 맞춰 정리된 것은 수정으로 세지 않는다.
    edits = {}
    for key in MODEL_FIELDS:
        old = before.get(key)
        if isinstance(old, str):
            old = old.replace("\r\n", "\n").strip()
            if key in ("cu_inner", "cu_outer"):
                old = re.sub(r"\s*oz$", "", old, flags=re.IGNORECASE)
            old = old or None
        if spec[key] != old:
            edits[key] = spec[key]
    # 2층 이하에서 입력이 막힌 내층 동박은 직접 지운 값이 아니다.
    if spec["layers"] is not None and spec["layers"] <= 2:
        edits.pop("cu_inner", None)
    if not edits:
        return {}
    merged = {**product, **edits}
    checked = read_values(merged)
    # 층수가 바뀌면 내층 동박도 최종 층수에 맞춘다.
    if "layers" in edits and checked["layers"] in (1, 2):
        edits["cu_inner"] = None
    return {key: checked[key] for key in edits if checked[key] != product[key]}


def list_products(db):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute('SELECT * FROM product ORDER BY lower(code COLLATE "C"),customer_id').fetchall()



_DELETION_CHECKS = [
        ("kits", "SELECT kit_id FROM kit_product WHERE product_id=%s"),
        ("quotes", """SELECT DISTINCT i.quote_id FROM quote_item i JOIN quote q ON q.id=i.quote_id
                      WHERE i.product_id=%s AND q.stage IN ('접수','분석 중')"""),
        ("estimates", """SELECT DISTINCT i.quote_id FROM quote_item i JOIN quote q ON q.id=i.quote_id
                         WHERE i.product_id=%s AND q.stage NOT IN ('접수','분석 중')"""),
        ("estimates", """SELECT DISTINCT estimate_id FROM estimate_item
                         WHERE parts @> jsonb_build_array(jsonb_build_object('product', %s::bigint))"""),
        ("estimates", """SELECT DISTINCT estimate_id FROM (SELECT id AS estimate_id,sheet FROM estimate
                             UNION ALL SELECT estimate_id,sheet FROM estimate_revision) s
                         WHERE sheet->'rows' @> jsonb_build_array(jsonb_build_object('product', %s::bigint))"""),
        ("orders", "SELECT DISTINCT order_id FROM order_model WHERE product_id=%s ORDER BY 1")]


def deletion_info(db, rid, *, lock=False):
    clause = " FOR UPDATE" if lock else ""
    with db.cursor(row_factory=tuple_row) as cursor:
        if not cursor.execute(f"SELECT 1 FROM product WHERE id=%s{clause}", (rid,)).fetchone():
            return None
        links = dict.fromkeys((target, ref) for target, sql in _DELETION_CHECKS
                              for ref, in cursor.execute(sql, (rid,) * sql.count("%s")))
    return {"links": [{"kind": kind, "id": ref} for kind, ref in links], "count": 0}


def _remove(db, rid):
    db.execute("DELETE FROM product WHERE id=%s", (rid,))


def delete_product(db, rid, count, *, record=None):
    return documents.delete_document(db, "product", rid, count, inspect=deletion_info, remove=_remove, record=record)
