from contextlib import closing
import json
import sqlite3
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

root = Path(__file__).resolve().parent
db = sqlite3.connect(root / "quotes.db")

db.executescript("""
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS mail(id INTEGER PRIMARY KEY, sender TEXT, company TEXT UNIQUE, title TEXT, body TEXT, time TEXT);
CREATE TABLE IF NOT EXISTS quote(id INTEGER PRIMARY KEY, mid INTEGER UNIQUE NOT NULL REFERENCES mail, customer TEXT NOT NULL REFERENCES mail(company), created TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS product(
    id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL COLLATE NOCASE, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quote_product(
    quote_id INTEGER NOT NULL REFERENCES quote(id),
    product_id INTEGER NOT NULL REFERENCES product(id),
    PRIMARY KEY(quote_id, product_id)
);
""")
db.executemany("INSERT OR IGNORE INTO product(code,name) VALUES(?,?)", [
    ("PCB-001", "제어 보드 PCB"),
    ("SEN-001", "산업용 온도 센서 모듈"),
    ("PWR-024", "24V 전원 공급 장치"),
    ("CBL-015", "로봇용 케이블 하네스 1.5m"),
    ("CAS-001", "알루미늄 케이스"),
])
db.executemany("INSERT OR IGNORE INTO mail VALUES(?,?,?,?,?,?)", [
    (1,"김지훈","한빛전자","제어 보드 PCB 조립 견적 요청","제어 보드 시제품 제작을 준비하고 있습니다.\n\n•  4층 PCB 100 × 80 mm\n•  SMT 조립 포함 200세트\n•  납품처 경기 성남시\n\n수량별 단가와 가장 빠른 납기일을 회신 부탁드립니다.","10:42"),
    (2,"이수민","세림테크","산업용 센서 모듈 단가 문의","온도 센서 모듈 500개와 1,000개 기준으로 견적을 부탁드립니다. 샘플 구매 가능 여부도 알려주세요.","09:28"),
    (3,"박현우","다온시스템","전원 공급 장치 추가 발주 건","지난번 공급받은 24V 전원 장치 80대의 추가 구매 견적을 요청드립니다.","어제"),
    (4,"정유진","모아로보틱스","로봇용 케이블 하네스 제작 문의","길이 1.5m 케이블 하네스 300개 제작 비용과 소요 기간을 알려주세요.","어제"),
    (5,"최민준","유진산업","알루미늄 케이스 가공 견적","알루미늄 케이스 50개 기준으로 흑색 아노다이징 비용을 포함해 견적 부탁드립니다.","어제")
])
db.commit()
db.close()


def update_product(db, data):
    qid = data["quote"]
    pid = data.get("product")
    if type(qid) is not int:
        raise ValueError
    if data["action"] == "create":
        code, name = data["code"], data["name"]
        if not isinstance(code, str) or not isinstance(name, str):
            raise ValueError
        code, name = code.strip(), name.strip()
        if not (1 <= len(code) <= 32 and 1 <= len(name) <= 100):
            raise ValueError
        pid = db.execute("INSERT INTO product(code,name) VALUES(?,?)", (code, name)).lastrowid
    if type(pid) is not int:
        raise ValueError
    if data["action"] == "unlink":
        db.execute("DELETE FROM quote_product WHERE quote_id=? AND product_id=?", (qid, pid))
    elif data["action"] in ("link", "create"):
        db.execute("INSERT OR IGNORE INTO quote_product VALUES(?,?)", (qid, pid))
    else:
        raise ValueError


class App(BaseHTTPRequestHandler):
    timeout = 15

    def do_POST(self):
        if self.path not in ("/quotes", "/quote-products"):
            return self.send_error(404)
        try:
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with closing(sqlite3.connect(root / "quotes.db")) as db, db:
                db.execute("PRAGMA foreign_keys=ON")
                if self.path == "/quote-products":
                    update_product(db, data)
                else:
                    db.execute("INSERT INTO quote(mid,customer) VALUES(?,?) ON CONFLICT(mid) DO NOTHING",
                           (data["id"], data["customer"]))
        except sqlite3.IntegrityError as error:
            return self.send_error(409 if "product.code" in str(error) else 400)
        except (KeyError, ValueError, TypeError, sqlite3.Error, OverflowError):
            return self.send_error(400)
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        if self.path == "/products":
            with closing(sqlite3.connect(root / "quotes.db")) as db:
                db.row_factory = sqlite3.Row
                products = list(map(dict, db.execute("SELECT * FROM product ORDER BY code")))
                links = list(map(dict, db.execute("SELECT * FROM quote_product")))
                body = json.dumps({"products": products, "links": links}).encode()
            mime = "application/json"
        elif self.path == "/data":
            with closing(sqlite3.connect(root / "quotes.db")) as db:
                db.row_factory = sqlite3.Row
                rows = db.execute("SELECT mail.*,quote.id AS qid,customer,created FROM mail LEFT JOIN quote ON mid=mail.id ORDER BY mail.id")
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
