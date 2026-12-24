import argparse
import json
import os
import re
from datetime import date
from decimal import Decimal
from functools import partial, wraps
from html import escape
from pathlib import Path
from urllib.parse import quote

import psycopg
from flask import Blueprint, Response, abort, current_app, has_request_context, request, url_for
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from werkzeug.routing import PathConverter
from werkzeug.serving import WSGIRequestHandler, run_simple

import history
import identity
import preview
import process
import sheet
import mail_sync
import spec as spec_form
import virtual_mail
from mail_store import Mailbox, PostgresMailbox, ReplyBlocked, RetryConflict, address, lock_incoming, reply_allowed
from backend import EstimateId, create_application, history_failure
from backend.common.responses import empty_response, fail, json_response
from backend.common.serialization import json_date
from database import check_database
from sheet import Invalid, check_single_size

root = Path(__file__).resolve().parent


class Conflict(Exception):
    """다른 요청이 먼저 저장한 상태를 덮어쓰지 않는다. 메시지는 화면에 그대로 보여 준다."""


MAX_INTEGER = 9007199254740991  # 브라우저가 정확히 다루는 가장 큰 정수

BASIC_SPECS = ("material", "layers", "thickness", "cu_inner", "cu_outer",
               "psr_top", "psr_bottom", "silk_top", "silk_bottom", "finish", "width", "height")
DETAIL_SPECS = ("drill_holes", "min_drill", "min_line", "min_gap", "vcut", "via", "silk_method")
PRODUCT_SPECS = BASIC_SPECS + DETAIL_SPECS
MODEL_FIELDS = ("name", "note", *PRODUCT_SPECS)
ITEM_TYPES = ("신규", "반복", "수정")
MAX_MEMO = 5000
RECENT_REQUESTS = 25
ITEM_GONE = "다른 화면에서 삭제한 제품입니다. 새로고침해 확인해 주세요."

# 조합한 품목은 가장 먼저 추가한 품목의 자리에 붙여 놓는다.
ITEM_ORDER = "min(i.id) OVER (PARTITION BY i.quote_id,coalesce(i.combo_id,-i.id)),i.id"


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
    if not isinstance(note, str) or len(note := note.replace("\r\n", "\n").strip()) > sheet.MAX_TEXT:
        raise Invalid(f"특이사항은 {sheet.MAX_TEXT}자 이내로 입력해 주세요.")
    return note or None


def require_change(area):
    # 요청 밖 샘플 생성 등 기존 Python 호출에는 웹 사용자가 없다.
    if has_request_context() and area not in identity.current_user().permissions:
        abort(fail(403, "변경 권한이 없습니다. 권한을 확인해 주세요."))


def record(db, kind, target, action, *, related=None):
    # 같은 내부 함수를 사용하는 요청 밖의 샘플 입력은 사용자 업무가 아니다.
    if has_request_context():
        history.record(db, kind, target, action, related=related)


def insert_product(db, owner, name, specs, note, code=None, *, copy=False):
    require_change("products")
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
    record(db, "product", pid, "copy" if copy else "create")
    return pid


def create_product(db, data, owner, code=None):
    """제품과 같은 이름의 키트를 함께 만든다. 코드는 요청 데이터로 받지 않는다."""
    if type(owner) is not int:
        raise ValueError
    name = product_name(data)
    cols, rows = (data["cols"], data["rows"]) if "cols" in data or "rows" in data else (1, 1)
    validate_grid(cols, rows)
    specs = product_specs(data)
    w, h = specs["width"], specs["height"]
    if w is not None:
        w, h = float(Decimal(str(w)) * cols), float(Decimal(str(h)) * rows)
        if max(w, h) == float("inf"):
            raise ValueError
    pid = insert_product(db, owner, name, specs, product_note(data), code)
    kid = db.execute("INSERT INTO kit(customer_id,name,cols,rows,width,height) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id",
                     (owner, name, cols, rows, w, h)).fetchone()[0]
    db.execute("INSERT INTO kit_product(customer_id,kit_id,product_id,quantity) VALUES(%s,%s,%s,%s)",
               (owner, kid, pid, cols * rows))
    return pid


def write_product_fields(db, pid, values, action="edit"):
    """검사한 제품 필드만 정규화된 값 그대로 저장한다."""
    fields = [key for key in MODEL_FIELDS if key in values]
    assignments = ",".join(f"{key}=%s" for key in fields)
    row = db.execute(f"UPDATE product SET {assignments} WHERE id=%s RETURNING old.* IS DISTINCT FROM new.*",
                     (*(values[key] for key in fields), pid)).fetchone()
    if not row:
        raise ValueError
    if row[0]:
        record(db, "product", pid, action)


def update_specs(db, data):
    """제품의 사양과 특이사항을 저장한다."""
    pid, specs, note = data["product"], product_specs(data), product_note(data)
    if type(pid) is not int:
        raise ValueError
    write_product_fields(db, pid, {"note": note, **specs})


def save_size(db, data):
    w, h = dimensions(data)
    pid = data["product"]
    if type(pid) is not int:
        raise ValueError
    write_product_fields(db, pid, {"width": w, "height": h}, "resize")


def validate_grid(cols, rows):
    if any(type(n) is not int or n < 1 for n in (cols, rows)) or not 1 <= cols*rows <= MAX_INTEGER:
        raise Invalid("가로와 세로 개수를 1 이상의 정수로 입력해 주세요.")


def save_kit(db, data):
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
    owner = db.execute("SELECT customer_id FROM product WHERE id=%s", (items[0]["product"],)).fetchone()
    if not owner:
        raise ValueError
    values = (name.strip(), cols, rows, w, h, owner[0])
    kid = data.get("id")
    changed = True
    if kid is None:
        kid = db.execute("INSERT INTO kit(name,cols,rows,width,height,customer_id) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id", values).fetchone()[0]
    else:
        if type(kid) is not int:
            raise ValueError
        row = db.execute("""UPDATE kit SET name=%s,cols=%s,rows=%s,width=%s,height=%s
                            WHERE customer_id=%s AND id=%s RETURNING old.* IS DISTINCT FROM new.*""",
                         (*values, kid)).fetchone()
        if not row:
            raise ValueError
        changed = row[0] or parts(db, kid) != [{"product": i["product"], "quantity": i["quantity"]} for i in items]
        db.execute("DELETE FROM kit_product WHERE kit_id=%s", (kid,))
    with db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO kit_product(kit_id,product_id,quantity,customer_id,position)
            VALUES(%s,%s,%s,%s,%s)
        """, ((kid, i["product"], i["quantity"], owner[0], pos) for pos, i in enumerate(items)))
    if changed:
        record(db, "kit", kid, "save")
    return kid


def next_number(db, counter, prefix):
    """한국 시간 날짜와 그날의 순번으로 번호를 만든다. counter는 날짜별 마지막 순번을 둔 테이블이다."""
    # 같은 날짜의 등록은 이 행의 잠금을 기다리므로 순번이 겹치지 않는다. 삭제한 번호도 다시 쓰지 않는다.
    day, last = db.execute(f"""
        INSERT INTO {counter}(day,last) VALUES ((CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Seoul')::date,1)
        ON CONFLICT(day) DO UPDATE SET last={counter}.last+1 RETURNING day,last
    """).fetchone()
    return f"{prefix}{day:%y%m%d}{last:04}"


def create_quote(db, mid, customer_id):
    lock_incoming(db, mid)
    found = db.execute("SELECT id FROM quote WHERE mid=%s", (mid,)).fetchone()
    if found:
        return found[0]
    if db.execute("SELECT 1 FROM order_mail WHERE mid=%s", (mid,)).fetchone():
        raise Conflict("이미 수주에 이어진 메일이라 견적요청으로 등록할 수 없습니다. 새로고침해 확인해 주세요.")
    qid = db.execute("INSERT INTO quote(mid,customer_id,number) VALUES(%s,%s,%s) RETURNING id",
                      (mid, customer_id, next_number(db, "quote_counter", "Q"))).fetchone()[0]
    record(db, "quote", qid, "receive", related=mid)
    return qid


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


def set_canceled(db, data):
    qid, canceled = data["quote"], data["canceled"]
    if type(canceled) is not bool:
        raise ValueError
    _, before = lock_quote(db, qid)
    if canceled and db.execute("SELECT 1 FROM estimate WHERE quote_id=%s AND NOT canceled", (qid,)).fetchone():
        raise Conflict("이미 견적서를 만들어 취소할 수 없습니다.")
    if before != canceled:
        db.execute("UPDATE quote SET canceled=%s WHERE id=%s", (canceled, qid))
        record(db, "quote", qid, "cancel" if canceled else "resume")


def read_memo(memo):
    if not isinstance(memo, str):
        raise ValueError
    memo = memo.replace("\r\n", "\n").strip()
    if len(memo) > MAX_MEMO:
        raise Invalid(f"업무 메모는 {MAX_MEMO:,}자 이내로 적어 주세요.")
    return memo


def save_memo(db, data):
    """견적요청이나 수주의 업무 메모를 저장한다. 화면이 읽은 메모(before)가 그대로일 때만 바꾼다."""
    memo, before = read_memo(data["memo"]), data["before"]
    if not isinstance(before, str):
        raise ValueError
    if "order" in data:
        table, rid = "sales_order", data["order"]
        lock_order(db, rid)
    else:
        table, rid = "quote", data["quote"]
        lock_open_quote(db, rid)
    if not db.execute(f"UPDATE {table} SET memo=%s WHERE id=%s AND memo=%s", (memo, rid, before)).rowcount:
        raise Conflict("다른 화면에서 업무 메모를 고쳤습니다. 적은 내용을 따로 복사해 두고 새로고침해 확인해 주세요.")
    if memo != before:
        record(db, table, rid, "memo")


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


def kit_size(data):
    """KIT 크기는 적은 가로·세로 순서 그대로 저장한다. 둘 다 비우면 미입력이다."""
    w, h = data.get("kit_width"), data.get("kit_height")
    if w is None and h is None:
        return None, None
    if any(type(v) not in (float, int) or not 0 < v < float("inf") for v in (w, h)):
        raise Invalid("KIT 크기는 가로와 세로를 모두 0보다 크게 입력해 주세요.")
    return w, h


def item_type(data):
    """제품 창이 보여 준 구분. 보내지 않았으면 None이다."""
    value = data.get("type")
    if value is not None and value not in ITEM_TYPES:
        raise ValueError
    return value


def update_item(db, data):
    qid = data["quote"]
    pid = data.get("product")
    owner = lock_open_quote(db, qid)
    action = data["action"]
    if action in ("remove", "update") and type(data["item"]) is not int:
        raise ValueError
    if action == "remove":
        if not db.execute("DELETE FROM quote_item WHERE id=%s AND quote_id=%s", (data["item"], qid)).rowcount:
            raise Conflict(ITEM_GONE)
        record(db, "quote", qid, "item_remove", related=data["item"])
        # 하나만 남은 조합은 푼다.
        db.execute("""DELETE FROM quote_combo c WHERE quote_id=%s
                      AND (SELECT count(*) FROM quote_item WHERE combo_id=c.id)<2""", (qid,))
        return
    # 등록된 제품을 추가할 때 ARRAY를 보내지 않으면 1×1로 시작한다.
    array = (False, 1, 1) if action == "add" and "array_none" not in data else item_array(data)
    kit = kit_size(data)
    if action == "update":
        item = db.execute("SELECT product_id,combo_id,kit_width FROM quote_item WHERE id=%s AND quote_id=%s",
                          (data["item"], qid)).fetchone()
        if not item:
            raise Conflict(ITEM_GONE)
        pid, combo, old_kit_width = item
        # 품목만 저장할 때는 제품 필드를 생략한다. 기존 전체 양식도 실제 차이가 있을 때만 쓴다.
        with db.cursor(row_factory=dict_row) as cursor:
            current = cursor.execute(f"SELECT {','.join(MODEL_FIELDS)} FROM product WHERE id=%s FOR UPDATE",
                                     (pid,)).fetchone()
        values = current
        if current.keys() & data.keys():
            values = {"name": product_name(data), "note": product_note(data), **product_specs(data)}
        if combo is None:
            check_single_size({**data, **values, "kit_width": data.get("kit_width", old_kit_width)})
        if values != current:
            require_change("products")
            write_product_fields(db, pid, values)
        # 조합한 품목의 KIT 크기는 조합에서 고친다. 원래 적은 크기는 조합을 풀 때까지 그대로 둔다.
        # 반복 제품의 값을 고치면 제품 창이 구분을 수정으로 바꿔 보낸다. 여기서는 받은 구분을 그대로 저장한다.
        sized = "kit_width" in data
        changed, = db.execute("""
            UPDATE quote_item SET array_none=%s,array_cols=%s,array_rows=%s,
                kit_width=CASE WHEN %s AND combo_id IS NULL THEN %s ELSE kit_width END,
                kit_height=CASE WHEN %s AND combo_id IS NULL THEN %s ELSE kit_height END,
                type=coalesce(%s,type)
            WHERE id=%s RETURNING old.* IS DISTINCT FROM new.*
        """, (*array, sized, kit[0], sized, kit[1], item_type(data), data["item"])).fetchone()
        if changed:
            record(db, "quote", qid, "item_edit", related=data["item"])
        return
    if action == "create":
        # 견적요청에서 등록한 제품은 키트를 만들지 않는다.
        check_single_size(data)
        pid = insert_product(db, owner, product_name(data), product_specs(data), product_note(data),
                             copy=data.get("copy") is True)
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
    record(db, "quote", qid, "item_add", related=item_id)


def save_combo(db, data):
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
    record(db, "quote", qid, "combo_" + action, related=cid)


def insert_line(db, eid, kid, qty, price=None):
    db.execute("""INSERT INTO estimate_item(estimate_id,kit_id,quantity,price,code,name,composition,parts)
                  VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
               (eid,kid,qty,price,*kit_snapshot(db,kid),Jsonb(parts(db,kid))))


def insert_estimate(db, qid, document, customer=None, *, copied_from=None):
    """document가 없으면 이전 방식의 키트 견적서다. customer는 견적요청 없이 만들 때만 받는다."""
    eid = db.execute("INSERT INTO estimate(quote_id,customer_id,number,sheet) VALUES(%s,%s,%s,%s) RETURNING id",
                     (qid, customer, next_number(db, "estimate_counter", "E-"), document and Jsonb(document))).fetchone()[0]
    # 견적요청의 메일을 이어 둔다. 그 뒤로는 다른 메일과 똑같이 메모를 적고 뺄 수 있다.
    db.execute("INSERT INTO estimate_mail(estimate_id,mid) SELECT %s,mid FROM quote WHERE id=%s", (eid, qid))
    record(db, "estimate", eid, "copy" if copied_from is not None else "create", related=copied_from)
    return eid


# 견적서의 상태는 저장하지 않고 계산한다. 키트 견적서는 리비전이 없고 수주를 등록하면 완료다.
LATEST_REVISION = """LEFT JOIN LATERAL (SELECT revision,sent FROM estimate_revision
                         WHERE estimate_id=e.id ORDER BY revision DESC LIMIT 1) r ON true"""
ESTIMATE_STATUS = """CASE WHEN e.canceled THEN '취소'
                          WHEN NOT e.drafting THEN CASE WHEN r.sent IS NULL THEN '완료' ELSE '발신' END
                          WHEN e.sheet IS NULL AND EXISTS(SELECT 1 FROM order_model o WHERE o.estimate_id=e.id) THEN '완료'
                          WHEN e.version>1 OR r.revision IS NOT NULL THEN '작성중' ELSE '접수' END AS status"""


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
            SELECT e.sheet,e.version,r.revision,{ESTIMATE_STATUS} FROM estimate e {LATEST_REVISION} WHERE e.id=%s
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


def change_status(db, data):
    """견적서를 취소·재개하거나 완료하고, 발신을 기록하고, 새 리비전을 시작하거나 버린다."""
    eid, action = data["estimate"], data["action"]
    if action == "complete":
        draft = lock_draft(db, eid, data["version"])
        if not draft["sheet"]:
            raise ValueError
        check_complete(draft["sheet"]["rows"])
        db.execute("INSERT INTO estimate_revision(estimate_id,revision,sheet) VALUES(%s,%s,%s)",
                   (eid, (draft["revision"] or 0) + 1, Jsonb(draft["sheet"])))
        db.execute("UPDATE estimate SET drafting=false,version=version+1 WHERE id=%s", (eid,))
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
        record(db, "estimate", eid, action)
        return
    if action == "send":
        db.execute("UPDATE estimate_revision SET sent=CURRENT_TIMESTAMP WHERE estimate_id=%s AND revision=%s",
                   (eid, revision))
    if action == "discard":
        db.execute("""UPDATE estimate SET sheet=r.sheet FROM estimate_revision r
                      WHERE id=%s AND r.estimate_id=id AND r.revision=%s""", (eid, revision))
    db.execute("UPDATE estimate SET drafting=%s,version=version+1 WHERE id=%s", (action == "revise", eid))
    record(db, "estimate", eid, action)


def copy_estimate(db, eid):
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
    document["head"]["date"] = today(db)
    # 복사한 견적서는 수주 모델과 잇지 않는다.
    for row in document["rows"]:
        row.pop("order_model", None)
    return insert_estimate(db, found[0], document, found[1], copied_from=eid)


def lock_mail(db, mid, clause="FOR UPDATE"):
    if type(mid) is not int:
        raise ValueError
    if not db.execute(f"""SELECT 1 FROM mail JOIN mailbox_entry ON mid=id WHERE id=%s AND mailbox='staff'
                          {clause} OF mail, mailbox_entry""", (mid,)).fetchone():
        raise Conflict("다른 화면에서 삭제한 메일입니다. 새로고침해 확인해 주세요.")


def link_mail(db, data):
    """견적서나 수주에 메일을 메모와 함께 잇거나(link) 메모를 고치거나(update) 뺀다(remove). 문서 내용이 아니므로 버전은 올리지 않는다."""
    mid, action, note = data["mail"], data["action"], data.get("note", "")
    if type(mid) is not int or action not in ("link", "update", "remove") or not isinstance(note, str):
        raise ValueError
    if len(note.strip()) > sheet.MAX_TEXT:
        raise Invalid(f"메모는 {sheet.MAX_TEXT}자 이내로 입력해 주세요.")
    if "order" in data:
        table, key, rid = "order_mail", "order_id", data["order"]
        lock_order(db, rid)
    else:
        table, key, rid = "estimate_mail", "estimate_id", data["estimate"]
        if not lock_editable(db, rid)["sheet"]:
            raise ValueError
    kind = "sales_order" if "order" in data else "estimate"
    # 편집 화면이 읽은 행의 버전이다. 메모가 같아도 연결을 다시 만들면 xmin이 바뀐다.
    if action != "link":
        version = data.get("version")
        if not isinstance(version, str):
            raise Conflict("메일 연결을 다시 불러오려면 새로고침해 주세요.")
        if action == "remove":
            if not db.execute(f"DELETE FROM {table} WHERE {key}=%s AND mid=%s AND xmin::text=%s", (rid, mid, version)).rowcount:
                raise Conflict("메일 연결이나 메모가 바뀌어 빼지 않았습니다. 최신 내용을 확인해 주세요.")
            record(db, kind, rid, "mail_remove", related=mid)
            return
        if "note" not in data:
            raise ValueError
        updated = db.execute(f"UPDATE {table} SET note=%s WHERE {key}=%s AND mid=%s AND xmin::text=%s RETURNING xmin::text,old.note IS DISTINCT FROM new.note",
                             (note.strip(), rid, mid, version)).fetchone()
        if not updated:
            raise Conflict("다른 화면에서 연결이나 메모를 바꿨습니다. 작성한 메모는 저장되지 않았습니다.")
        if updated[1]:
            record(db, kind, rid, "mail_note", related=mid)
        return updated[0]
    # 잇는 동안 다른 화면에서 삭제하지 못하게 한다.
    lock_mail(db, mid, "FOR SHARE")
    linked = db.execute(f"""INSERT INTO {table}({key},mid,note) VALUES(%s,%s,%s)
                            ON CONFLICT({key},mid) DO NOTHING RETURNING xmin::text""", (rid, mid, note.strip())).fetchone()
    if not linked:
        raise Conflict("이미 연결한 메일입니다. 새로고침해 메모를 확인해 주세요.")
    record(db, kind, rid, "mail_link", related=mid)
    return linked[0]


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
                ORDER BY (o.id=e.quote_id) DESC NULLS LAST,o.id DESC LIMIT 1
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
    return order_rows([model])[0]


def estimate_from_orders(db, ids):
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
    orders = list({model["order_id"] for model in models})
    # 담당자는 가장 먼저 이은 받은 메일의 보낸 사람이다.
    person = db.execute("""
        SELECT m.sender FROM order_mail l JOIN mail m ON m.id=l.mid WHERE l.order_id=ANY(%s) AND m.sender IS NOT NULL
        AND NOT EXISTS(SELECT 1 FROM mailbox_entry b WHERE b.mid=m.id AND b.mailbox='staff' AND b.sent) ORDER BY l.linked,l.mid LIMIT 1
    """, (orders,)).fetchone()
    eid = insert_estimate(db, None, new_document(db, companies[0], person[0] if person else "", order_rows(models)),
                          models[0]["customer_id"])
    db.execute("INSERT INTO estimate_mail(estimate_id,mid) SELECT DISTINCT %s::bigint,mid FROM order_mail WHERE order_id=ANY(%s)",
               (eid, orders))
    return eid


def estimate_models(db, eid):
    """완료한 견적서의 모델을 발주 화면에 넣을 값으로 바꾼다. 별도 비용은 빼고, 읽지 못한 칸은 비우고 알린다."""
    with db.cursor(row_factory=dict_row) as cursor:
        estimate = cursor.execute(f"""
            SELECT e.sheet,r.revision,coalesce(q.customer_id,e.customer_id) AS customer,{ESTIMATE_STATUS}
            FROM estimate e LEFT JOIN quote q ON q.id=e.quote_id {LATEST_REVISION} WHERE e.id=%s
        """, (eid,)).fetchone()
        if not estimate:
            raise LookupError
        if estimate["status"] == "취소" or estimate["sheet"] and estimate["status"] not in ("완료", "발신"):
            raise Conflict("완료하거나 발신한 견적서만 불러올 수 있습니다. 새로고침해 확인해 주세요.")
        products = {row.pop("id"): row for row in cursor.execute(
            f"SELECT id,{','.join(MODEL_FIELDS)} FROM product WHERE customer_id=%s", (estimate["customer"],)).fetchall()}
        kits = [] if estimate["sheet"] else cursor.execute(
            "SELECT name,quantity,composition FROM estimate_item WHERE estimate_id=%s ORDER BY id", (eid,)).fetchall()
    # 이전 키트 견적서의 구성은 특이사항에 적는다.
    rows = estimate["sheet"]["rows"] if estimate["sheet"] else [
        {"cells": {"model": kit["name"], "pcs": str(kit["quantity"]), "note": kit["composition"][:sheet.MAX_TEXT]}} for kit in kits]
    models, notices = [], []
    for i, row in enumerate(rows):
        if row.get("fee"):
            continue
        pid = row.get("product")
        if pid not in products:
            # 제품이 이어지지 않은 줄은 같은 이름의 제품이 하나일 때만 잇는다.
            same = [key for key, product in products.items() if product["name"] == sheet.text(row, "model").strip()]
            pid = same[0] if len(same) == 1 else None
        kind, spec, quantity, unread = sheet.order_model(rows, i, products.get(pid) or dict.fromkeys(MODEL_FIELDS))
        models.append({"product_id": pid, "type": kind if kind in ITEM_TYPES else "반복" if pid else "신규", "spec": spec,
                       "quantity": quantity, "estimate_id": eid, "revision": estimate["revision"]})
        notices += [f"{i + 1}번 줄의 {name} 읽지 못해 비웠습니다: {value}" for name, value in unread]
    for start, end in sheet.combo_blocks(rows):
        if sheet.text(rows[start], "kit_size"):
            notices.append(f"{start + 1}~{end}번 줄은 조합이라 낱개 모델로 넣고 KIT 크기를 비웠습니다.")
    return {"models": models, "notices": notices}


def today(db):
    return db.execute("SELECT to_char(CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD')").fetchone()[0]


def new_document(db, company, person, rows):
    return {"head": {"date": today(db), "company": company, "person": person, "contact": "",
                     "valid_days": "3", "valid_off": False, "notice": ""}, "rows": rows}


def create_estimate(db, data):
    if "copy" in data:
        return copy_estimate(db, data["copy"])
    if "order_models" in data:
        return estimate_from_orders(db, data["order_models"])
    if "customer" in data:
        # 견적요청 없이 고객사만 정해 빈 견적서를 만든다.
        customer = data["customer"]
        if type(customer) is not int:
            raise ValueError
        company = db.execute("SELECT name FROM customer WHERE id=%s FOR KEY SHARE", (customer,)).fetchone()
        if not company:
            raise Conflict("다른 화면에서 삭제한 고객사입니다. 새로고침해 확인해 주세요.")
        return insert_estimate(db, None, new_document(db, company[0], "", []), customer)
    qid = data["quote"]
    lock_open_quote(db, qid)
    # 이후 제품이나 요청을 고쳐도 견적서가 바뀌지 않도록 지금 값을 복사한다. 세부 사양은 견적서에 넣지 않는다.
    # 업체명과 담당자는 요청의 고객사와 보낸 사람으로 채워 두고 견적서에서 고친다.
    with db.cursor(row_factory=dict_row) as cursor:
        items = cursor.execute(f"""
            SELECT p.id,p.name,p.note,i.type,{",".join("p." + key for key in BASIC_SPECS)},
                   i.array_none,i.array_cols,i.array_rows,i.combo_id AS combo,
                   CASE WHEN c.id IS NULL THEN i.kit_width ELSE c.kit_width END AS kit_width,
                   CASE WHEN c.id IS NULL THEN i.kit_height ELSE c.kit_height END AS kit_height
            FROM quote_item i JOIN product p ON p.id=i.product_id LEFT JOIN quote_combo c ON c.id=i.combo_id
            WHERE i.quote_id=%s ORDER BY {ITEM_ORDER}
        """, (qid,)).fetchall()
    if not items:
        raise Invalid("견적요청에 제품을 추가해 주세요.")
    company, person = db.execute("""
        SELECT c.name,coalesce(m.sender,'') FROM quote q JOIN customer c ON c.id=q.customer_id JOIN mail m ON m.id=q.mid WHERE q.id=%s
    """, (qid,)).fetchone()
    return insert_estimate(db, qid, new_document(db, company, person, sheet.product_rows(items)))


def save_sheet(db, data):
    eid = data["estimate"]
    document = {"head": sheet.read_head(data["head"]), "rows": sheet.read_rows(data["rows"])}
    with db.transaction():
        draft = lock_draft(db, eid, data["version"])
        if not draft["sheet"]:
            raise ValueError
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
        found = db.execute("SELECT id FROM product WHERE id=ANY(%s) AND customer_id=%s FOR SHARE",
                           (list(products), draft["customer"])).fetchall()
        if len(found) != len(products):
            raise ValueError
        if draft["sheet"] != document or draft["status"] == "접수":
            record(db, "estimate", eid, "sheet")


def save_prices(db, data):
    eid, lines = data["estimate"], data["lines"]
    if not isinstance(lines, list) or not lines:
        raise ValueError
    with db.transaction():
        # 삭제와 같은 견적서 행을 잠근다. 이전 버전의 변경은 거부한다. 키트 견적서는 수주 뒤에도 고칠 수 있다.
        estimate = lock_estimate(db, eid, data["version"])
        if estimate["changed"] or estimate["sheet"] or estimate["status"] == "취소":
            raise Conflict
        db.execute("UPDATE estimate SET version=version+1 WHERE id=%s", (eid,))
        if save_lines(db, eid, estimate["customer"], lines) or estimate["status"] == "접수":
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
    checked = {"name": product_name(merged), "note": product_note(merged), **product_specs(merged)}
    # 층수가 바뀌면 내층 동박도 최종 층수에 맞춘다.
    if "layers" in edits and checked["layers"] in (1, 2):
        edits["cu_inner"] = None
    return {key: checked[key] for key in edits if checked[key] != product[key]}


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
    if not db.execute("SELECT 1 FROM customer WHERE id=%s FOR KEY SHARE", (customer,)).fetchone():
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
    reason = sheet.read_text(data["reason"], sheet.MAX_TEXT, "취소 사유는") if status == "취소" else ""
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


def refused_model(raw, found):
    """사양서에 넣을 수 없는 까닭. seen은 화면이 불러올 때 읽은 수주의 값이다."""
    name, seen = raw["cells"].get("name") or "제품명 없음", raw["seen"]
    if not found:
        return f"‘{name}’ 모델은 다른 화면에서 삭제했습니다."
    if found["number"]:
        return f"‘{name}’ 모델은 사양서 {found['number']}에 들어 있습니다."
    if found["status"] != "대기":
        return f"‘{name}’ 모델은 이미 {found['status']} 상태입니다."
    if found["quantity"] is None:
        return f"‘{name}’ 모델은 수주에 수량이 없습니다."
    due = found["due_date"] and found["due_date"].isoformat()
    if (seen["spec"], seen["quantity"], seen["due_date"]) != (found["spec"], found["quantity"], due):
        return f"‘{name}’ 모델은 불러온 뒤에 수주의 내용이 바뀌었습니다."


def save_spec(db, data):
    """사양서를 저장하고 새로 넣은 모델은 투입으로, 뺀 모델은 대기로 바꾼다. 새 사양서면 번호를 붙이고 id를 돌려준다."""
    head, rows, sid = spec_form.read_head(data["head"]), spec_form.read_rows(data["rows"]), data.get("sheet")
    wanted, before = {row["model"] for row in rows}, set()
    if sid is not None:
        if type(sid) is not int:
            raise ValueError
        found = db.execute("SELECT version,rows FROM spec_sheet WHERE id=%s FOR UPDATE", (sid,)).fetchone()
        if not found:
            raise Conflict("다른 화면에서 삭제한 사양서입니다. 적은 값을 따로 복사해 두고 새로고침해 확인해 주세요.")
        if found[0] != data["version"]:
            raise Conflict("다른 화면에서 이 사양서를 먼저 저장했습니다. 적은 값을 따로 복사해 두고 새로고침해 확인해 주세요.")
        before = {row[0] for row in db.execute("SELECT id FROM order_model WHERE sheet_id=%s", (sid,))}
        # 찍기는 사양서 행을 기다리므로 여기서 본 뒤에 잠기지 않는다. 빼기는 겹쳐도 풀기만 한다.
        if process.locked(db, sid) and spec_form.amounts(rows) != spec_form.amounts(found[1]):
            raise Conflict("공정에 들어간 사양서는 모델을 더하거나 빼거나 수량을 바꿀 수 없습니다. 모델과 수량을 되돌리고 저장해 주세요.")
    added, removed = wanted - before, before - wanted
    # 수주 화면의 저장, 상태 변경과 같은 행을 번호 순서로 잠근 뒤 모델을 읽는다.
    lock_model_orders(db, added | removed)
    with db.cursor(row_factory=dict_row) as cursor:
        models = {model["id"]: model for model in cursor.execute("""
            SELECT m.id,m.status,m.spec,m.quantity,m.due_date,s.number FROM order_model m LEFT JOIN spec_sheet s ON s.id=m.sheet_id
            WHERE m.id=ANY(%s)""", (list(added),))}
    refused = [reason for raw in data["rows"] if raw["model"] in added and (reason := refused_model(raw, models.get(raw["model"])))]
    if refused:
        raise Conflict("\n".join([*refused, "줄을 빼고 저장하거나, 뺀 뒤 다시 불러와 주세요."]))
    if sid is None:
        created = db.execute("""INSERT INTO spec_sheet(number,made,head,rows)
                                VALUES(%s,(CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Seoul')::date,%s,%s) RETURNING id""",
                             (next_number(db, "spec_counter", "W-"), Jsonb(head), Jsonb(rows))).fetchone()[0]
        record(db, "spec_sheet", created, "create")
    else:
        created = None
        changed, = db.execute("""UPDATE spec_sheet SET head=%s,rows=%s,version=version+1 WHERE id=%s
                                 RETURNING (old.head,old.rows) IS DISTINCT FROM (new.head,new.rows)""", (Jsonb(head), Jsonb(rows), sid)).fetchone()
        if changed:
            record(db, "spec_sheet", sid, "edit")
    move_models(db, removed, "대기", None)
    move_models(db, added, "투입", created or sid)
    return created


# 상세 화면별 직접 참조와 함께 삭제되는 구성 행을 구분한다.
RECORDS = {
    "mail": ("mail", None, [
        ("quotes", "SELECT id FROM quote WHERE mid=%s"),
        ("estimates", "SELECT estimate_id FROM estimate_mail WHERE mid=%s ORDER BY 1"),
        ("orders", "SELECT order_id FROM order_mail WHERE mid=%s ORDER BY 1"),
        ("sent", """SELECT r.id FROM mail m JOIN mail r ON r.reply_to=m.id
                    WHERE m.id=%s AND m.source='legacy'""")]),
    "customers": ("customer", None, [
        ("mail", "SELECT id FROM mail WHERE sender_company_id=%s"),
        ("quotes", "SELECT id FROM quote WHERE customer_id=%s"),
        ("estimates", "SELECT id FROM estimate WHERE customer_id=%s"),
        ("orders", "SELECT id FROM sales_order WHERE customer_id=%s"),
        ("products", "SELECT id FROM product WHERE customer_id=%s"),
        ("kits", "SELECT id FROM kit WHERE customer_id=%s")]),
    "products": ("product", None, [
        ("kits", "SELECT kit_id FROM kit_product WHERE product_id=%s"),
        ("quotes", "SELECT quote_id FROM quote_item WHERE product_id=%s"),
        ("estimates", """SELECT DISTINCT estimate_id FROM estimate_item
                         WHERE parts @> jsonb_build_array(jsonb_build_object('product', %s::bigint))"""),
        ("estimates", """SELECT DISTINCT estimate_id FROM (SELECT id AS estimate_id,sheet FROM estimate
                             UNION ALL SELECT estimate_id,sheet FROM estimate_revision) s
                         WHERE sheet->'rows' @> jsonb_build_array(jsonb_build_object('product', %s::bigint))"""),
        ("orders", "SELECT DISTINCT order_id FROM order_model WHERE product_id=%s ORDER BY 1")]),
    "kits": ("kit", ("kit_product", "kit_id"), [
        ("estimates", "SELECT estimate_id FROM estimate_item WHERE kit_id=%s"),
        ("orders", "SELECT order_id FROM sales_order_item WHERE kit_id=%s")]),
    "quotes": ("quote", ("quote_item", "quote_id"), [
        ("estimates", "SELECT id FROM estimate WHERE quote_id=%s")]),
    "estimates": ("estimate", ("estimate_item", "estimate_id"), [
        ("orders", """SELECT id FROM sales_order WHERE estimate_id=%s
                      UNION SELECT order_id FROM order_model WHERE estimate_id=%s ORDER BY 1""")]),
    "orders": ("sales_order", ("order_model", "order_id"), [
        ("specs", "SELECT DISTINCT sheet_id FROM order_model WHERE order_id=%s AND sheet_id IS NOT NULL ORDER BY 1")]),
    "specs": ("spec_sheet", None, []),
}


def deletion_info(db, kind, rid, *, lock=False):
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
    if kind == "estimates":
        count += db.execute("SELECT coalesce(jsonb_array_length(sheet->'rows'),0) FROM estimate WHERE id=%s", (rid,)).fetchone()[0]
    info = {"links": links, "count": count}
    if kind == "estimates":
        revisions, sent = db.execute("SELECT count(*),count(sent) FROM estimate_revision WHERE estimate_id=%s",
                                     (rid,)).fetchone()
        info.update(count=count + revisions, revisions=revisions)
        if sent:
            info["blocked"] = "고객에게 보낸 기록이 있는 견적서는 삭제할 수 없습니다."
    if kind == "orders" and db.execute("SELECT 1 FROM order_model WHERE order_id=%s AND status='투입'", (rid,)).fetchone():
        info["blocked"] = "투입한 모델이 있는 수주는 삭제할 수 없습니다. 대기로 되돌린 뒤 삭제해 주세요."
    if kind == "specs" and process.recorded(db, rid):
        info["blocked"] = "공정에서 찍은 기록이 있는 사양서는 삭제할 수 없습니다."
    return info


def delete_record(db, kind, rid, count):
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
        if kind == "specs":
            models = [row[0] for row in db.execute("SELECT id FROM order_model WHERE sheet_id=%s", (rid,))]
            lock_model_orders(db, models)
            move_models(db, models, "대기", None)
        db.execute(f"DELETE FROM {table} WHERE id=%s", (rid,))
        record(db, table, rid, "delete")
        return 200, {}


class Rest(PathConverter):
    """주소의 나머지 글자 모두. 사람이 적은 글자를 담으므로 비었거나 /로 시작해도 된다."""
    regex = ".*"


web = Blueprint("desk", __name__)
web.record_once(lambda state: state.app.url_map.converters.update(rest=Rest))


def connect():
    return psycopg.connect(current_app.config["DATABASE_URL"])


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


def read_json():
    # 화면이 Content-Type을 지정하지 않고 JSON.stringify() 결과를 보낸다.
    return json.loads(request.get_data(cache=False))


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


def register_quote(db, data):
    owner = db.execute("SELECT id FROM customer WHERE name=%s", (data["customer"],)).fetchone()
    if not owner:
        raise ValueError
    create_quote(db, data["id"], owner[0])


def edit_models(db, data):
    save_models(db, lock_current_order(db, data["order"], data["version"]), data["models"])


def scan(db, data):
    return process.scan(db, data, record=record)


def take_out(db, data):
    if refused := process.remove(db, data, record=record):
        raise Conflict(refused)


def save(action, resource, area):
    require_change(area)
    try:
        data = read_json()
        if not isinstance(data, dict):
            raise TypeError
        if action in (save_memo, link_mail):
            targets = {"order", "quote", "estimate"}
            if targets.intersection(data) != {area.removesuffix("s")}:
                return fail(400, "저장 경로와 대상 문서가 일치하지 않습니다.")
        with connect() as db:
            result = action(db, data)
    except Conflict as error:
        return fail(409, str(error))
    except psycopg.errors.UniqueViolation:
        return fail(409, "이미 요청에 추가한 제품입니다." if resource == "quote-items" else
                    "이미 저장된 내용입니다. 새로고침해 확인해 주세요.")
    except Invalid as error:
        return fail(400, str(error))
    except (KeyError, ValueError, TypeError, psycopg.IntegrityError, psycopg.DataError, OverflowError):
        abort(400)
    if resource == "process-scan":
        return json_response(result)
    if result is not None and resource in ("products", "kits", "orders", "estimates", "specs"):
        return empty_response(201, Location=url_for("desk.index", _anchor=f"{resource}/{result}"))
    response = empty_response(204)
    if action is link_mail and result is not None:
        response.headers["Mail-Version"] = result
    return response


for area, actions in {
    "products": {
        "products": lambda db, data: create_product(db, data, data["customer_id"]),
        "product-specs": update_specs,
        "kits": save_kit,
        "product-size": save_size,
    },
    "orders": {
        "orders": create_order,
        "order-models": edit_models,
        "order-status": change_model,
        "order-mails": link_mail,
        "order-memo": save_memo,
    },
    "estimates": {
        "estimates": create_estimate,
        "estimate-sheet": save_sheet,
        "estimate-status": change_status,
        "estimate-mails": link_mail,
        "prices": save_prices,
    },
    "quotes": {
        "quotes": register_quote,
        "quote-items": update_item,
        "quote-combos": save_combo,
        "quote-memo": save_memo,
        "quote-status": set_canceled,
    },
    "specifications": {
        "specs": save_spec,
    },
    "processes": {
        "process-scan": scan,
        "process-removal": take_out,
    },
}.items():
    for resource, action in actions.items():
        web.add_url_rule("/" + resource, resource, partial(save, action, resource, area), methods=["POST"])


@web.get("/products")
def catalog():
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        db.row_factory = dict_row
        catalog = {
            "products": db.execute('SELECT * FROM product ORDER BY lower(code COLLATE "C"),customer_id').fetchall(),
            "items": db.execute(f"SELECT i.* FROM quote_item i ORDER BY {ITEM_ORDER}").fetchall(),
            "combos": db.execute("SELECT * FROM quote_combo ORDER BY id").fetchall(),
            "customers": db.execute("SELECT * FROM customer ORDER BY name").fetchall(),
            "estimates": db.execute(f"""SELECT e.*,{ESTIMATE_STATUS} FROM estimate e {LATEST_REVISION}
                                        ORDER BY e.id DESC""").fetchall(),
            "revisions": db.execute("SELECT * FROM estimate_revision ORDER BY estimate_id,revision DESC").fetchall(),
            "mails": db.execute("SELECT *, xmin::text AS version FROM estimate_mail ORDER BY estimate_id,mid").fetchall(),
            "lines": db.execute("SELECT * FROM estimate_item ORDER BY id").fetchall(),
            "orders": db.execute("SELECT id,customer_id,number,memo,version,created FROM sales_order ORDER BY id DESC").fetchall(),
            "order_models": db.execute("SELECT * FROM order_model ORDER BY id").fetchall(),
            "order_mails": db.execute("SELECT *, xmin::text AS version FROM order_mail ORDER BY order_id,linked,mid").fetchall(),
            "specs": process.with_places(db),
            "processes": [{"code": code, "name": name} for code, name in process.PROCESSES.items()],
        }
        kits = {k["id"]: dict(k, items=[]) for k in db.execute("SELECT * FROM kit ORDER BY id DESC")}
        for item in db.execute("""
            SELECT kit_id, product_id AS product, quantity FROM kit_product ORDER BY kit_id, position
        """):
            kits[item.pop("kit_id")]["items"].append(item)
        catalog["kits"] = list(kits.values())
    return json_response(catalog, charset=True)


@web.get("/estimate-rows/<id18:eid>/<id18:pid>")
def estimate_product(eid, pid):
    try:
        with connect() as db:
            return json_response(product_row(db, eid, pid), charset=True)
    except Invalid as error:
        return fail(400, str(error))
    except LookupError:
        return fail(404, "이 고객사에 등록된 제품이 아닙니다. 새로고침해 확인해 주세요.")


@web.get("/estimate-rows/<id18:eid>/orders/<id18:mid>")
def estimate_order(eid, mid):
    try:
        with connect() as db:
            return json_response(order_model_row(db, eid, mid), charset=True)
    except Invalid as error:
        return fail(400, str(error))
    except LookupError:
        return fail(404, "이 고객사의 수주에 없거나 취소한 모델입니다. 새로고침해 확인해 주세요.")


@web.get("/estimate-models/<id18:eid>")
def models(eid):
    try:
        with connect() as db:
            return json_response(estimate_models(db, eid), charset=True)
    except LookupError:
        return fail(404, "다른 화면에서 삭제한 견적서입니다. 새로고침해 확인해 주세요.")
    except Conflict as error:
        return fail(409, str(error))


@web.get("/process-board")
@web.get("/process-board/<id18:seen>")
def process_board(seen=None):
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        places = process.board(db, seen)
    return empty_response(204) if places is None else json_response(places)


@web.get("/process-find/<rest:text>")
def process_find(text):
    try:
        with connect() as db:
            return json_response(process.find(db, text))
    except Invalid as error:
        return fail(400, str(error))
    except psycopg.DataError:
        abort(400)


@web.get("/spec-qr/<rest:number>")
def spec_qr(number):
    try:
        with connect() as db:
            image = process.qr(db, number)
    except psycopg.DataError:  # 번호에 NUL이 든 주소
        image = None
    if image is None:
        abort(404)
    return Response(image, mimetype="image/svg+xml")


@web.get("/data")
def data():
    with connect() as db:
        rows = PostgresMailbox(db, "staff").messages()
    return json_response([r for r in rows if not r["sent"]], charset=True)


@web.get('/<any("mail.css","mail.js","order.js","process.css","process.js","related.js","search.js","sheet.js","spec.css","spec.js"):filename>')
def asset(filename):
    mime = "text/css" if filename.endswith(".css") else "text/javascript"
    return Response((root / filename).read_bytes(), mimetype=mime)


# Explicit allowlist: never expose the repository or the whole frontend tree.
FRONTEND_ASSETS = ("app.js", "common/api.js", "common/navigation.js", "common/common.css")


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
    app = create_application(config, base_path=base_path, blueprints=[web],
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
