"""0038 양식의 품목·조합·가격 변환. 저장과 자료 이관 양쪽에서 같은 규칙을 쓴다."""
from collections import defaultdict
from copy import deepcopy

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from backend.common.documents import Invalid
from backend.estimates import sheet
from backend.products.service import ITEM_TYPES, MODEL_FIELDS
from migrations.order_numbers_0015 import pair

SPECS = sheet.COLUMNS[:13]
DIMENSIONS = ("array_none", "array_cols", "array_rows", "kit_width", "kit_height")
TARGETS = ("quote_item", "combo_id", "price_id")


def effective(rows):
    """병합 표시는 유지하고, 실제로 적용되는 문자를 구한다."""
    result = []
    for row in rows:
        cells = dict(row["cells"])
        for column in row.get("merged", ()):
            if result and column in result[-1]:
                cells[column] = result[-1][column]
        result.append(cells)
    return result


def propagate(rows, before):
    """한 수량 행에서 바뀐 사양을 같은 품목 전체에 적용한다."""
    old = {}
    for row, cells in zip(before, effective(before)):
        if row.get("quote_item"):
            old[row["quote_item"]] = cells
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        if row.get("quote_item"):
            groups[row["quote_item"]].append(i)
        elif row.get("item_key"):
            groups[-row["item_key"]].append(i)
    values = effective(rows)
    for item, indices in groups.items():
        if len(indices) < 2:
            continue
        for key in SPECS:
            if key == "array" and rows[indices[0]].get("combo"):
                continue
            different = {values[i].get(key) for i in indices}
            if len(different) < 2:
                continue
            if item in old:
                different.discard(old[item].get(key))
            if len(different) != 1:
                raise Invalid("같은 품목의 가격 줄에 서로 다른 사양을 입력했습니다.")
            value, = different
            for i in indices:
                if not sheet.is_merged(rows[i], key):
                    sheet.put(rows[i], key, value)
    sheet.calculate(rows)


def signature(pid, spec, dimensions):
    return (pid, *(spec.get(k) for k in MODEL_FIELDS if k != "note" and (not pid or k != "name")), *dimensions)


def fetch(db, query, args):
    with db.cursor(row_factory=dict_row) as cursor:
        return {r["id"]: r for r in cursor.execute(query, args)}


def identify(db, qid, rows, items, products, review, legacy, copying):
    """편집 시 명시한 품목을 우선하고 새 줄은 같은 제품·제작 사양에만 붙인다."""
    known = {signature(v["product_id"], v["spec"], [v[k] for k in DIMENSIONS]): i
             for i, v in items.items() if not v["sales_removed"]}
    used = {}
    keys = {}
    for n, row in enumerate(rows):
        if row.get("fee"):
            continue
        pid, iid = row.get("product"), row.get("quote_item")
        if row.get("legacy_price") and not iid and not copying:
            continue
        if legacy and not row.get("cells") and not row.get("merged") and not iid:
            review(n, "품목 사양 확인 필요")
            continue
        if pid and pid not in products:
            if not legacy:
                raise Invalid("이 고객사의 제품을 선택해 주세요.")
            row.pop("quote_item", None)
            review(n, "등록 제품 확인 필요")
            continue
        if iid and (iid not in items or items[iid]["product_id"] != pid):
            if not (legacy or copying):
                raise Invalid("같은 견적의 품목을 선택해 주세요.")
            iid = None
        original = items.get(iid)
        base = original["spec"] if original else products.get(pid, {})
        if row.get("spec"):
            base = row["spec"]
        base = {k: base.get(k) for k in MODEL_FIELDS}
        for field in row.pop("_clear", ()):
            base[field] = None
        kind, values, _, unread = sheet.order_model(rows, n, base)
        spec = {k: values.get(k) for k in MODEL_FIELDS}
        if original:
            spec["note"] = base.get("note")
        if row.get("combo"):
            # 발주용 변환은 조합원의 KIT를 비운다. 견적은 개별 크기와 조합 공통 크기를 별도로 유지한다.
            # 빈 크기도 발행 당시 값이다. 개정 폐기 시 현재 품목에서 다시 읽지 않는다.
            if "item_kit" not in row:
                row["item_kit"] = [original["kit_width"], original["kit_height"]] if original else [None, None]
            values["kit_width"], values["kit_height"] = row["item_kit"]
        dims = tuple(values[k] for k in DIMENSIONS)
        fallback = row.pop("_copied_type", None) or ("반복" if pid else "신규")
        kind = kind if kind in ITEM_TYPES else original["type"] if original else fallback
        key = signature(pid, spec, dims)
        if legacy and any(name != "수량을" for name, _ in unread):
            review(n, "제작 사양 확인 필요")
            row.pop("quote_item", None)
            continue
        if legacy and not pid:
            review(n, "제품 확인 필요")
            key += (n,)
        if legacy and original and key != signature(pid, original["spec"], [original[k] for k in DIMENSIONS]):
            review(n, "기존 품목과 양식의 사양 불일치")
            row.pop("quote_item", None)
            continue
        local = row.pop("item_key", None)
        if local:
            iid = iid or keys.get(local)
        if not iid:
            iid = known.get(key)
            if iid in used and used[iid] != key:
                iid = None
        if iid and iid in used and used[iid] != key:
            raise Invalid("같은 품목의 사양과 ARRAY를 확인해 주세요.")
        if not iid:
            iid, = db.execute("""INSERT INTO quote_item
                (quote_id,product_id,spec,type,array_none,array_cols,array_rows,kit_width,kit_height,sales_removed)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,true) RETURNING id""",
                (qid, pid, Jsonb(spec), kind, *dims)).fetchone()
        known[key] = iid
        used[iid] = key
        if local:
            keys[local] = iid
        row.update(quote_item=iid, spec=spec)
        items[iid] = dict(id=iid, product_id=pid, spec=spec, type=kind, **dict(zip(DIMENSIONS, dims)))
    return set(used)


def check_legacy_groups(rows, review):
    """조합과 단독 표기가 충돌하면 그 조합을 추측하지 않고 사람이 원문을 확인한다."""
    membership = {r.get("quote_item"): None for r in rows if not r.get("combo")}
    for a, b in sheet.combo_blocks(rows):
        ids = frozenset(r.get("quote_item") for r in rows[a:b])
        group = (ids, sheet.text(rows[a], "kit_size"))
        if None in ids or len(ids) != b-a or any(i in membership and membership[i] != group for i in ids):
            for n in range(a, b):
                review(n, "조합 구성 확인 필요")
                rows[n].pop("quote_item", None)
                rows[n]["legacy_price"] = True
        else:
            membership.update(dict.fromkeys(ids, group))


def group(db, qid, rows, items, combos, legacy):
    """화면의 연속 블록 번호와 실제 조합 ID를 구분한다. 다른 수량의 블록도 같은 구성을 쓴다."""
    members = defaultdict(set)
    for item in items.values():
        if item.get("combo_id") and not item.get("sales_removed"):
            members[item["combo_id"]].add(item["id"])
    by_group = {frozenset(ids): cid for cid, ids in members.items()}
    assigned, sizes, groups = {}, {}, {}
    for start, end in sheet.combo_blocks(rows):
        block = rows[start:end]
        ids = frozenset(row.get("quote_item") for row in block)
        if None in ids or len(ids) != len(block):
            if legacy or all(row.get("legacy_price") for row in block):
                continue
            raise Invalid("조합마다 서로 다른 구성 품목을 선택해 주세요.")
        requested = {r["combo_id"] for r in block if r.get("combo_id")}
        if not legacy and (len(requested) > 1 or requested - combos.keys()):
            raise Invalid("같은 견적의 조합을 선택해 주세요.")
        cid = by_group.get(ids)
        if not cid and len(requested) == 1 and not legacy and not (requested & sizes.keys()):
            cid, = requested
            by_group[ids] = cid
        size = pair(sheet.text(rows[start], "kit_size")) or (None, None)
        if not cid:
            cid, = db.execute("INSERT INTO quote_combo(quote_id,kit_width,kit_height) VALUES(%s,%s,%s) RETURNING id",
                              (qid, *size)).fetchone()
            by_group[ids] = cid
        elif cid in sizes and size != sizes[cid]:
            raise Invalid("같은 조합의 KIT 크기는 한 가지여야 합니다.")
        else:
            db.execute("UPDATE quote_combo SET kit_width=%s,kit_height=%s WHERE id=%s", (*size, cid))
        sizes[cid] = size
        groups[cid] = dict(id=cid, kit_width=size[0], kit_height=size[1], items=sorted(ids))
        for row in block:
            row["combo_id"] = cid
    for row in rows:
        iid = row.get("quote_item")
        if not iid:
            continue
        if not row.get("combo"):
            if row.get("combo_id") and not legacy:
                raise Invalid("조합이 없는 줄에는 조합 번호를 지정할 수 없습니다.")
            row.pop("combo_id", None)
        cid = row.get("combo_id")
        if assigned.setdefault(iid, cid) != cid:
            raise Invalid("한 품목은 한 가지 조합에만 넣을 수 있습니다.")
    return assigned, list(groups.values())


def prices(db, qid, rows, previous, review, legacy, restore):
    """표시 위치는 바뀔 수 있다. 단가가 병합된 조합의 각 줄에 같은 가격 ID를 둔다."""
    old = {r["price_id"] for r in previous.get("rows", []) if r.get("price_id")}
    old.update(previous.get("removed_prices", []))
    requested = {r.get("price_id") for r in rows}
    db.execute("DELETE FROM quote_price WHERE quote_id=%s", (qid,))
    kits = sheet.spread(rows, "kit")
    seen, result = set(), []
    combos = set(sheet.combo_blocks(rows))
    totals = {i: (a, b) for a, b in sheet.blocks(rows, "amount") for i in range(a, b) if b-a > 1}
    manual_totals = {a for a, b in set(totals.values()) if sheet.is_manual(rows[a], "amount")
                     and any(not sheet.is_merged(row, "price") for row in rows[a+1:b])}
    for start, end in sheet.blocks(rows, "price"):
        block = rows[start:end]
        first = block[0]
        if first.get("fee"):
            continue
        if not legacy and all(row.get("legacy_price") for row in block):
            continue
        if totals.get(start, (None,))[0] in manual_totals:
            if not legacy:
                raise Invalid("개별 단가의 합계는 자동으로 계산합니다. 공급가액 병합을 풀거나 직접 입력한 합계를 지워 주세요.")
            for n in range(start, end):
                review(n, "직접 입력한 합계의 개별 금액 확인 필요")
                rows[n]["legacy_price"] = True
            continue
        common = len(block) > 1
        if common and (start, end) not in combos:
            if not legacy:
                raise Invalid("같은 조합의 모든 품목에만 공통 단가를 입력할 수 있습니다.")
            for n in range(start, end):
                review(n, "비조합 단가 병합 확인 필요")
                rows[n]["legacy_price"] = True
            continue
        if not all(r.get("quote_item") for r in block) or common and not first.get("combo_id"):
            for n in range(start, end):
                review(n, "가격 대상 확인 필요")
            continue
        ids = {r.pop("price_id", None) for r in block} - {None}
        if not restore and not ids <= old:
            raise Invalid("같은 견적의 가격 행을 선택해 주세요.")
        unit, quantity = sheet.price_basis(rows, start, end, kits)
        price = sheet.number(sheet.text(first, "price"))
        amount = sheet.number(sheet.text(first, "amount"))
        if quantity is None and price is None and amount is None:
            continue
        if legacy and (not quantity or price is None):
            review(start, "수량 또는 단가 확인 필요")
        if start in totals and totals[start] != (start, end):
            # 공급가액만 병합하면 첫 칸은 표시용 합계다. 가격마다 자기 금액만 한 번 저장한다.
            amount = None
        if amount is None and quantity is not None and price is not None:
            amount = quantity * price
        price_id = next(iter(ids)) if len(ids) == 1 else None
        if not ids and start < len(previous.get("rows", [])):
            before = previous["rows"][start]
            if (before.get("price_id") not in requested and before.get("quote_item") == first.get("quote_item")
                    and before.get("cells") == first["cells"] and before.get("combo_id") == first.get("combo_id")):
                price_id = before["price_id"]
        if price_id in seen:
            raise Invalid("가격 행 번호가 중복되었습니다.")
        if price_id is None:
            price_id, = db.execute("SELECT nextval(pg_get_serial_sequence('quote_price','id'))").fetchone()
        seen.add(price_id)
        item_id, combo_id = (None, first["combo_id"]) if common else (first["quote_item"], None)
        data = dict(id=price_id, quote_id=qid, item_id=item_id, combo_id=combo_id, quantity=quantity,
                    unit=unit, price=price, amount=amount, position=start+1)
        db.execute("""INSERT INTO quote_price(id,quote_id,item_id,combo_id,quantity,unit,price,amount,position)
                      VALUES (%(id)s,%(quote_id)s,%(item_id)s,%(combo_id)s,%(quantity)s,%(unit)s,%(price)s,
                              %(amount)s,%(position)s)""", data)
        sources = list(dict.fromkeys(r["order_model"] for r in block if r.get("order_model")))
        if sources and not legacy:
            data["sources"] = sources
        result.append(data)
        for row in block:
            row["price_id"] = price_id
    return result, sorted(old - seen)


def sync(db, qid, document, *, previous=None, legacy=False, copying=False, restore=False, prepare=None):
    """호출자가 견적을 잠그고 같은 트랜잭션에서 양식을 저장한다."""
    previous = previous or {}
    rows = document.get("rows", [])
    if not rows and not previous.get("rows") and not previous.get("removed_items"):
        return
    original = deepcopy(rows)
    pending = {}

    def review(n, reason):
        pending[n] = reason

    if not (legacy or copying or restore):
        undo = dict(previous.get("removed_items", {}))
        undo.update({str(r["quote_item"]): {"product": r.get("product"), "spec": r["spec"]}
                     for r in previous.get("rows", []) if r.get("quote_item") and r.get("spec")})
    if restore and not legacy:
        for row in rows:
            if row.get("combo"):
                # 빈 크기를 생략하던 초기 가격 행 발행본도 같은 의미로 복원한다.
                row.setdefault("item_kit", [None, None])
    if copying:
        for row in rows:
            for key in (*TARGETS, "legacy_price"):
                row.pop(key, None)
    if not legacy and not restore:
        propagate(rows, previous.get("rows", []))
        if prepare:
            prepare(rows, previous.get("rows", []))
        for i, old in enumerate(previous.get("rows", [])):
            if not old.get("legacy_price"):
                continue
            # 이관 보류 표시는 서버 원문에서만 복원한다. 다른 줄이나 거래조건은 계속 저장할 수 있다.
            if i >= len(rows) or any(old.get(k) != rows[i].get(k) for k in
                                    ("cells", "merged", "manual", "product", "combo", "own", "quote_item")):
                raise Invalid("이전 견적의 확인 대상 행은 원래 값과 위치를 유지해 주세요.")
            rows[i] = deepcopy(old)
    items = fetch(db, "SELECT * FROM quote_item WHERE quote_id=%s ORDER BY id", (qid,))
    combos = fetch(db, "SELECT * FROM quote_combo WHERE quote_id=%s", (qid,))
    products = fetch(db, """SELECT p.* FROM product p JOIN quote q ON q.customer_id=p.customer_id
                            WHERE q.id=%s AND p.id=ANY(%s)""", (qid, [r["product"] for r in rows if r.get("product")]))
    if not (legacy or copying or restore):
        for row in rows:
            key = str(row.get("quote_item"))
            if key in undo and row["quote_item"] not in items and undo[key]["product"] == row.get("product"):
                # 이전 버전에서 품목을 제거했더라도 클라이언트 사양은 신뢰하지 않는다.
                row["spec"] = undo[key]["spec"]
                row.pop("quote_item")
        for row in rows:
            undo.pop(str(row.get("quote_item")), None)
        if undo:
            document["removed_items"] = undo
    saved = dict(items)
    used = identify(db, qid, rows, items, products, review, legacy, copying)
    if legacy:
        check_legacy_groups(rows, review)
    for iid in used:
        document.get("removed_items", {}).pop(str(iid), None)
    if not document.get("removed_items"):
        document.pop("removed_items", None)
    assigned, document["combos"] = group(db, qid, rows, {**items, **saved}, combos, legacy)
    if not legacy:
        db.execute("""UPDATE quote_item SET sales_removed=true
                      WHERE quote_id=%s AND NOT sales_removed AND NOT (id=ANY(%s))""", (qid, list(used)))
    for iid in sorted(used):
        item = items[iid]
        db.execute("""UPDATE quote_item SET sales_removed=false, spec=%s, type=%s, array_none=%s,
                      array_cols=%s,array_rows=%s,kit_width=%s,kit_height=%s,combo_id=%s WHERE id=%s AND quote_id=%s""",
                   (Jsonb(item["spec"]), item["type"], *(item[k] for k in DIMENSIONS), assigned.get(iid), iid, qid))
    document["prices"], removed = prices(db, qid, rows, previous, review, legacy, restore)
    if removed:
        document["removed_prices"] = removed
    else:
        document.pop("removed_prices", None)
    for n, reason in pending.items():
        db.execute("""INSERT INTO quote_price_review(quote_id,position,reason,original) VALUES(%s,%s,%s,%s)
                      ON CONFLICT DO NOTHING""", (qid, n+1, reason, Jsonb(original[n])))
