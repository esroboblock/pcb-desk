from contextlib import closing
from datetime import date
from decimal import Decimal
import json
import sqlite3
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

root = Path(__file__).resolve().parent
db = sqlite3.connect(root / "quotes.db")

# 기존 회사명 기반 연결을 고객사 ID로 이전한다. 견적요청과 제품의 ID는 그대로 둔다.
legacy = any(col[1] == "company" for col in db.execute("PRAGMA table_info(mail)"))
db.execute("PRAGMA foreign_keys=OFF" if legacy else "PRAGMA foreign_keys=ON")
with db:
    db.execute("BEGIN IMMEDIATE")
    db.execute("CREATE TABLE IF NOT EXISTS customer(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL)")
    if legacy:
        db.execute("INSERT INTO customer(name) SELECT DISTINCT company FROM mail ORDER BY id")
        db.execute("CREATE TEMP TABLE old_mail AS SELECT * FROM mail")
        db.execute("CREATE TEMP TABLE old_quote AS SELECT * FROM quote")
        db.execute("DROP TABLE quote")
        db.execute("DROP TABLE mail")
    db.execute("""CREATE TABLE IF NOT EXISTS mail(
        id INTEGER PRIMARY KEY, sender TEXT, sender_company_id INTEGER NOT NULL REFERENCES customer(id),
        title TEXT, body TEXT, time TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS quote(
        id INTEGER PRIMARY KEY, mid INTEGER UNIQUE NOT NULL REFERENCES mail(id),
        customer_id INTEGER NOT NULL REFERENCES customer(id),
        created TEXT DEFAULT (datetime('now','localtime')))""")
    if legacy:
        db.execute("""INSERT INTO mail SELECT id,sender,
                      (SELECT id FROM customer WHERE name=m.company),title,body,time FROM old_mail m""")
        db.execute("""INSERT INTO quote SELECT id,mid,
                      (SELECT id FROM customer WHERE name=q.customer),created FROM old_quote q""")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("고객사 이전 중 참조 오류가 발생했습니다.")

db.executescript("""
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS product(
    id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL COLLATE NOCASE, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS estimate(
    id INTEGER PRIMARY KEY,
    quote_id INTEGER NOT NULL REFERENCES quote(id),
    created TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS estimate_item(
    id INTEGER PRIMARY KEY,
    estimate_id INTEGER NOT NULL REFERENCES estimate(id),
    product_id INTEGER NOT NULL REFERENCES product(id),
    code TEXT NOT NULL, name TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity>0),
    price INTEGER CHECK(price BETWEEN 0 AND 9007199254740991),
    UNIQUE(estimate_id, product_id)
);
CREATE TABLE IF NOT EXISTS sales_order(
    id INTEGER PRIMARY KEY,
    estimate_id INTEGER UNIQUE NOT NULL REFERENCES estimate(id),
    due_date TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS sales_order_item(
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES sales_order(id),
    product_id INTEGER NOT NULL REFERENCES product(id),
    code TEXT NOT NULL, name TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity>0),
    price INTEGER NOT NULL CHECK(price>=0),
    UNIQUE(order_id,product_id)
);
CREATE TABLE IF NOT EXISTS quote_item(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quantity INTEGER CHECK(quantity IS NULL OR (typeof(quantity)='integer' AND quantity>0)),
    quote_id INTEGER NOT NULL REFERENCES quote(id),
    product_id INTEGER NOT NULL REFERENCES product(id),
    UNIQUE(quote_id, product_id)
);
""")
if db.execute("PRAGMA user_version").fetchone()[0] < 2:
    db.executemany("INSERT OR IGNORE INTO product(code,name) VALUES(?,?)", [
        ("PCB-001", "제어 보드 PCB"),
        ("SEN-001", "산업용 온도 센서 모듈"),
        ("PWR-024", "24V 전원 공급 장치"),
        ("CBL-015", "로봇용 케이블 하네스 1.5m"),
        ("CAS-001", "알루미늄 케이스"),
    ])
samples = [
    (1,"김지훈","한빛전자","제어 보드 PCB 조립 견적 요청","제어 보드 시제품 제작을 준비하고 있습니다.\n\n•  4층 PCB 100 × 80 mm\n•  SMT 조립 포함 200세트\n•  납품처 경기 성남시\n\n수량별 단가와 가장 빠른 납기일을 회신 부탁드립니다.","10:42"),
    (2,"이수민","세림테크","산업용 센서 모듈 단가 문의","온도 센서 모듈 500개와 1,000개 기준으로 견적을 부탁드립니다. 샘플 구매 가능 여부도 알려주세요.","09:28"),
    (3,"박현우","다온시스템","전원 공급 장치 추가 발주 건","지난번 공급받은 24V 전원 장치 80대의 추가 구매 견적을 요청드립니다.","어제"),
    (4,"정유진","모아로보틱스","로봇용 케이블 하네스 제작 문의","길이 1.5m 케이블 하네스 300개 제작 비용과 소요 기간을 알려주세요.","어제"),
    (5,"최민준","유진산업","알루미늄 케이스 가공 견적","알루미늄 케이스 50개 기준으로 흑색 아노다이징 비용을 포함해 견적 부탁드립니다.","어제")
]
initial_setup = db.execute("PRAGMA user_version").fetchone()[0] == 0
for mid, sender, company, title, body, time in (samples if initial_setup else []):
    db.execute("INSERT OR IGNORE INTO customer(name) VALUES(?)", (company,))
    db.execute("INSERT OR IGNORE INTO mail VALUES(?,?,(SELECT id FROM customer WHERE name=?),?,?,?)",
               (mid, sender, company, title, body, time))
if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='quote_product'").fetchone():
    # 기존 연결 중 원문에서 단일 수량이 확실한 데모 항목만 채운다.
    db.execute("""
        INSERT INTO quote_item(quote_id,product_id,quantity)
        SELECT l.quote_id,l.product_id,
               CASE WHEN q.mid=5 AND p.code='CAS-001' AND m.body LIKE '%케이스 50개%' THEN 50 END
        FROM quote_product l JOIN quote q ON q.id=l.quote_id
        JOIN mail m ON m.id=q.mid JOIN product p ON p.id=l.product_id
    """)
    db.execute("DROP TABLE quote_product")

if db.execute("PRAGMA user_version").fetchone()[0] == 0:
    company = db.execute("SELECT id FROM customer WHERE name='한빛전자'").fetchone()[0]
    mid = db.execute("INSERT INTO mail(sender,sender_company_id,title,body,time) VALUES(?,?,?,?,?)",
                     ("김지훈", company, "제어 보드와 전원 공급 장치 견적 요청",
                      "아래 두 제품의 견적과 납기일을 함께 부탁드립니다.\n\n• 제어 보드 PCB 120개\n• 24V 전원 공급 장치 30개", "11:15")).lastrowid
    qid = db.execute("INSERT INTO quote(mid,customer_id) VALUES(?,?)", (mid, company)).lastrowid
    db.executemany("INSERT INTO quote_item(quote_id,product_id,quantity) VALUES(?,(SELECT id FROM product WHERE code=?),?)",
                   [(qid, "PCB-001", 120), (qid, "PWR-024", 30)])
    db.execute("PRAGMA user_version=1")
db.commit()

# 기존 공용 제품을 고객사별로 나누고 원본 견적서와 요청의 연결을 유지한다.
if db.execute("PRAGMA user_version").fetchone()[0] < 2:
    db.execute("PRAGMA foreign_keys=OFF")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE owned_product(
            id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customer(id),
            code TEXT NOT NULL COLLATE NOCASE, name TEXT NOT NULL,
            UNIQUE(customer_id,code))""")
        sample_owners = {"PCB-001": "한빛전자", "PWR-024": "다온시스템", "CAS-001": "유진산업",
                         "SEN-001": "세림테크", "CBL-015": "모아로보틱스"}
        clients = dict(db.execute("SELECT name,id FROM customer"))
        old_products = db.execute("SELECT id,code,name FROM product ORDER BY id").fetchall()
        next_id = max(row[0] for row in old_products) + 1
        for pid, code, name in old_products:
            owners = [row[0] for row in db.execute("""
                SELECT q.customer_id FROM quote_item i JOIN quote q ON q.id=i.quote_id WHERE i.product_id=?
                UNION SELECT q.customer_id FROM estimate_item i JOIN estimate e ON e.id=i.estimate_id
                JOIN quote q ON q.id=e.quote_id WHERE i.product_id=? ORDER BY 1
            """, (pid, pid))]
            sample = clients.get(sample_owners.get(code))
            if sample and sample not in owners:
                owners.append(sample)
            if not owners:
                raise RuntimeError(f"제품 {code}의 기존 고객사를 확인할 수 없습니다.")
            for index, owner in enumerate(owners):
                target = pid if not index else next_id
                db.execute("INSERT INTO owned_product VALUES(?,?,?,?)", (target, owner, code, name))
                if index:
                    next_id += 1
                    db.execute("""UPDATE quote_item SET product_id=? WHERE product_id=? AND quote_id IN
                                  (SELECT id FROM quote WHERE customer_id=?)""", (target, pid, owner))
                    db.execute("""UPDATE estimate_item SET product_id=? WHERE product_id=? AND estimate_id IN
                                  (SELECT e.id FROM estimate e JOIN quote q ON q.id=e.quote_id
                                   WHERE q.customer_id=?)""", (target, pid, owner))
        db.execute("DROP TABLE product")
        db.execute("ALTER TABLE owned_product RENAME TO product")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("제품 고객사 이전 중 참조 오류가 발생했습니다.")
        db.execute("PRAGMA user_version=2")
def parts(db, kid):
    return [{"product": p, "quantity": qty} for p, qty in db.execute(
        "SELECT product_id,quantity FROM kit_product WHERE kit_id=? ORDER BY rowid", (kid,))]


def product_requests(db):
    db.execute("ALTER TABLE quote_item RENAME TO kit_request")
    db.execute("""CREATE TABLE quote_item(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        quote_id INTEGER NOT NULL REFERENCES quote(id),
        product_id INTEGER NOT NULL REFERENCES product(id),
        quantity INTEGER NOT NULL CHECK(typeof(quantity)='integer' AND quantity>0),
        UNIQUE(quote_id,product_id))""")
    db.execute("""INSERT INTO quote_item(quote_id,product_id,quantity)
                  SELECT q.quote_id,p.product_id,SUM(q.quantity*p.quantity)
                  FROM kit_request q JOIN kit_product p ON p.kit_id=q.kit_id
                  GROUP BY q.quote_id,p.product_id""")
    db.execute("DROP TABLE kit_request")
    db.execute("ALTER TABLE estimate_item ADD COLUMN parts TEXT NOT NULL DEFAULT '[]'")
    for iid, kid in db.execute("SELECT id,kit_id FROM estimate_item").fetchall():
        db.execute("UPDATE estimate_item SET parts=? WHERE id=?", (json.dumps(parts(db,kid)),iid))
    db.execute("PRAGMA user_version=4")


def single_kit(db, pid):
    kit = db.execute("""
        INSERT INTO kit(customer_id,name,cols,rows,width,height)
        SELECT customer_id,name,1,1,width,height FROM product WHERE id=?
    """, (pid,)).lastrowid
    db.execute("""INSERT INTO kit_product(customer_id,kit_id,product_id,quantity)
                  SELECT customer_id,?,id,1 FROM product WHERE id=?""", (kit, pid))
    return kit


def kit_snapshot(db, kid):
    name, cols, rows = db.execute("SELECT name,cols,rows FROM kit WHERE id=?", (kid,)).fetchone()
    parts = db.execute("""SELECT p.name,p.code,i.quantity FROM kit_product i
                          JOIN product p ON p.id=i.product_id WHERE i.kit_id=? ORDER BY i.rowid""",
                       (kid,)).fetchall()
    if not name:
        name = parts[0][0] + (f" 외 {len(parts)-1}종" if len(parts)>1 else "")
    composition = ", ".join(f"{code} × {qty}" for _, code, qty in parts)
    return f"K-{kid:04}", name, f"{cols}×{rows} · {composition}"


def migrate_items(db):
    # 기존 제품 한 개를 1×1 키트 한 개로 치환해 과거 수량·단가를 보존한다.
    mapping = {pid: single_kit(db, pid) for pid, in db.execute("SELECT id FROM product ORDER BY id").fetchall()}
    for table, parent, fk in (("quote_item", "quote", "quote_id"),
                              ("estimate_item", "estimate", "estimate_id"),
                              ("sales_order_item", "sales_order", "order_id")):
        db.execute(f"ALTER TABLE {table} RENAME TO previous_item")
        fields = ""
        if table != "quote_item":
            required = "NOT NULL" if table == "sales_order_item" else ""
            fields = f"code TEXT NOT NULL, name TEXT NOT NULL, composition TEXT NOT NULL, price INTEGER {required} CHECK(price>=0),"
        db.execute(f"""CREATE TABLE {table}(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            {fk} INTEGER NOT NULL REFERENCES {parent}(id),
            kit_id INTEGER NOT NULL REFERENCES kit(id),
            quantity INTEGER NOT NULL CHECK(typeof(quantity)='integer' AND quantity>0),
            {fields} UNIQUE({fk},kit_id))""")
        for pid, kid in mapping.items():
            if table == "quote_item":
                db.execute("""INSERT INTO quote_item(id,quote_id,kit_id,quantity)
                              SELECT id,quote_id,?,quantity FROM previous_item WHERE product_id=?""", (kid,pid))
            else:
                code, _, composition = kit_snapshot(db, kid)
                db.execute(f"""INSERT INTO {table}(id,{fk},kit_id,quantity,code,name,composition,price)
                               SELECT id,{fk},?,quantity,?,name,?,price FROM previous_item WHERE product_id=?""",
                           (kid,code,composition,pid))
        if db.execute(f"SELECT count(*) FROM {table}").fetchone() != db.execute("SELECT count(*) FROM previous_item").fetchone():
            raise RuntimeError("키트 이전 중 아이템 수가 일치하지 않습니다.")
        db.execute("DROP TABLE previous_item")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise RuntimeError("키트 이전 중 참조 오류가 발생했습니다.")
    db.execute("PRAGMA user_version=3")


db.execute("PRAGMA foreign_keys=ON")
with db:
    db.execute("BEGIN IMMEDIATE")
    if "width" not in {r[1] for r in db.execute("PRAGMA table_info(product)")}:
        db.execute("ALTER TABLE product ADD COLUMN width REAL CHECK(width>0)")
        db.execute("""ALTER TABLE product ADD COLUMN height REAL
                      CHECK((width IS NULL AND height IS NULL) OR
                            (width IS NOT NULL AND height IS NOT NULL AND height>0 AND width>=height))""")
    old_kit = {r[1] for r in db.execute("PRAGMA table_info(kit)")}
    upgrade = db.execute("PRAGMA user_version").fetchone()[0] < 3
    migrate = old_kit and upgrade
    if migrate:
        db.execute("ALTER TABLE kit RENAME TO old_kit")
        db.execute("ALTER TABLE kit_product RENAME TO old_kit_product")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS product_owner ON product(id,customer_id)")
    db.execute("""CREATE TABLE IF NOT EXISTS kit(
        customer_id INTEGER NOT NULL REFERENCES customer(id),
        id INTEGER PRIMARY KEY, name TEXT NOT NULL,
        cols INTEGER NOT NULL CHECK(cols>0), rows INTEGER NOT NULL CHECK(rows>0),
        width REAL, height REAL,
        CHECK((width IS NULL AND height IS NULL AND cols=1 AND rows=1) OR
              (width IS NOT NULL AND height IS NOT NULL AND width>=height AND height>0)),
        UNIQUE(id,customer_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS kit_product(
        customer_id INTEGER NOT NULL, kit_id INTEGER NOT NULL, product_id INTEGER NOT NULL,
        quantity INTEGER NOT NULL CHECK(quantity>0),
        FOREIGN KEY(kit_id,customer_id) REFERENCES kit(id,customer_id) ON DELETE CASCADE,
        FOREIGN KEY(product_id,customer_id) REFERENCES product(id,customer_id),
        PRIMARY KEY(kit_id,product_id))""")
    if migrate:
        db.execute("""INSERT INTO kit(id,name,cols,rows,width,height,customer_id)
                      SELECT k.id,k.name,k.cols,k.rows,k.width,k.height,
                             (SELECT p.customer_id FROM old_kit_product i JOIN product p ON p.id=i.product_id
                              WHERE i.kit_id=k.id ORDER BY i.rowid LIMIT 1)
                      FROM old_kit k""")
        db.execute("""INSERT INTO kit_product(kit_id,product_id,quantity,customer_id)
                      SELECT i.kit_id,i.product_id,i.quantity,k.customer_id
                      FROM old_kit_product i JOIN kit k ON k.id=i.kit_id ORDER BY i.rowid""")
        db.execute("DROP TABLE old_kit_product")
        db.execute("DROP TABLE old_kit")
    if upgrade:
        migrate_items(db)
    if db.execute("PRAGMA user_version").fetchone()[0] < 4:
        product_requests(db)
# 삭제된 문서 번호와 기존 상세 링크를 새 레코드에 재사용하지 않는다.
if db.execute("PRAGMA user_version").fetchone()[0] < 5:
    db.execute("PRAGMA foreign_keys=OFF")
    with db:
        db.execute("BEGIN IMMEDIATE")
        for table in ("quote", "estimate", "sales_order", "product", "kit"):
            ddl = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()[0]
            indexes = db.execute("""SELECT sql FROM sqlite_master
                                    WHERE type='index' AND tbl_name=? AND sql IS NOT NULL""", (table,)).fetchall()
            columns = ddl[ddl.index("("):].replace("id INTEGER PRIMARY KEY,", "id INTEGER PRIMARY KEY AUTOINCREMENT,", 1)
            db.execute(f"CREATE TABLE numbered {columns}")
            db.execute(f"INSERT INTO numbered SELECT * FROM {table}")
            db.execute(f"DROP TABLE {table}")
            db.execute(f"ALTER TABLE numbered RENAME TO {table}")
            for sql, in indexes:
                db.execute(sql)
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("번호 이전 후 연결된 데이터를 확인할 수 없습니다.")
        db.execute("PRAGMA user_version=5")
if db.execute("PRAGMA user_version").fetchone()[0] < 6:
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("ALTER TABLE product ADD COLUMN material TEXT")
        db.execute("ALTER TABLE product ADD COLUMN layers INTEGER CHECK(typeof(layers)='null' OR (typeof(layers)='integer' AND layers>0))")
        db.execute("ALTER TABLE product ADD COLUMN thickness REAL CHECK(thickness>0)")
        db.execute("PRAGMA user_version=6")
if db.execute("PRAGMA user_version").fetchone()[0] < 7:
    # 배열 크기와 관계없이 실측 전에는 키트 치수를 비워 둔다.
    db.execute("PRAGMA foreign_keys=OFF")
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT seq FROM sqlite_sequence WHERE name='kit'").fetchone()
        db.execute("""CREATE TABLE kit_new(
            customer_id INTEGER NOT NULL REFERENCES customer(id),
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            cols INTEGER NOT NULL CHECK(cols>0), rows INTEGER NOT NULL CHECK(rows>0),
            width REAL, height REAL,
            CHECK((width IS NULL AND height IS NULL) OR
                  (width IS NOT NULL AND height IS NOT NULL AND width>=height AND height>0)),
            UNIQUE(id,customer_id))""")
        db.execute("INSERT INTO kit_new SELECT customer_id,id,name,cols,rows,width,height FROM kit")
        db.execute("DROP TABLE kit")
        db.execute("ALTER TABLE kit_new RENAME TO kit")
        if previous:
            db.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name='kit'", previous)
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("키트 이전 후 연결된 데이터를 확인할 수 없습니다.")
        db.execute("PRAGMA user_version=7")
# 기존 메일은 보존하고 제품 사양이 포함된 데모 메일을 한 번만 추가한다.
with db:
    db.execute("BEGIN IMMEDIATE")
    if db.execute("PRAGMA user_version").fetchone()[0] < 8:
        inquiries = [
            ("최민준", "유진산업", "LED 조명 기판 600개 제작 문의", "11:32",
             "방열용 기판입니다. 제작 기간도 함께 알려 주세요.",
             [("YJ-LED12 · LED 조명 기판", "알루미늄 PCB · 1층 · 두께 1.5 mm", "120 × 20 mm", "1 × 6", "600개")]),
            ("정유진", "모아로보틱스", "로봇 관절용 엔코더 보드 시제품 견적", "11:48",
             "조립 전 동작 검증용 소량 주문입니다. 빠른 출고가 가능한지 궁금합니다.",
             [("MR-ENC02 · 엔코더 보드", "FR-4 · 4층 · 두께 0.8 mm", "32.5 × 28 mm", "3 × 4", "50개")]),
            ("박현우", "다온시스템", "산업용 게이트웨이 메인 보드 단가 요청", "13:05",
             "개별 기판으로 납품해 주세요. 초도 물량 기준으로 부탁드립니다.",
             [("DS-GW10 · 게이트웨이 메인 보드", "FR-4 · 8층 · 두께 1.6 mm", "160 × 105 mm", "1 × 1", "35개")]),
            ("이수민", "세림테크", "압력 센서와 신호 변환 보드 2종 견적", "13:27",
             "두 품목은 별도 배열로 제작하고 견적서는 한 장으로 부탁드립니다.",
             [("SR-PS01 · 압력 센서 보드", "FR-4 · 4층 · 두께 1.0 mm", "45 × 25 mm", "4 × 3", "360개"),
              ("SR-AD03 · 신호 변환 보드", "FR-4 · 2층 · 두께 1.6 mm", "65 × 40 mm", "2 × 2", "120개")]),
            ("정유진", "모아로보틱스", "그리퍼용 연성 회로 기판 제작 문의", "14:10",
             "아래 배열 기준으로 견적 부탁드립니다. 수량은 낱개 기준입니다.",
             [("MR-FPC07 · 그리퍼 연결 기판", "폴리이미드 · 2층 · 두께 0.2 mm", "85.2 × 12.5 mm", "2 × 8", "320개")]),
            ("김지훈", "한빛전자", "모터 제어 보드 120개와 전원 보드 45개 견적 요청", "14:35",
             "아래 두 품목의 견적과 납기를 부탁드립니다. 배열 단위로 수량을 올려도 됩니다.",
             [("HB-MC04 · 모터 제어 보드", "FR-4 · 4층 · 두께 1.6 mm", "100 × 80 mm", "3 × 2", "120개"),
              ("HB-PW02 · 전원 보드", "FR-4 · 2층 · 두께 2.0 mm", "70 × 50 mm", "2 × 2", "45개")]),
        ]
        for sender, company, title, time, message, products in inquiries:
            body = message + "\n\n"
            for product, specs, size, grid, quantity in products:
                body += (f"• {product}\n{specs}\n제품 크기 {size} · 배열 {grid} (가로 × 세로)\n"
                         f"요청 수량 {quantity}\n\n")
            db.execute("""INSERT INTO mail(sender,sender_company_id,title,body,time)
                          SELECT ?,id,?,?,? FROM customer WHERE name=?""",
                       (sender,title,body.strip(),time,company))
        db.execute("PRAGMA user_version=8")
    if db.execute("PRAGMA user_version").fetchone()[0] < 9:
        db.execute("""INSERT INTO mail(sender,sender_company_id,title,body,time)
                      SELECT '정유진',id,?,?, '15:20' FROM customer WHERE name='모아로보틱스'""",
                   ("[혼합 키트] 로봇 제어 보드와 통신 보드 2종 동시 배열 요청",
                    """로봇 한 대에 제어 보드 2개와 통신 보드 1개가 들어갑니다.
두 제품을 한 키트에 함께 배열해 100키트 기준으로 견적 부탁드립니다.

• MR-CTRL01 · 로봇 제어 보드
FR-4 · 4층 · 두께 1.6 mm
제품 크기 60 × 40 mm · 요청 수량 200개

• MR-COM01 · 통신 보드
FR-4 · 4층 · 두께 1.6 mm
제품 크기 60 × 40 mm · 요청 수량 100개

희망 배열은 가로 3개 × 세로 1개입니다.
왼쪽부터 [제어 보드] [제어 보드] [통신 보드] 순서로 배치해 주세요.
간격과 외곽 여백을 제외한 키트 크기는 180 × 40 mm입니다.

혼합 키트당 단가와 100키트 전체 금액, 납기일을 알려 주세요."""))
        db.execute("PRAGMA user_version=9")
db.close()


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
                         VALUES(?,?,?,?,?,?,?,?)""",
                      (owner,code.strip(),name.strip(),*specs)).lastrowid
    kid = db.execute("INSERT INTO kit(customer_id,name,cols,rows,width,height) VALUES(?,?,?,?,?,?)",
                     (owner, name.strip(), cols, rows, w, h)).lastrowid
    db.execute("INSERT INTO kit_product(customer_id,kit_id,product_id,quantity) VALUES(?,?,?,?)",
               (owner, kid, pid, cols * rows))
    return pid


def update_specs(db, data):
    if type(data["product"]) is not int or not db.execute(
            "UPDATE product SET material=?,layers=?,thickness=?,width=?,height=? WHERE id=?",
            (*product_specs(data),data["product"])).rowcount:
        raise ValueError


def save_size(db, data):
    w, h = dimensions(data)
    if type(data["product"]) is not int or not db.execute(
            "UPDATE product SET width=?,height=? WHERE id=?",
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
    owner = db.execute("SELECT customer_id FROM product WHERE id=?", (items[0]["product"],)).fetchone()
    if not owner:
        raise ValueError
    values = (name.strip(), cols, rows, w, h, owner[0])
    kid = data.get("id")
    if kid is None:
        kid = db.execute("INSERT INTO kit(name,cols,rows,width,height,customer_id) VALUES(?,?,?,?,?,?)", values).lastrowid
    else:
        if type(kid) is not int or not db.execute(
                "UPDATE kit SET name=?,cols=?,rows=?,width=?,height=? WHERE customer_id=? AND id=?", (*values,kid)).rowcount:
            raise ValueError
        db.execute("DELETE FROM kit_product WHERE kit_id=?", (kid,))
    db.executemany("INSERT INTO kit_product(kit_id,product_id,quantity,customer_id) VALUES(?,?,?,?)",
                   ((kid, i["product"], i["quantity"], owner[0]) for i in items))
    return kid


def update_item(db, data):
    qid = data["quote"]
    pid = data.get("product")
    if type(qid) is not int:
        raise ValueError
    action = data["action"]
    if action in ("remove", "edit") and type(data["item"]) is not int:
        raise ValueError
    if action == "remove":
        if not db.execute("DELETE FROM quote_item WHERE id=? AND quote_id=?", (data["item"], qid)).rowcount:
            raise ValueError
        return
    qty = data["quantity"]
    if type(qty) is not int or not 1 <= qty <= 9007199254740991:
        raise ValueError
    if action == "edit":
        if not db.execute("UPDATE quote_item SET quantity=? WHERE id=? AND quote_id=?",
                          (qty, data["item"], qid)).rowcount:
            raise ValueError
        return
    owner = db.execute("SELECT customer_id FROM quote WHERE id=?", (qid,)).fetchone()
    if not owner:
        raise ValueError
    if action == "create":
        pid = create_product(db, data, owner[0])
    if type(pid) is not int or action not in ("add", "create"):
        raise ValueError
    if not db.execute("SELECT 1 FROM product WHERE id=? AND customer_id=?", (pid, owner[0])).fetchone():
        raise ValueError
    db.execute("INSERT INTO quote_item(quote_id,product_id,quantity) VALUES(?,?,?)", (qid, pid, qty))


def insert_line(db, eid, kid, qty, price=None):
    db.execute("""INSERT INTO estimate_item(estimate_id,kit_id,quantity,price,code,name,composition,parts)
                  VALUES(?,?,?,?,?,?,?,?)""",
               (eid,kid,qty,price,*kit_snapshot(db,kid),json.dumps(parts(db,kid))))


def create_estimate(db, data):
    qid = data["quote"]
    if type(qid) is not int:
        raise ValueError
    eid = db.execute("INSERT INTO estimate(quote_id) VALUES(?)", (qid,)).lastrowid
    items = db.execute("SELECT product_id,quantity FROM quote_item WHERE quote_id=? ORDER BY id", (qid,)).fetchall()
    if not items:
        raise ValueError
    for pid, qty in items:
        found = db.execute("""SELECT k.id FROM kit k JOIN kit_product p ON p.kit_id=k.id
                              WHERE p.product_id=? AND k.cols=1 AND k.rows=1 ORDER BY k.id LIMIT 1""",
                           (pid,)).fetchone()
        insert_line(db, eid, found[0] if found else single_kit(db,pid), qty)
    return eid


def save_prices(db, data):
    eid, lines = data["estimate"], data["lines"]
    if type(eid) is not int or not isinstance(lines,list) or not lines:
        raise ValueError
    db.execute("BEGIN IMMEDIATE")
    owner = db.execute("""SELECT q.customer_id FROM estimate e JOIN quote q ON q.id=e.quote_id
                          WHERE e.id=?""", (eid,)).fetchone()
    if not owner:
        raise ValueError
    existing = {kid: iid for iid,kid in db.execute(
        "SELECT id,kit_id FROM estimate_item WHERE estimate_id=?", (eid,))}
    used = set()
    for line in lines:
        kid, qty, price = line["kit_id"], line["quantity"], line["price"]
        if type(kid) is not int or kid in used or type(qty) is not int or not 1 <= qty <= 9007199254740991:
            raise ValueError
        if price is not None and (type(price) is not int or not 0 <= price <= 9007199254740991):
            raise ValueError
        used.add(kid)
        if kid in existing:
            db.execute("UPDATE estimate_item SET quantity=?,price=? WHERE id=?", (qty,price,existing[kid]))
        else:
            if not db.execute("SELECT 1 FROM kit WHERE id=? AND customer_id=?", (kid,owner[0])).fetchone():
                raise ValueError
            if line["parts"] != parts(db,kid):
                raise ValueError
            insert_line(db,eid,kid,qty,price)
    for kid in existing.keys()-used:
        db.execute("DELETE FROM estimate_item WHERE id=?", (existing[kid],))


def shortages(db, eid):
    needed = dict(db.execute("""SELECT i.product_id,i.quantity FROM quote_item i
                                JOIN estimate e ON i.quote_id=e.quote_id WHERE e.id=?""", (eid,)))
    for qty, raw in db.execute("SELECT quantity,parts FROM estimate_item WHERE estimate_id=?", (eid,)):
        for part in json.loads(raw):
            pid = part["product"]
            if pid in needed:
                needed[pid] -= qty*part["quantity"]
    return {str(pid): n for pid,n in needed.items() if n>0}


def register_order(db, data):
    eid, due = data["estimate"], data["due_date"]
    if type(eid) is not int or date.fromisoformat(due).isoformat() != due:
        raise ValueError
    oid = db.execute("INSERT INTO sales_order(estimate_id,due_date) VALUES(?,?)",
                     (eid, due)).lastrowid
    # 수량이나 부족분이 달라지면 최신 내용을 다시 확인한다.
    quantities = {str(i): n for i,n in db.execute(
        "SELECT id,quantity FROM estimate_item WHERE estimate_id=?", (eid,))}
    if quantities != data["quantities"] or shortages(db,eid) != data.get("shortages",{}):
        raise ValueError
    prices = {str(i): price for i, price in db.execute(
        "SELECT id,price FROM estimate_item WHERE estimate_id=?", (eid,))}
    if not prices or None in prices.values() or prices != data["prices"]:
        raise ValueError
    db.execute("""
        INSERT INTO sales_order_item(order_id,kit_id,code,name,composition,quantity,price)
        SELECT ?,kit_id,code,name,composition,quantity,price FROM estimate_item
        WHERE estimate_id=? ORDER BY id
    """, (oid, eid))
    return oid


# 상세 화면별 직접 참조와 함께 삭제되는 구성 행을 구분한다.
RECORDS = {
    "mail": ("mail", None, [
        ("quotes", "SELECT id FROM quote WHERE mid=?")]),
    "customers": ("customer", None, [
        ("mail", "SELECT id FROM mail WHERE sender_company_id=?"),
        ("quotes", "SELECT id FROM quote WHERE customer_id=?"),
        ("products", "SELECT id FROM product WHERE customer_id=?"),
        ("kits", "SELECT id FROM kit WHERE customer_id=?")]),
    "products": ("product", None, [
        ("kits", "SELECT kit_id FROM kit_product WHERE product_id=?"),
        ("quotes", "SELECT quote_id FROM quote_item WHERE product_id=?"),
        ("estimates", """SELECT DISTINCT i.estimate_id FROM estimate_item i, json_each(i.parts) p
                         WHERE json_extract(p.value,'$.product')=?""")]),
    "kits": ("kit", ("kit_product", "kit_id"), [
        ("estimates", "SELECT estimate_id FROM estimate_item WHERE kit_id=?"),
        ("orders", "SELECT order_id FROM sales_order_item WHERE kit_id=?")]),
    "quotes": ("quote", ("quote_item", "quote_id"), [
        ("estimates", "SELECT id FROM estimate WHERE quote_id=?")]),
    "estimates": ("estimate", ("estimate_item", "estimate_id"), [
        ("orders", "SELECT id FROM sales_order WHERE estimate_id=?")]),
    "orders": ("sales_order", ("sales_order_item", "order_id"), []),
}


def deletion_info(db, kind, rid):
    table, child, checks = RECORDS[kind]
    if not db.execute(f"SELECT 1 FROM {table} WHERE id=?", (rid,)).fetchone():
        return None
    links = [{"kind": target, "id": row[0]} for target, sql in checks
             for row in db.execute(sql, (rid,))]
    count = 0
    if child:
        child_table, key = child
        count = db.execute(f"SELECT count(*) FROM {child_table} WHERE {key}=?", (rid,)).fetchone()[0]
    return {"links": links, "count": count}


def delete_record(db, kind, rid, count):
    db.execute("BEGIN IMMEDIATE")
    info = deletion_info(db, kind, rid)
    if info is None:
        return 404, {}
    if info["links"] or info["count"] != count:
        return 409, info
    table, child, _ = RECORDS[kind]
    if child:
        child_table, key = child
        db.execute(f"DELETE FROM {child_table} WHERE {key}=?", (rid,))
    db.execute(f"DELETE FROM {table} WHERE id=?", (rid,))
    return 200, {}


class App(BaseHTTPRequestHandler):
    timeout = 15

    def record_action(self, remove):
        try:
            _, route, kind, raw_id = self.path.split("/")
            if route != "records" or kind not in RECORDS:
                return self.send_error(404)
            rid = int(raw_id)
            with closing(sqlite3.connect(root / "quotes.db")) as db, db:
                db.execute("PRAGMA foreign_keys=ON")
                if remove:
                    count = int(self.headers["X-Item-Count"])
                    code, info = delete_record(db, kind, rid, count)
                else:
                    db.execute("BEGIN")
                    info = deletion_info(db, kind, rid)
                    code = 200 if info else 404
        except (TypeError, ValueError, OverflowError):
            return self.send_error(400)
        except sqlite3.IntegrityError:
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

    def do_POST(self):
        if self.path not in ("/quotes", "/quote-items", "/estimates", "/prices", "/orders", "/kits", "/product-size", "/products", "/product-specs"):
            return self.send_error(404)
        try:
            created = None
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with closing(sqlite3.connect(root / "quotes.db")) as db, db:
                db.execute("PRAGMA foreign_keys=ON")
                if not isinstance(data, dict):
                    raise ValueError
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
                else:
                    db.execute("INSERT INTO quote(mid,customer_id) VALUES(?,(SELECT id FROM customer WHERE name=?)) ON CONFLICT(mid) DO NOTHING",
                           (data["id"], data["customer"]))
        except sqlite3.IntegrityError as error:
            return self.send_error(409 if "product.code" in str(error) or "sales_order.estimate_id" in str(error) else 400)
        except (KeyError, ValueError, TypeError, sqlite3.Error, OverflowError):
            return self.send_error(400)
        if created is not None:
            self.send_response(201)
            self.send_header("Location", f"/#{self.path[1:]}/{created}")
        else:
            self.send_response(204)
        self.end_headers()

    def do_GET(self):
        if self.path.startswith("/records/"):
            return self.record_action(False)
        if self.path == "/products":
            with closing(sqlite3.connect(root / "quotes.db")) as db:
                db.row_factory = sqlite3.Row
                db.execute("BEGIN")
                products = list(map(dict, db.execute("SELECT * FROM product ORDER BY code,customer_id")))
                items = list(map(dict, db.execute("SELECT * FROM quote_item ORDER BY id")))
                customers = list(map(dict, db.execute("SELECT * FROM customer ORDER BY name")))
                estimates = list(map(dict, db.execute("SELECT * FROM estimate ORDER BY id DESC")))
                lines = list(map(dict, db.execute("SELECT * FROM estimate_item ORDER BY id")))
                for line in lines:
                    line["parts"] = json.loads(line["parts"])
                orders = list(map(dict, db.execute("SELECT * FROM sales_order ORDER BY id DESC")))
                order_items = list(map(dict, db.execute("SELECT * FROM sales_order_item ORDER BY id")))
                kits = {k["id"]: dict(k, items=[]) for k in db.execute("SELECT * FROM kit ORDER BY id DESC")}
                for kid, pid, qty in db.execute("SELECT kit_id,product_id,quantity FROM kit_product ORDER BY rowid"):
                    kits[kid]["items"].append({"product": pid, "quantity": qty})
                body = json.dumps({"kits": list(kits.values()), "orders": orders, "order_items": order_items, "products": products, "items": items, "customers": customers,
                                   "estimates": estimates, "lines": lines}).encode()
            mime = "application/json"
        elif self.path == "/data":
            with closing(sqlite3.connect(root / "quotes.db")) as db:
                db.row_factory = sqlite3.Row
                rows = db.execute("""
                    SELECT m.*,s.name AS company,q.id AS qid,q.customer_id,c.name AS customer,q.created
                    FROM mail m JOIN customer s ON s.id=m.sender_company_id
                    LEFT JOIN quote q ON q.mid=m.id
                    LEFT JOIN customer c ON c.id=q.customer_id ORDER BY m.id DESC
                """)
                body = json.dumps(list(map(dict, rows))).encode()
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


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8765), App).serve_forever()
