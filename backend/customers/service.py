"""고객사 조회와 기존 샘플 생성·삭제. 연결과 트랜잭션은 호출자가 소유한다."""
from psycopg.rows import dict_row, tuple_row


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
    return {"links": links, "count": 0}


def delete_customer(db, cid, count, *, record=None):
    """기존 삭제 결과를 반환한다. HTTP 권한과 사용자 이력 문맥은 진입점에서 전달한다."""
    with db.transaction():
        info = deletion_info(db, cid, lock=True)
        if info is None:
            return 404, {}
        if info["links"] or info["count"] != count:
            return 409, info
        db.execute("DELETE FROM customer WHERE id=%s", (cid,))
        if record is not None:
            record(db, "customer", cid, "delete")
        return 200, {}
