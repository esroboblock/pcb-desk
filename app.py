import argparse
import json
import re
from datetime import date, datetime
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from database import check_database, connect

root = Path(__file__).resolve().parent


class Conflict(Exception):
    """다른 요청이 먼저 저장한 상태를 덮어쓰지 않는다. 메시지는 화면에 그대로 보여 준다."""


def parts(db, kid):
    return [{"product": p, "quantity": qty} for p, qty in db.execute(
        "SELECT product_id,quantity FROM kit_product WHERE kit_id=%s ORDER BY position", (kid,))]


def single_kit(db, pid):
    kit = db.execute("""
        INSERT INTO kit(customer_id,name,cols,rows,width,height)
        SELECT customer_id,name,1,1,width,height FROM product WHERE id=%s RETURNING id
    """, (pid,)).fetchone()[0]
    db.execute("""INSERT INTO kit_product(customer_id,kit_id,product_id,quantity)
                  SELECT customer_id,%s,id,1 FROM product WHERE id=%s""", (kit, pid))
    return kit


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
        raise ValueError
    return w, h


def product_specs(data):
    material = data.get("material", "")
    layers, thickness = data.get("layers"), data.get("thickness")
    if not isinstance(material, str) or len(material.strip()) > 100:
        raise ValueError
    if layers is not None and (type(layers) is not int or not 1 <= layers <= 9007199254740991):
        raise ValueError
    if thickness is not None and (type(thickness) not in (float, int) or not 0 < thickness < float("inf")):
        raise ValueError
    w, h = data.get("width"), data.get("height")
    if w is not None or h is not None:
        w, h = dimensions(data)
        w, h = max(w,h), min(w,h)
    return material.strip() or None, layers, thickness, w, h


def create_product(db, data, owner):
    code, name = data["code"], data["name"]
    if type(owner) is not int or not isinstance(code, str) or not isinstance(name, str):
        raise ValueError
    if not (1 <= len(code.strip()) <= 32 and 1 <= len(name.strip()) <= 100):
        raise ValueError
    cols, rows = (data["cols"], data["rows"]) if "cols" in data or "rows" in data else (1, 1)
    validate_grid(cols, rows)
    specs = product_specs(data)
    w, h = specs[-2:]
    if w is not None:
        w, h = float(Decimal(str(w)) * cols), float(Decimal(str(h)) * rows)
        if max(w, h) == float("inf"):
            raise ValueError
        if w < h:
            cols, rows, w, h = rows, cols, h, w
    pid = db.execute("""INSERT INTO product(customer_id,code,name,material,layers,thickness,width,height)
                         VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                      (owner,code.strip(),name.strip(),*specs)).fetchone()[0]
    kid = db.execute("INSERT INTO kit(customer_id,name,cols,rows,width,height) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id",
                     (owner, name.strip(), cols, rows, w, h)).fetchone()[0]
    db.execute("INSERT INTO kit_product(customer_id,kit_id,product_id,quantity) VALUES(%s,%s,%s,%s)",
               (owner, kid, pid, cols * rows))
    return pid


def update_specs(db, data):
    if type(data["product"]) is not int or not db.execute(
            "UPDATE product SET material=%s,layers=%s,thickness=%s,width=%s,height=%s WHERE id=%s",
            (*product_specs(data),data["product"])).rowcount:
        raise ValueError


def save_size(db, data):
    w, h = dimensions(data)
    if type(data["product"]) is not int or not db.execute(
            "UPDATE product SET width=%s,height=%s WHERE id=%s",
            (max(w,h), min(w,h), data["product"])).rowcount:
        raise ValueError


def validate_grid(cols, rows):
    if any(type(n) is not int or n < 1 for n in (cols, rows)) or not 1 <= cols*rows <= 9007199254740991:
        raise ValueError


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
    if w < h:
        cols, rows, w, h = rows, cols, h, w
    owner = db.execute("SELECT customer_id FROM product WHERE id=%s", (items[0]["product"],)).fetchone()
    if not owner:
        raise ValueError
    values = (name.strip(), cols, rows, w, h, owner[0])
    kid = data.get("id")
    if kid is None:
        kid = db.execute("INSERT INTO kit(name,cols,rows,width,height,customer_id) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id", values).fetchone()[0]
    else:
        if type(kid) is not int or not db.execute(
                "UPDATE kit SET name=%s,cols=%s,rows=%s,width=%s,height=%s WHERE customer_id=%s AND id=%s", (*values,kid)).rowcount:
            raise ValueError
        db.execute("DELETE FROM kit_product WHERE kit_id=%s", (kid,))
    with db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO kit_product(kit_id,product_id,quantity,customer_id,position)
            VALUES(%s,%s,%s,%s,%s)
        """, ((kid, i["product"], i["quantity"], owner[0], pos) for pos, i in enumerate(items)))
    return kid


def create_quote(db, mid, customer_id):
    if type(mid) is not int or not db.execute("SELECT 1 FROM mail WHERE id=%s FOR UPDATE", (mid,)).fetchone():
        raise ValueError
    found = db.execute("SELECT id FROM quote WHERE mid=%s", (mid,)).fetchone()
    if found:
        return found[0]
    # 같은 날짜의 등록은 이 행의 잠금을 기다리므로 순번이 겹치지 않는다.
    day, last = db.execute("""
        INSERT INTO quote_counter(day,last) VALUES ((CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Seoul')::date,1)
        ON CONFLICT(day) DO UPDATE SET last=quote_counter.last+1 RETURNING day,last
    """).fetchone()
    return db.execute("INSERT INTO quote(mid,customer_id,number) VALUES(%s,%s,%s) RETURNING id",
                      (mid, customer_id, f"Q{day:%y%m%d}{last:04}")).fetchone()[0]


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
    lock_quote(db, qid)
    if canceled and db.execute("SELECT 1 FROM estimate WHERE quote_id=%s", (qid,)).fetchone():
        raise Conflict("이미 견적서를 만들어 취소할 수 없습니다.")
    db.execute("UPDATE quote SET canceled=%s WHERE id=%s", (canceled, qid))


def update_item(db, data):
    qid = data["quote"]
    pid = data.get("product")
    owner = lock_open_quote(db, qid)
    action = data["action"]
    if action in ("remove", "edit") and type(data["item"]) is not int:
        raise ValueError
    if action == "remove":
        if not db.execute("DELETE FROM quote_item WHERE id=%s AND quote_id=%s", (data["item"], qid)).rowcount:
            raise ValueError
        return
    qty = data["quantity"]
    if type(qty) is not int or not 1 <= qty <= 9007199254740991:
        raise ValueError
    if action == "edit":
        if not db.execute("UPDATE quote_item SET quantity=%s WHERE id=%s AND quote_id=%s",
                          (qty, data["item"], qid)).rowcount:
            raise ValueError
        return
    if action == "create":
        pid = create_product(db, data, owner)
    if type(pid) is not int or action not in ("add", "create"):
        raise ValueError
    if not db.execute("SELECT 1 FROM product WHERE id=%s AND customer_id=%s", (pid, owner)).fetchone():
        raise ValueError
    db.execute("INSERT INTO quote_item(quote_id,product_id,quantity) VALUES(%s,%s,%s)", (qid, pid, qty))


def insert_line(db, eid, kid, qty, price=None):
    db.execute("""INSERT INTO estimate_item(estimate_id,kit_id,quantity,price,code,name,composition,parts)
                  VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
               (eid,kid,qty,price,*kit_snapshot(db,kid),Jsonb(parts(db,kid))))


def create_estimate(db, data):
    qid = data["quote"]
    lock_open_quote(db, qid)
    eid = db.execute("INSERT INTO estimate(quote_id) VALUES(%s) RETURNING id", (qid,)).fetchone()[0]
    items = db.execute("SELECT product_id,quantity FROM quote_item WHERE quote_id=%s ORDER BY id", (qid,)).fetchall()
    if not items:
        raise ValueError
    for pid, qty in items:
        found = db.execute("""SELECT k.id FROM kit k JOIN kit_product p ON p.kit_id=k.id
                              WHERE p.product_id=%s AND k.cols=1 AND k.rows=1 ORDER BY k.id LIMIT 1 FOR SHARE OF k, p""",
                           (pid,)).fetchone()
        insert_line(db, eid, found[0] if found else single_kit(db,pid), qty)
    return eid


def save_prices(db, data):
    eid, lines, version = data["estimate"], data["lines"], data["version"]
    if type(eid) is not int or type(version) is not int or not isinstance(lines, list) or not lines:
        raise ValueError
    with db.transaction():
        # 수주 등록 및 삭제와 같은 견적서 행을 잠근다. 이전 버전의 변경은 거부한다.
        owner = db.execute("""
            UPDATE estimate e SET version = version + 1
            FROM quote q
            WHERE e.id=%s AND e.version=%s AND q.id=e.quote_id
            RETURNING q.customer_id
        """, (eid, version)).fetchone()
        if not owner:
            raise Conflict
        save_lines(db, eid, owner[0], lines)


def save_lines(db, eid, customer_id, lines):
    existing = {kid: iid for iid,kid in db.execute(
        "SELECT id,kit_id FROM estimate_item WHERE estimate_id=%s", (eid,))}
    used = set()
    for line in lines:
        kid, qty, price = line["kit_id"], line["quantity"], line["price"]
        if type(kid) is not int or kid in used or type(qty) is not int or not 1 <= qty <= 9007199254740991:
            raise ValueError
        if price is not None and (type(price) is not int or not 0 <= price <= 9007199254740991):
            raise ValueError
        used.add(kid)
        if kid in existing:
            db.execute("UPDATE estimate_item SET quantity=%s,price=%s WHERE id=%s", (qty,price,existing[kid]))
        else:
            if not db.execute("SELECT 1 FROM kit WHERE id=%s AND customer_id=%s FOR SHARE",
                              (kid, customer_id)).fetchone():
                raise ValueError
            if line["parts"] != parts(db,kid):
                raise ValueError
            insert_line(db,eid,kid,qty,price)
    for kid in existing.keys()-used:
        db.execute("DELETE FROM estimate_item WHERE id=%s", (existing[kid],))


def shortages(db, eid):
    needed = dict(db.execute("""SELECT i.product_id,i.quantity FROM quote_item i
                                JOIN estimate e ON i.quote_id=e.quote_id WHERE e.id=%s""", (eid,)))
    for qty, raw in db.execute("SELECT quantity,parts FROM estimate_item WHERE estimate_id=%s", (eid,)):
        for part in raw:
            pid = part["product"]
            if pid in needed:
                needed[pid] -= qty*part["quantity"]
    return {str(pid): n for pid,n in needed.items() if n>0}


def register_order(db, data):
    eid, due = data["estimate"], data["due_date"]
    due_date = date.fromisoformat(due)
    if type(eid) is not int or due_date.isoformat() != due:
        raise ValueError
    with db.transaction():
        # 견적서와 요청을 잠근 뒤 확인한 수량·가격·부족분을 같은 트랜잭션에서 복사한다.
        if not db.execute("""
            SELECT e.id FROM estimate e JOIN quote q ON q.id=e.quote_id
            WHERE e.id=%s FOR UPDATE OF e FOR SHARE OF q
        """, (eid,)).fetchone():
            raise ValueError
        lines = db.execute("""
            SELECT id, quantity, price FROM estimate_item WHERE estimate_id=%s FOR UPDATE
        """, (eid,)).fetchall()
        quantities = {str(i): qty for i, qty, _ in lines}
        prices = {str(i): price for i, _, price in lines}
        if not prices or None in prices.values() or prices != data["prices"]:
            raise ValueError
        if quantities != data["quantities"] or shortages(db, eid) != data.get("shortages", {}):
            raise ValueError
        oid = db.execute("""
            INSERT INTO sales_order(estimate_id,due_date) VALUES(%s,%s) RETURNING id
        """, (eid, due_date)).fetchone()[0]
        db.execute("""
            INSERT INTO sales_order_item(order_id,kit_id,code,name,composition,quantity,price)
            SELECT %s,kit_id,code,name,composition,quantity,price FROM estimate_item
            WHERE estimate_id=%s ORDER BY id
        """, (oid, eid))
        return oid


# 상세 화면별 직접 참조와 함께 삭제되는 구성 행을 구분한다.
RECORDS = {
    "mail": ("mail", None, [
        ("quotes", "SELECT id FROM quote WHERE mid=%s")]),
    "customers": ("customer", None, [
        ("mail", "SELECT id FROM mail WHERE sender_company_id=%s"),
        ("quotes", "SELECT id FROM quote WHERE customer_id=%s"),
        ("products", "SELECT id FROM product WHERE customer_id=%s"),
        ("kits", "SELECT id FROM kit WHERE customer_id=%s")]),
    "products": ("product", None, [
        ("kits", "SELECT kit_id FROM kit_product WHERE product_id=%s"),
        ("quotes", "SELECT quote_id FROM quote_item WHERE product_id=%s"),
        ("estimates", """SELECT DISTINCT estimate_id FROM estimate_item
                         WHERE parts @> jsonb_build_array(jsonb_build_object('product', %s::bigint))""")]),
    "kits": ("kit", ("kit_product", "kit_id"), [
        ("estimates", "SELECT estimate_id FROM estimate_item WHERE kit_id=%s"),
        ("orders", "SELECT order_id FROM sales_order_item WHERE kit_id=%s")]),
    "quotes": ("quote", ("quote_item", "quote_id"), [
        ("estimates", "SELECT id FROM estimate WHERE quote_id=%s")]),
    "estimates": ("estimate", ("estimate_item", "estimate_id"), [
        ("orders", "SELECT id FROM sales_order WHERE estimate_id=%s")]),
    "orders": ("sales_order", ("sales_order_item", "order_id"), []),
}


def deletion_info(db, kind, rid, *, lock=False):
    table, child, checks = RECORDS[kind]
    clause = " FOR UPDATE" if lock else ""
    if not db.execute(f"SELECT 1 FROM {table} WHERE id=%s{clause}", (rid,)).fetchone():
        return None
    links = [{"kind": target, "id": row[0]} for target, sql in checks
             for row in db.execute(sql, (rid,))]
    count = 0
    if child:
        child_table, key = child
        count = db.execute(f"SELECT count(*) FROM {child_table} WHERE {key}=%s", (rid,)).fetchone()[0]
    return {"links": links, "count": count}


def delete_record(db, kind, rid, count):
    with db.transaction():
        info = deletion_info(db, kind, rid, lock=True)
        if info is None:
            return 404, {}
        if info["links"] or info["count"] != count:
            return 409, info
        table, child, _ = RECORDS[kind]
        if child:
            child_table, key = child
            db.execute(f"DELETE FROM {child_table} WHERE {key}=%s", (rid,))
        db.execute(f"DELETE FROM {table} WHERE id=%s", (rid,))
        return 200, {}


def json_date(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError


class App(BaseHTTPRequestHandler):
    timeout = 15

    def parse_request(self):
        if not super().parse_request():
            return False
        prefix = self.server.prefix
        path, separator, query = self.path.partition("?")
        if prefix and path == prefix:
            self.send_response(308)
            self.send_header("Location", prefix + "/" + separator + query)
            self.end_headers()
            return False
        if not path.startswith(prefix + "/"):
            self.send_error(404)
            return False
        self.path = path[len(prefix):]
        return True

    def record_action(self, remove):
        try:
            _, route, kind, raw_id = self.path.split("/")
            if route != "records" or kind not in RECORDS:
                return self.send_error(404)
            rid = int(raw_id)
            with connect() as db:
                if remove:
                    count = int(self.headers["X-Item-Count"])
                    code, info = delete_record(db, kind, rid, count)
                else:
                    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                    info = deletion_info(db, kind, rid)
                    code = 200 if info else 404
        except (TypeError, ValueError, OverflowError):
            return self.send_error(400)
        except psycopg.IntegrityError:
            return self.send_error(409)
        body = json.dumps(info).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_DELETE(self):
        self.record_action(True)

    def fail(self, code, message):
        body = json.dumps({"message": message}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path not in ("/quotes", "/quote-status", "/quote-items", "/estimates", "/prices", "/orders", "/kits", "/product-size", "/products", "/product-specs"):
            return self.send_error(404)
        try:
            created = None
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with connect() as db:
                if not isinstance(data, dict):
                    raise TypeError
                if self.path == "/products":
                    created = create_product(db, data, data["customer_id"])
                elif self.path == "/product-specs":
                    update_specs(db, data)
                elif self.path == "/kits":
                    created = save_kit(db, data)
                elif self.path == "/product-size":
                    save_size(db, data)
                elif self.path == "/orders":
                    created = register_order(db, data)
                elif self.path == "/estimates":
                    created = create_estimate(db, data)
                elif self.path == "/prices":
                    save_prices(db, data)
                elif self.path == "/quote-items":
                    update_item(db, data)
                elif self.path == "/quote-status":
                    set_canceled(db, data)
                else:
                    owner = db.execute("SELECT id FROM customer WHERE name=%s", (data["customer"],)).fetchone()
                    if not owner:
                        raise ValueError
                    create_quote(db, data["id"], owner[0])
        except Conflict as error:
            return self.fail(409, str(error))
        except psycopg.errors.UniqueViolation:
            message = {"/quote-items": "이미 요청에 있거나 등록된 제품입니다.",
                       "/products": "이 고객사에 이미 등록된 제품 코드입니다."}.get(self.path)
            return self.fail(409, message or "이미 저장된 내용입니다. 새로고침해 확인해 주세요.")
        except (KeyError, ValueError, TypeError, psycopg.IntegrityError, psycopg.DataError, OverflowError):
            return self.send_error(400)
        if created is not None:
            self.send_response(201)
            self.send_header("Location", f"{self.server.prefix}/#{self.path[1:]}/{created}")
        else:
            self.send_response(204)
        self.end_headers()

    def do_GET(self):
        if self.path.startswith("/records/"):
            return self.record_action(False)
        if self.path == "/products":
            with connect() as db:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                db.row_factory = dict_row
                catalog = {
                    "products": db.execute('SELECT * FROM product ORDER BY lower(code COLLATE "C"),customer_id').fetchall(),
                    "items": db.execute("SELECT * FROM quote_item ORDER BY id").fetchall(),
                    "customers": db.execute("SELECT * FROM customer ORDER BY name").fetchall(),
                    "estimates": db.execute("SELECT * FROM estimate ORDER BY id DESC").fetchall(),
                    "lines": db.execute("SELECT * FROM estimate_item ORDER BY id").fetchall(),
                    "orders": db.execute("SELECT * FROM sales_order ORDER BY id DESC").fetchall(),
                    "order_items": db.execute("SELECT * FROM sales_order_item ORDER BY id").fetchall(),
                }
                kits = {k["id"]: dict(k, items=[]) for k in db.execute("SELECT * FROM kit ORDER BY id DESC")}
                for item in db.execute("""
                    SELECT kit_id, product_id AS product, quantity FROM kit_product ORDER BY kit_id, position
                """):
                    kits[item.pop("kit_id")]["items"].append(item)
                catalog["kits"] = list(kits.values())
            body = json.dumps(catalog, default=json_date).encode()
            mime = "application/json"
        elif self.path == "/data":
            with connect() as db:
                db.row_factory = dict_row
                rows = db.execute("""
                    SELECT m.*,s.name AS company,q.id AS qid,q.customer_id,c.name AS customer,q.created,
                           q.number,CASE WHEN q.canceled THEN '취소'
                               WHEN EXISTS(SELECT 1 FROM estimate e WHERE e.quote_id=q.id) THEN '완료'
                               WHEN q.id IS NOT NULL THEN '접수' END AS status
                    FROM mail m JOIN customer s ON s.id=m.sender_company_id
                    LEFT JOIN quote q ON q.mid=m.id
                    LEFT JOIN customer c ON c.id=q.customer_id ORDER BY m.id DESC
                """).fetchall()
            body = json.dumps(rows, default=json_date).encode()
            mime = "application/json"
        elif self.path == "/":
            body = (root / "index.html").read_bytes()
            mime = "text/html"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def create_server(port=8765, host="127.0.0.1", base_path="/"):
    if not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]*", base_path):
        raise SystemExit("기준 경로는 / 또는 /next/ 형식으로 지정하세요.")
    prefix = base_path.rstrip("/")
    check_database(allow_demo=not prefix)
    server = ThreadingHTTPServer((host, port), App)
    server.prefix = prefix
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--base-path", default="/")
    with create_server(**vars(parser.parse_args())) as server:
        server.serve_forever()
