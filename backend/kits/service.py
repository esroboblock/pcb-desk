"""KIT의 구성·배치·치수·조합. 요청 잠금과 트랜잭션은 상위 호출자가 소유한다."""
from decimal import Decimal
from psycopg.rows import dict_row, tuple_row
from backend.common import documents
from backend.common.documents import Conflict, Invalid, changed_fields, changed_first, read_seen, shown
from backend.products import service as products
from backend.products.service import MAX_INTEGER, dimensions

KIT_GONE = "다른 화면에서 삭제한 키트입니다. 새로고침해 확인해 주세요."


def parts(db, kid):
    return [{"product": p, "quantity": qty} for p, qty in db.execute(
        "SELECT product_id,quantity FROM kit_product WHERE kit_id=%s ORDER BY position", (kid,))]


def kit_snapshot(db, kid):
    name, cols, rows = db.execute("SELECT name,cols,rows FROM kit WHERE id=%s", (kid,)).fetchone()
    parts = db.execute("""SELECT p.name,p.code,i.quantity FROM kit_product i
                          JOIN product p ON p.id=i.product_id WHERE i.kit_id=%s ORDER BY i.position""",
                       (kid,)).fetchall()
    if not name:
        name = parts[0][0] + (f" 외 {len(parts)-1}종" if len(parts)>1 else "")
    composition = ", ".join(f"{code} × {qty}" for _, code, qty in parts)
    return f"K-{kid:04}", name, f"{cols}×{rows} · {composition}"


def validate_grid(cols, rows):
    if any(type(n) is not int or n < 1 for n in (cols, rows)) or not 1 <= cols*rows <= MAX_INTEGER:
        raise Invalid("가로와 세로 개수를 1 이상의 정수로 입력해 주세요.")


def create_product(db, data, owner, code=None, *, authorize=None, record=None):
    """제품과 같은 이름의 키트를 함께 만든다. 코드는 요청 데이터로 받지 않는다."""
    if type(owner) is not int:
        raise ValueError
    name = products.product_name(data)
    cols, rows = (data["cols"], data["rows"]) if "cols" in data or "rows" in data else (1, 1)
    validate_grid(cols, rows)
    specs = products.product_specs(data)
    w, h = specs["width"], specs["height"]
    if w is not None:
        w, h = float(Decimal(str(w)) * cols), float(Decimal(str(h)) * rows)
        if max(w, h) == float("inf"):
            raise ValueError
    pid = products.insert_product(db, owner, name, specs, products.product_note(data), code, authorize=authorize, record=record)
    kid = db.execute("INSERT INTO kit(customer_id,name,cols,rows,width,height) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id",
                     (owner, name, cols, rows, w, h)).fetchone()[0]
    db.execute("INSERT INTO kit_product(customer_id,kit_id,product_id,quantity) VALUES(%s,%s,%s,%s)",
               (owner, kid, pid, cols * rows))
    return pid


def lock_kit(db, kid):
    """키트를 잠그고 고객사와 지금 값을 읽는다."""
    if type(kid) is not int:
        raise ValueError
    with db.cursor(row_factory=dict_row) as cursor:
        kit = cursor.execute("SELECT customer_id,name,cols,rows,width,height FROM kit WHERE id=%s FOR UPDATE", (kid,)).fetchone()
    if not kit:
        raise Conflict(KIT_GONE)
    return kit.pop("customer_id"), {**kit, "items": parts(db, kid)}


def changes_since(db, kid, current, seen):
    """화면이 읽은 뒤에 바뀐 키트의 칸 이름과 지금 값. 함께 적는 가로와 세로는 하나로 알린다."""
    changed = changed_fields(current, seen, lambda before: {**before, "name": before["name"].strip()})
    if not changed:
        return []
    values = (("키트명", ("name",), shown(current["name"])), ("개수", ("cols", "rows"), f"{current['cols']}×{current['rows']}"),
              ("크기", ("width", "height"), f"{shown(current['width'])}×{shown(current['height'])}"),
              ("구성", ("items",), kit_snapshot(db, kid)[2].partition(" · ")[2]))
    return [f"{name}: {value}" for name, keys, value in values if set(keys) & set(changed)]


def save_kit(db, data, *, record=None):
    """키트를 만들거나 고친다. 화면이 읽은 뒤에 바뀐 키트는 저장하지 않는다."""
    w, h = dimensions(data)
    cols, rows = data["cols"], data["rows"]
    validate_grid(cols, rows)
    items = data["items"]
    if not isinstance(items, list) or not items:
        raise ValueError
    if any(not isinstance(i, dict) or type(i["product"]) is not int or
           type(i["quantity"]) is not int or i["quantity"] <= 0 for i in items):
        raise ValueError
    if sum(i["quantity"] for i in items) != cols*rows:
        raise ValueError
    name = data.get("name", "")
    if not isinstance(name, str) or len(name.strip()) > 100:
        raise ValueError
    kid = data.get("id")
    if kid is not None:
        seen = read_seen(data)
        kit_owner, current = lock_kit(db, kid)
        wanted = {"name": name.strip(), "cols": cols, "rows": rows, "width": w, "height": h,
                  "items": [{"product": i["product"], "quantity": i["quantity"]} for i in items]}
        # 저장할 값이 이미 들어 있으면 답을 받지 못해 다시 보낸 것이므로 거절하지 않는다.
        if wanted == current:
            return kid
        changes = changes_since(db, kid, current, seen)
        if changes:
            raise changed_first("키트를", changes)
    owner = db.execute("SELECT customer_id FROM product WHERE id=%s", (items[0]["product"],)).fetchone()
    if not owner or kid is not None and owner[0] != kit_owner:
        raise ValueError
    values = (name.strip(), cols, rows, w, h, owner[0])
    if kid is None:
        kid = db.execute("INSERT INTO kit(name,cols,rows,width,height,customer_id) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id", values).fetchone()[0]
    else:
        db.execute("UPDATE kit SET name=%s,cols=%s,rows=%s,width=%s,height=%s WHERE customer_id=%s AND id=%s", (*values, kid))
        db.execute("DELETE FROM kit_product WHERE kit_id=%s", (kid,))
    with db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO kit_product(kit_id,product_id,quantity,customer_id,position)
            VALUES(%s,%s,%s,%s,%s)
        """, ((kid, i["product"], i["quantity"], owner[0], pos) for pos, i in enumerate(items)))
    if record is not None:
        record(db, "kit", kid, "save")
    return kid


def kit_size(data):
    """KIT 크기는 적은 가로·세로 순서 그대로 저장한다. 둘 다 비우면 미입력이다."""
    w, h = data.get("kit_width"), data.get("kit_height")
    if w is None and h is None:
        return None, None
    if any(type(v) not in (float, int) or not 0 < v < float("inf") for v in (w, h)):
        raise Invalid("KIT 크기는 가로와 세로를 모두 0보다 크게 입력해 주세요.")
    return w, h


def item_array(data):
    """ARRAY 없음 여부와 가로·세로 개수. 없음이 아니고 개수도 없으면 미입력이다."""
    none, cols, rows = data.get("array_none", False), data.get("array_cols"), data.get("array_rows")
    if type(none) is not bool:
        raise ValueError
    if none:
        return True, None, None
    if cols is None and rows is None:
        return False, None, None
    if cols is None or rows is None:
        raise Invalid("ARRAY는 가로와 세로 개수를 모두 입력해 주세요.")
    validate_grid(cols, rows)
    return False, cols, rows


def check_single_size(spec):
    # 단품의 KIT SIZE만 채우면 발주로 불러올 때 그 값을 PCS 크기로 읽는다.
    if spec.get("array_none") and spec.get("kit_width") and not spec.get("width"):
        raise Invalid(f"‘{spec['name']}’ ARRAY가 없는 단품에 KIT 크기를 적으면 PCS 크기도 입력해 주세요.")


def save_combo(db, data, *, lock_open_quote, record=None):
    """요청 품목을 조합하거나 풀고 조합의 KIT 크기를 저장한다. 키트 테이블은 바꾸지 않는다."""
    qid, action = data["quote"], data["action"]
    lock_open_quote(db, qid)
    if action == "create":
        ids = data["items"]
        if not isinstance(ids, list) or any(type(i) is not int for i in ids) or len(set(ids)) != len(ids):
            raise ValueError
        if len(ids) < 2:
            raise Invalid("조합할 제품을 2개 이상 선택해 주세요.")
        items = db.execute("SELECT combo_id,kit_width,kit_height FROM quote_item WHERE quote_id=%s AND id=ANY(%s)",
                           (qid, ids)).fetchall()
        if len(items) != len(ids):
            raise Conflict("다른 화면에서 삭제한 제품이 있습니다. 새로고침해 확인해 주세요.")
        if any(combo is not None for combo, _, _ in items):
            raise Conflict("이미 조합한 제품이 있습니다. 조합을 해제한 뒤 다시 선택해 주세요.")
        sizes = {(w, h) for _, w, h in items}
        size = sizes.pop() if len(sizes) == 1 else (None, None)
        cid = db.execute("INSERT INTO quote_combo(quote_id,kit_width,kit_height) VALUES(%s,%s,%s) RETURNING id",
                         (qid, *size)).fetchone()[0]
        db.execute("UPDATE quote_item SET combo_id=%s WHERE quote_id=%s AND id=ANY(%s)", (cid, qid, ids))
        if record is not None:
            record(db, "quote", qid, "combo_create", related=cid)
        return
    cid = data["combo"]
    if type(cid) is not int or action not in ("size", "release"):
        raise ValueError
    if action == "size":
        done = db.execute("""UPDATE quote_combo SET kit_width=%s,kit_height=%s WHERE id=%s AND quote_id=%s
                             RETURNING old.* IS DISTINCT FROM new.*""", (*kit_size(data), cid, qid)).fetchone()
        if done and not done[0]:
            return
    else:
        done = db.execute("DELETE FROM quote_combo WHERE id=%s AND quote_id=%s", (cid, qid)).rowcount
    if not done:
        raise Conflict("다른 화면에서 해제한 조합입니다. 새로고침해 확인해 주세요.")
    if record is not None:
        record(db, "quote", qid, "combo_" + action, related=cid)


def list_combos(db):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("SELECT * FROM quote_combo ORDER BY id").fetchall()


def list_kits(db):
    with db.cursor(row_factory=dict_row) as cursor:
        kits = {k["id"]: dict(k, items=[]) for k in cursor.execute("SELECT * FROM kit ORDER BY id DESC")}
        for item in cursor.execute("SELECT kit_id, product_id AS product, quantity FROM kit_product ORDER BY kit_id, position"):
            kits[item.pop("kit_id")]["items"].append(item)
    return list(kits.values())



_DELETION_CHECKS = [
        ("estimates", "SELECT estimate_id FROM estimate_item WHERE kit_id=%s"),
        ("orders", "SELECT order_id FROM sales_order_item WHERE kit_id=%s")]


def deletion_info(db, rid, *, lock=False):
    clause = " FOR UPDATE" if lock else ""
    with db.cursor(row_factory=tuple_row) as cursor:
        if not cursor.execute(f"SELECT 1 FROM kit WHERE id=%s{clause}", (rid,)).fetchone():
            return None
        links = [{"kind": target, "id": row[0]} for target, sql in _DELETION_CHECKS
                 for row in cursor.execute(sql, (rid,) * sql.count("%s"))]
        count = cursor.execute("SELECT count(*) FROM kit_product WHERE kit_id=%s", (rid,)).fetchone()[0]
    return {"links": links, "count": count}


def _remove(db, rid):
    db.execute("DELETE FROM kit_product WHERE kit_id=%s", (rid,))
    db.execute("DELETE FROM kit WHERE id=%s", (rid,))


def delete_kit(db, rid, count, *, record=None):
    return documents.delete_document(db, "kit", rid, count, inspect=deletion_info, remove=_remove, record=record)


def release_incomplete_combos(db, qid):
    """요청 품목 삭제 후 하나만 남은 조합 해제. 호출자는 기존 요청 잠금을 유지한다."""
    db.execute("""DELETE FROM quote_combo c WHERE quote_id=%s
                  AND (SELECT count(*) FROM quote_item WHERE combo_id=c.id)<2""", (qid,))
