"""견적서와 수주에 이은 메일과 메일 삭제. 보관과 수집은 mail_store와 mail_sync가 맡고 여기서는 부르지 않는다."""
from psycopg.rows import tuple_row

from backend.common import documents
from backend.common.documents import MAX_TEXT, Conflict, Invalid

# 이력의 종류마다 연결을 두는 테이블과 문서 번호의 열이다.
LINKS = {"estimate": ("quote_mail", "quote_id"), "sales_order": ("order_mail", "order_id")}


def lock_mail(db, mid, clause="FOR UPDATE"):
    if type(mid) is not int:
        raise ValueError
    if not db.execute(f"SELECT 1 FROM mail JOIN mailbox_entry ON mid=id WHERE id=%s AND mailbox='staff' {clause}", (mid,)).fetchone():
        raise Conflict("다른 화면에서 삭제한 메일입니다. 새로고침해 확인해 주세요.")


def link_mail(db, kind, rid, data, *, lock, record=None):
    """문서에 메일을 메모와 함께 잇거나(link) 메모를 고치거나(update) 뺀다(remove). 문서 내용이 아니므로 버전은 올리지 않는다.

    lock은 고칠 수 있는 문서인지 잠가 확인한다. 이은 뒤와 메모를 고친 뒤에는 연결의 새 버전을 돌려준다."""
    mid, action, note = data["mail"], data["action"], data.get("note", "")
    if type(mid) is not int or action not in ("link", "update", "remove") or not isinstance(note, str):
        raise ValueError
    if len(note.strip()) > MAX_TEXT:
        raise Invalid(f"메모는 {MAX_TEXT}자 이내로 입력해 주세요.")
    table, key = LINKS[kind]
    if action == "link":
        # 잇는 동안 다른 화면에서 삭제하지 못하게 한다. 발주를 올릴 때처럼 문서보다 먼저 잠가야 서로를 기다리지 않는다.
        lock_mail(db, mid, "FOR SHARE")
    lock(db, rid)
    # 편집 화면이 읽은 행의 버전이다. 메모가 같아도 연결을 다시 만들면 xmin이 바뀐다.
    if action != "link":
        version = data.get("version")
        if not isinstance(version, str):
            raise Conflict("메일 연결을 다시 불러오려면 새로고침해 주세요.")
        if action == "remove":
            if kind == "estimate" and db.execute("SELECT 1 FROM quote WHERE id=%s AND mid=%s", (rid, mid)).fetchone():
                raise Conflict("최초 접수한 원본 메일은 연결을 해제할 수 없습니다.")
            if not db.execute(f"DELETE FROM {table} WHERE {key}=%s AND mid=%s AND xmin::text=%s", (rid, mid, version)).rowcount:
                raise Conflict("메일 연결이나 메모가 바뀌어 빼지 않았습니다. 최신 내용을 확인해 주세요.")
            if record is not None:
                record(db, kind, rid, "mail_remove", related=mid)
            return None
        if "note" not in data:
            raise ValueError
        updated = db.execute(f"UPDATE {table} SET note=%s WHERE {key}=%s AND mid=%s AND xmin::text=%s RETURNING xmin::text,old.note IS DISTINCT FROM new.note",
                             (note.strip(), rid, mid, version)).fetchone()
        if not updated:
            raise Conflict("다른 화면에서 연결이나 메모를 바꿨습니다. 작성한 메모는 저장되지 않았습니다.")
        if updated[1] and record is not None:
            record(db, kind, rid, "mail_note", related=mid)
        return updated[0]
    # 견적서를 만들기 전에는 원본 메일이 연결 표에 없다.
    if kind == "estimate" and db.execute("SELECT 1 FROM quote WHERE id=%s AND mid=%s", (rid, mid)).fetchone():
        raise Conflict("이 견적을 접수한 원본 메일입니다.")
    linked = db.execute(f"""INSERT INTO {table}({key},mid,note) VALUES(%s,%s,%s)
                            ON CONFLICT({key},mid) DO NOTHING RETURNING xmin::text""", (rid, mid, note.strip())).fetchone()
    if not linked:
        raise Conflict("이미 연결한 메일입니다. 새로고침해 메모를 확인해 주세요.")
    if record is not None:
        record(db, kind, rid, "mail_link", related=mid)
    return linked[0]


# 메일을 쓰고 있어 지울 수 없게 하는 기록. 업무 화면의 주소와 번호로 알린다.
_USED_BY = (
    ("quotes", "SELECT id FROM quote WHERE mid=%s"),
    ("estimates", "SELECT l.quote_id FROM quote_mail l JOIN quote q ON q.id=l.quote_id WHERE l.mid=%s AND l.mid IS DISTINCT FROM q.mid ORDER BY 1"),
    ("orders", "SELECT order_id FROM order_mail WHERE mid=%s ORDER BY 1"),
    ("sent", "SELECT r.id FROM mail m JOIN mail r ON r.reply_to=m.id WHERE m.id=%s AND m.source='legacy'"),
)


def deletion_info(db, mid, *, lock=False):
    """직원이 받은 메일만 지운다. 이어진 업무와 기존 메일의 답장이 있으면 지울 수 없다."""
    clause = " FOR UPDATE" if lock else ""
    with db.cursor(row_factory=tuple_row) as cursor:
        if not cursor.execute(f"SELECT 1 FROM mail WHERE id=%s{clause}", (mid,)).fetchone():
            return None
        if not cursor.execute(
            "SELECT 1 FROM mailbox_entry WHERE mailbox='staff' AND NOT sent AND mid=%s", (mid,)
        ).fetchone():
            return None
        links = [{"kind": target, "id": row[0]} for target, sql in _USED_BY for row in cursor.execute(sql, (mid,))]
    return {"links": links, "count": 0}


def _remove(db, mid):
    # 외부·가상 메일과 발송 요청이 답장하는 메일은 원문을 두고 직원 메일함에서만 뺀다.
    if db.execute("""SELECT 1 FROM mail WHERE id=%s AND
                     (source!='legacy' OR EXISTS(SELECT 1 FROM mail_dispatch WHERE parent=mail.id))""", (mid,)).fetchone():
        db.execute("DELETE FROM mailbox_entry WHERE mailbox='staff' AND mid=%s", (mid,))
    else:
        db.execute("DELETE FROM mail WHERE id=%s", (mid,))


def delete_mail(db, mid, count, *, record=None):
    return documents.delete_document(db, "mail", mid, count, inspect=deletion_info, remove=_remove, record=record)
