"""고객사와 담당자의 조회·추가·고치기·사용 중지·삭제. 연결과 트랜잭션은 호출자가 소유한다."""
import re

from psycopg.rows import dict_row, tuple_row

from backend.common import documents
from backend.common.documents import MAX_TEXT, Conflict, Invalid, read_text
from backend.common.names import SAME_NAME, read_name

MAX_NAME = 100
MAX_PHONE = 50


def list_customers(db):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("SELECT * FROM customer ORDER BY active DESC,name").fetchall()


def get_customer(db, cid, *, lock=False):
    clause = " FOR KEY SHARE" if lock else ""
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(f"SELECT * FROM customer WHERE id=%s{clause}", (cid,)).fetchone()


def open_customer(db, cid):
    """새 업무를 시작할 고객사. 지웠거나 사용하지 않는 고객사면 거절하고, 업무를 만들 때까지 중지하거나 지우지 못하게 잠근다."""
    if type(cid) is not int:
        raise ValueError
    customer = get_customer(db, cid, lock=True)
    if not customer:
        raise Conflict("다른 화면에서 삭제한 고객사입니다. 새로고침해 확인해 주세요.")
    if not customer["active"]:
        raise Conflict(f"사용하지 않는 고객사입니다: {customer['name']}. 새 업무를 시작하려면 고객사 상세에서 [다시 사용]을 눌러 주세요.")
    return customer


def find_customer(db, name):
    with db.cursor(row_factory=tuple_row) as cursor:
        found = cursor.execute("SELECT id FROM customer WHERE name=%s", (name,)).fetchone()
        return found[0] if found else None


def create_customer(db, name):
    """합성 샘플 생성용. 화면에서 추가하는 것은 add_customer다."""
    with db.cursor(row_factory=tuple_row) as cursor:
        return cursor.execute("INSERT INTO customer(name) VALUES (%s) RETURNING id", (name,)).fetchone()[0]


def find_or_create_customer(db, name):
    found = find_customer(db, name)
    return found if found is not None else create_customer(db, name)


def same_customer(db, name, *, other_than=None):
    """이름이 같은 고객사가 이미 있다는 알림. 없으면 None이다. 번호를 함께 돌려주어 화면에서 바로 고르게 하고, 사용하지 않는 고객사면 고를 수 없으므로 상태만 알린다."""
    with db.cursor(row_factory=tuple_row) as cursor:
        found = cursor.execute(f"SELECT id,name,active FROM customer WHERE {SAME_NAME.format('name')}={SAME_NAME.format('%s::text')} AND id IS DISTINCT FROM %s",
                               (name, other_than)).fetchone()
    if found and not found[2]:
        return Conflict(f"이미 있는 고객사이며 ‘사용 안 함’ 상태입니다: {found[1]}. 고객사 상세에서 [다시 사용]을 눌러 주세요.")
    return found and Conflict(f"이미 있는 고객사입니다: {found[1]}", customer=found[0])


def add_customer(db, data, *, record=None):
    """화면에서 적은 이름으로 고객사를 추가하고 번호를 돌려준다. 같은 이름이 있으면 새로 만들지 않고 그 고객사를 알린다."""
    name = read_name(data["name"], MAX_NAME, "고객사")
    with db.cursor(row_factory=tuple_row) as cursor:
        # 같은 이름을 추가하는 중인 요청이 있으면 끝나기를 기다린다.
        added = cursor.execute("INSERT INTO customer(name) VALUES (%s) ON CONFLICT DO NOTHING RETURNING id", (name,)).fetchone()
    if not added:
        raise same_customer(db, name) or Conflict("다른 화면에서 같은 이름의 고객사를 바꾸고 있습니다. 다시 추가해 주세요.")
    if record is not None:
        record(db, "customer", added[0], "add")
    return added[0]


def rename_customer(db, data, *, record=None):
    """고객사의 이름을 고친다. 화면이 읽은 버전일 때만 바꾼다. 견적서와 사양서에 저장한 글자는 그대로다."""
    cid, version, name = data["customer"], data["version"], read_name(data["name"], MAX_NAME, "고객사")
    if type(cid) is not int or type(version) is not int:
        raise ValueError
    with db.cursor(row_factory=tuple_row) as cursor:
        current = cursor.execute("SELECT name FROM customer WHERE id=%s AND version=%s FOR UPDATE", (cid, version)).fetchone()
        if not current:
            raise Conflict("다른 화면에서 고치거나 삭제한 고객사입니다. 새로고침해 확인해 주세요.")
        if name == current[0]:
            return
        taken = same_customer(db, name, other_than=cid)
        if taken:
            raise taken
        cursor.execute("UPDATE customer SET name=%s,version=version+1 WHERE id=%s", (name, cid))
    if record is not None:
        record(db, "customer", cid, "rename")


def change_active(db, data, *, record=None):
    """고객사를 사용하지 않게 하거나 다시 사용한다. 화면이 읽은 버전일 때만 바꾼다. 담당자의 값과 이어진 업무는 그대로다."""
    cid, version, active = data["customer"], data["version"], data["active"]
    if type(cid) is not int or type(version) is not int or type(active) is not bool:
        raise ValueError
    with db.cursor(row_factory=tuple_row) as cursor:
        # 이 고객사로 업무를 만드는 요청(open_customer, choose_contact)과 차례를 지킨다.
        current = cursor.execute("SELECT active FROM customer WHERE id=%s AND version=%s FOR UPDATE", (cid, version)).fetchone()
        if not current:
            raise Conflict("다른 화면에서 고치거나 삭제한 고객사입니다. 새로고침해 확인해 주세요.")
        if current[0] == active:
            return
        cursor.execute("UPDATE customer SET active=%s,version=version+1 WHERE id=%s", (active, cid))
    if record is not None:
        record(db, "customer", cid, "activate" if active else "deactivate")


def list_contacts(db):
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("SELECT * FROM customer_contact ORDER BY active DESC,name,id").fetchall()


def save_contact(db, cid, name, address, *, record=None):
    """확인한 메일의 보낸 사람을 고객사의 담당자로 저장한다. 이미 저장된 주소면 이름을 덮어쓰지 않고, 주소가 없으면 저장하지 않는다.

    이름을 모르면 주소를 이름으로 적는다. 사용하지 않는 담당자의 주소면 새 담당자가 된다."""
    with db.cursor(row_factory=tuple_row) as cursor:
        saved = cursor.execute("""
            INSERT INTO customer_contact(customer_id,name,address)
            SELECT %s,coalesce(nullif(%s,''),left(address,%s)),address FROM lower(btrim(%s)) AS address WHERE address<>''
            ON CONFLICT DO NOTHING RETURNING id
        """, (cid, name.strip()[:MAX_TEXT], MAX_TEXT, address)).fetchone()
    if saved and record is not None:
        record(db, "customer", cid, "contact_add", related=saved[0])


def contact_at(db, cid, address):
    """이 고객사에 저장한 주소의 담당자 번호. 없거나 고객사나 담당자를 사용하지 않으면 None이다."""
    with db.cursor(row_factory=tuple_row) as cursor:
        found = cursor.execute("""SELECT k.id FROM customer_contact k JOIN customer c ON c.id=k.customer_id AND c.active AND k.active
                                  WHERE k.customer_id=%s AND k.address=lower(btrim(%s)) AND k.address<>''""", (cid, address)).fetchone()
    return found and found[0]


def choose_contact(db, cid, contact):
    """화면에서 새로 고른 담당자의 이름과 전화. 이 고객사의 사용 중인 담당자가 아니면 거절하고, 이을 때까지 중지하거나 지우지 못하게 고객사를 잠근다.

    이미 이어진 담당자를 그대로 두는 저장에서는 부르지 않는다."""
    if type(contact) is not int:
        raise ValueError
    open_customer(db, cid)
    with db.cursor(row_factory=tuple_row) as cursor:
        found = cursor.execute("SELECT name,phone,active FROM customer_contact WHERE id=%s AND customer_id=%s", (contact, cid)).fetchone()
    if not found:
        raise Conflict("고른 담당자가 이 고객사에 없습니다. 다른 화면에서 지웠을 수 있습니다. 담당자를 다시 골라 주세요.")
    if not found[2]:
        raise Conflict("고른 담당자는 ‘사용 안 함’ 상태입니다. 담당자를 다시 골라 주세요.")
    return found[:2]


def party(db, cid, contact=None):
    """업무에 남길 거래처 네 항목(고객사명, 담당자명, 이메일, 전화). 고르지 않았거나 적지 않은 것은 빈 글자다. 다른 고객사의 담당자는 읽지 않는다."""
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("""SELECT c.name AS customer,coalesce(k.name,'') AS person,coalesce(k.address,'') AS email,
                                        coalesce(k.phone,'') AS phone
                                 FROM customer c LEFT JOIN customer_contact k ON k.id=%s AND k.customer_id=c.id
                                 WHERE c.id=%s""", (contact, cid)).fetchone()


def contact_using(cursor, cid, address, *, other_than=None):
    """이 고객사에서 같은 주소를 쓰는 사용 중인 담당자의 번호와 이름. 고객사를 잠근 뒤에 부른다."""
    return cursor.execute("""SELECT id,name FROM customer_contact WHERE customer_id=%s AND address=%s AND address<>'' AND active
                             AND id IS DISTINCT FROM %s""", (cid, address, other_than)).fetchone()


def read_contact(cursor, cid, data, *, phone="", other_than=None, active=True):
    """저장할 담당자의 이름, 주소, 전화. 주소와 전화는 비울 수 있다. 사용하지 않는 담당자의 주소는 겹쳐도 된다. 고객사를 잠근 뒤에 부른다."""
    name, address = read_text(data["name"], MAX_TEXT, "담당자 이름은"), read_text(data["address"], MAX_TEXT, "메일 주소는")
    phone = read_text(data.get("phone", phone), MAX_PHONE, "전화번호는")
    if not name:
        raise Invalid("담당자 이름을 적어 주세요.")
    if address and not re.fullmatch(r"[^\s@]+@[^\s@]+", address):
        raise Invalid("메일 주소를 확인해 주세요.")
    address, = cursor.execute("SELECT lower(%s)", (address,)).fetchone()
    # DB의 오류 기록에 주소가 남지 않도록 유일 색인에 걸리기 전에 본다.
    same = active and contact_using(cursor, cid, address, other_than=other_than)
    if same:
        raise Conflict("이미 이 고객사의 담당자로 저장된 주소입니다.", contact=same[0])
    return name, address, phone


def add_contact(db, data, *, record=None):
    """화면에서 적은 담당자를 고객사에 추가하고 번호를 돌려준다."""
    cid = data["customer"]
    if type(cid) is not int:
        raise ValueError
    with db.cursor(row_factory=tuple_row) as cursor:
        if not cursor.execute("SELECT 1 FROM customer WHERE id=%s FOR UPDATE", (cid,)).fetchone():
            raise Conflict("다른 화면에서 삭제한 고객사입니다. 새로고침해 확인해 주세요.")
        added, = cursor.execute("INSERT INTO customer_contact(customer_id,name,address,phone) VALUES (%s,%s,%s,%s) RETURNING id",
                                (cid, *read_contact(cursor, cid, data))).fetchone()
    if record is not None:
        record(db, "customer", cid, "contact_add", related=added)
    return added


def used_in_work(cursor, field, value):
    """field(id나 customer_id)가 value인 담당자 가운데 견적이나 수주에 이었거나 이은 적이 있는 사람이 있는지. 업무에서 뺐어도 이력에 번호가 남는다.

    빼는 저장이 사이에 끝나도 놓치지 않게 연결과 이력을 한 번에 읽는다."""
    return cursor.execute(f"""SELECT 1 FROM customer_contact k WHERE k.{field}=%s AND (
                                  EXISTS(SELECT 1 FROM quote WHERE contact_id=k.id) OR EXISTS(SELECT 1 FROM sales_order WHERE contact_id=k.id)
                                  OR EXISTS(SELECT 1 FROM business_history WHERE related_id=k.id AND target_kind IN ('quote','sales_order')
                                            AND action IN ('contact','contact_release'))) LIMIT 1""", (value,)).fetchone() is not None


def change_contact(db, data, *, record=None):
    """담당자를 추가하거나(add) 고치거나(edit) 사용하지 않거나(deactivate) 다시 사용하거나(activate) 지운다(remove).

    화면이 읽은 버전일 때만 바꾼다. 견적이나 발주에 이어졌거나 이어진 적이 있는 담당자는 지우지 않는다. 안내에는 주소를 적지 않는다."""
    action = data["action"]
    if action == "add":
        return add_contact(db, data, record=record)
    contact, version = data["contact"], data["version"]
    if type(contact) is not int or type(version) is not int or action not in ("edit", "remove", "activate", "deactivate"):
        raise ValueError
    with db.cursor(row_factory=tuple_row) as cursor:
        # 고객사를 먼저 잠가, 메일을 올리며 담당자를 더하거나 고르는 요청, 고객사의 삭제와 차례를 지킨다.
        owner = cursor.execute("""SELECT id FROM customer WHERE id=(SELECT customer_id FROM customer_contact WHERE id=%s)
                                  FOR UPDATE""", (contact,)).fetchone()
        current = owner and cursor.execute("SELECT name,address,phone,active FROM customer_contact WHERE id=%s AND version=%s",
                                           (contact, version)).fetchone()
        if not current:
            raise Conflict("다른 화면에서 고치거나 지운 담당자입니다. 새로고침해 확인해 주세요.")
        *before, active = current
        if action == "remove":
            if used_in_work(cursor, "id", contact):
                raise Conflict("견적이나 발주에 이은 적이 있는 담당자라 삭제할 수 없습니다. 더 쓰지 않으려면 [사용 안 함]을 눌러 주세요.")
            cursor.execute("DELETE FROM customer_contact WHERE id=%s", (contact,))
        elif action in ("activate", "deactivate"):
            if active == (action == "activate"):
                return
            same = not active and contact_using(cursor, owner[0], before[1], other_than=contact)
            if same:
                raise Conflict(f"같은 메일 주소를 쓰는 담당자가 있어 다시 사용할 수 없습니다: {same[1] or '이름 없음'}. 어느 한쪽의 주소를 고친 뒤 다시 눌러 주세요.")
            cursor.execute("UPDATE customer_contact SET active=NOT active,version=version+1 WHERE id=%s", (contact,))
        else:
            # 전화 칸이 없던 화면에서 고치면 전화는 그대로 둔다.
            values = read_contact(cursor, owner[0], data, phone=before[2], other_than=contact, active=active)
            if values == tuple(before):
                return
            cursor.execute("UPDATE customer_contact SET name=%s,address=%s,phone=%s,version=version+1 WHERE id=%s", (*values, contact))
    if record is not None:
        record(db, "customer", owner[0], "contact_" + action, related=contact)


# 공통 삭제 API의 기존 직접 참조 순서와 SQL을 보존한다.
_DELETION_CHECKS = (
    ("mail", "SELECT id FROM mail WHERE sender_company_id=%s"),
    ("quotes", "SELECT id FROM quote WHERE customer_id=%s AND mid IS NOT NULL"),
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
        # 업무에 쓴 적이 없는 담당자는 삭제를 막지 않고 함께 지운다.
        contacts, = cursor.execute("SELECT count(*) FROM customer_contact WHERE customer_id=%s", (cid,)).fetchone()
        info = {"links": links, "count": contacts}
        # 이어진 자료를 모두 지웠어도 업무 이력에 남은 담당자는 지키고, 고객사와 함께 남긴다.
        if used_in_work(cursor, "customer_id", cid):
            info["blocked"] = "견적이나 발주에 이은 적이 있는 담당자가 있어 고객사를 삭제할 수 없습니다. 더 쓰지 않으려면 [사용 안 함]을 눌러 주세요."
    return info


def _remove(db, cid):
    db.execute("DELETE FROM customer_contact WHERE customer_id=%s", (cid,))
    db.execute("DELETE FROM customer WHERE id=%s", (cid,))


def delete_customer(db, cid, count, *, record=None):
    """기존 삭제 결과를 반환한다. HTTP 권한과 사용자 이력 문맥은 진입점에서 전달한다."""
    return documents.delete_document(db, "customer", cid, count, inspect=deletion_info, remove=_remove, record=record)
