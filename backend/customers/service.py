"""고객사 조회와 기존 샘플 생성·삭제. 연결과 트랜잭션은 호출자가 소유한다."""
import re

from psycopg.rows import dict_row, tuple_row

from backend.common import documents
from backend.common.documents import MAX_TEXT, Conflict, Invalid, read_text


def list_customers(db):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("SELECT * FROM customer ORDER BY name").fetchall()


def get_customer(db, cid, *, lock=False):
    clause = " FOR KEY SHARE" if lock else ""
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(f"SELECT * FROM customer WHERE id=%s{clause}", (cid,)).fetchone()


def find_customer(db, name):
    with db.cursor(row_factory=tuple_row) as cursor:
        found = cursor.execute("SELECT id FROM customer WHERE name=%s", (name,)).fetchone()
        return found[0] if found else None


def create_customer(db, name):
    """기존 합성 샘플 생성용. HTTP 등록/수정 기능을 제공하지 않는다."""
    with db.cursor(row_factory=tuple_row) as cursor:
        return cursor.execute("INSERT INTO customer(name) VALUES (%s) RETURNING id", (name,)).fetchone()[0]


def find_or_create_customer(db, name):
    found = find_customer(db, name)
    return found if found is not None else create_customer(db, name)


def list_contacts(db):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("SELECT * FROM customer_contact ORDER BY name,id").fetchall()


def save_contact(db, cid, name, address, *, record=None):
    """확인한 메일의 보낸 사람을 고객사의 담당자로 저장한다. 이미 저장된 주소면 이름을 덮어쓰지 않고, 주소가 없으면 저장하지 않는다."""
    with db.cursor(row_factory=tuple_row) as cursor:
        saved = cursor.execute("""
            INSERT INTO customer_contact(customer_id,name,address)
            SELECT %s,%s,address FROM lower(btrim(%s)) AS address WHERE address<>''
            ON CONFLICT DO NOTHING RETURNING id
        """, (cid, name.strip()[:MAX_TEXT], address)).fetchone()
    if saved and record is not None:
        record(db, "customer", cid, "contact_add", related=saved[0])


def change_contact(db, data, *, record=None):
    """담당자의 이름과 주소를 고치거나 지운다. 화면이 읽은 버전일 때만 바꾼다. 안내에는 주소를 적지 않는다."""
    contact, version, action = data["contact"], data["version"], data["action"]
    if type(contact) is not int or type(version) is not int or action not in ("edit", "remove"):
        raise ValueError
    with db.cursor(row_factory=tuple_row) as cursor:
        # 고객사를 먼저 잠가, 메일을 올리며 담당자를 더하는 요청이나 고객사의 삭제와 차례를 지킨다.
        owner = cursor.execute("""SELECT id FROM customer WHERE id=(SELECT customer_id FROM customer_contact WHERE id=%s)
                                  FOR UPDATE""", (contact,)).fetchone()
        current = owner and cursor.execute("SELECT name,address FROM customer_contact WHERE id=%s AND version=%s",
                                           (contact, version)).fetchone()
        if not current:
            raise Conflict("다른 화면에서 고치거나 지운 담당자입니다. 새로고침해 확인해 주세요.")
        if action == "remove":
            cursor.execute("DELETE FROM customer_contact WHERE id=%s", (contact,))
        else:
            name, address = read_text(data["name"], MAX_TEXT, "담당자 이름은"), read_text(data["address"], MAX_TEXT, "메일 주소는")
            if not name:
                raise Invalid("담당자 이름을 적어 주세요.")
            if not re.fullmatch(r"[^\s@]+@[^\s@]+", address):
                raise Invalid("메일 주소를 확인해 주세요.")
            address, = cursor.execute("SELECT lower(%s)", (address,)).fetchone()
            if (name, address) == current:
                return
            # DB의 오류 기록에 주소가 남지 않도록 유일 제약에 걸리기 전에 본다.
            if cursor.execute("SELECT 1 FROM customer_contact WHERE customer_id=%s AND address=%s AND id<>%s",
                              (owner[0], address, contact)).fetchone():
                raise Conflict("이미 이 고객사의 담당자로 저장된 주소입니다.")
            cursor.execute("UPDATE customer_contact SET name=%s,address=%s,version=version+1 WHERE id=%s", (name, address, contact))
    if record is not None:
        record(db, "customer", owner[0], "contact_" + action, related=contact)


# 공통 삭제 API의 기존 직접 참조 순서와 SQL을 보존한다.
_DELETION_CHECKS = (
    ("mail", "SELECT id FROM mail WHERE sender_company_id=%s"),
    ("quotes", "SELECT id FROM quote WHERE customer_id=%s"),
    ("estimates", "SELECT id FROM estimate WHERE customer_id=%s"),
    ("orders", "SELECT id FROM sales_order WHERE customer_id=%s"),
    ("products", "SELECT id FROM product WHERE customer_id=%s"),
    ("kits", "SELECT id FROM kit WHERE customer_id=%s"),
)


def deletion_info(db, cid, *, lock=False):
    clause = " FOR UPDATE" if lock else ""
    with db.cursor(row_factory=tuple_row) as cursor:
        if not cursor.execute(f"SELECT 1 FROM customer WHERE id=%s{clause}", (cid,)).fetchone():
            return None
        links = [{"kind": target, "id": row[0]} for target, sql in _DELETION_CHECKS
                 for row in cursor.execute(sql, (cid,))]
        # 담당자는 삭제를 막지 않고 함께 지운다.
        contacts, = cursor.execute("SELECT count(*) FROM customer_contact WHERE customer_id=%s", (cid,)).fetchone()
    return {"links": links, "count": contacts}


def _remove(db, cid):
    db.execute("DELETE FROM customer_contact WHERE customer_id=%s", (cid,))
    db.execute("DELETE FROM customer WHERE id=%s", (cid,))


def delete_customer(db, cid, count, *, record=None):
    """기존 삭제 결과를 반환한다. HTTP 권한과 사용자 이력 문맥은 진입점에서 전달한다."""
    return documents.delete_document(db, "customer", cid, count, inspect=deletion_info, remove=_remove, record=record)
