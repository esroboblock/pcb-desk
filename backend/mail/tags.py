"""메일 태그의 추가·고치기·사용 여부와 메일에 붙이고 떼기. Flask를 쓰지 않고, 연결과 트랜잭션, 이력의 주체는 호출자가 정한다."""
import re

from psycopg.rows import dict_row, tuple_row

from backend.common.documents import MAX_TEXT, Conflict, read_text
from backend.common.names import SAME_NAME, read_name

from .service import lock_mail

MAX_NAME = 30


class Refused(Conflict):
    """메일이나 태그의 상태 때문에 붙이거나 떼지 못했다는 알림. 메시지는 화면에 보여 준다.

    외부 프로그램은 reason(no_mail, deleted_mail, no_tag, inactive_tag)과 그 메일이나 태그의 id로 구분한다."""

    def __init__(self, message, reason, id):
        super().__init__(message)
        self.reason, self.id = reason, id


def why_missing(db, mid):
    """직원 메일함에 없는 메일의 까닭. 원문이 남아 있으면 메일함에서만 뺀 것이다."""
    return "deleted_mail" if db.execute("SELECT 1 FROM mail WHERE id=%s", (mid,)).fetchone() else "no_mail"


def lock_tags(db, mid):
    """같은 메일의 태그를 바꾸는 직원과 외부 프로그램을 트랜잭션이 끝날 때까지 차례로 기다리게 한다.

    메일 삭제와 문서에 메일 잇기도 기다린다. 메일을 열어 읽음으로 바꾸는 것은 기다리지 않는다."""
    try:
        lock_mail(db, mid, "FOR NO KEY UPDATE OF mail FOR KEY SHARE OF mailbox_entry")
    except Conflict as error:
        raise Refused(str(error), why_missing(db, mid), mid) from None


def read_tag(data):
    """저장할 이름과 설명. '#'은 화면에서 붙이므로 이름 앞에 적은 것은 뗀다."""
    name = data["name"]
    if type(name) is not str:
        raise ValueError
    return read_name(re.sub(r"^[\s#＃]+", "", name), MAX_NAME, "태그"), read_text(data["description"], MAX_TEXT, "태그 설명은")


def same_tag(cursor, name, *, other_than=None):
    """이름이 같은 태그가 이미 있다는 알림. 없으면 None이다."""
    found = cursor.execute(f"SELECT id,name,active FROM tag WHERE {SAME_NAME.format('name')}={SAME_NAME.format('%s::text')} AND id IS DISTINCT FROM %s",
                           (name, other_than)).fetchone()
    return found and Conflict(f"이미 있는 태그입니다: {found[1]}" + ("" if found[2] else " ('사용 안 함' 상태)"), tag=found[0])


def add_tag(db, data, *, record=None):
    """태그를 추가하고 번호를 돌려준다. 같은 이름이 있으면 새로 만들지 않고 그 태그를 알린다."""
    name, description = read_tag(data)
    with db.cursor(row_factory=tuple_row) as cursor:
        # 같은 이름을 추가하는 중인 요청이 있으면 끝나기를 기다린다.
        added = cursor.execute("INSERT INTO tag(name,description) VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING id", (name, description)).fetchone()
        if not added:
            raise same_tag(cursor, name) or Conflict("다른 화면에서 같은 이름의 태그를 바꾸고 있습니다. 다시 추가해 주세요.")
    if record is not None:
        record(db, "tag", added[0], "create")
    return added[0]


def change_tag(db, data, *, record=None):
    """태그를 추가하거나(add) 고치거나(edit) 사용하지 않게 하거나(deactivate) 다시 사용한다(activate). 화면이 읽은 버전일 때만 바꾼다."""
    action = data["action"]
    if action == "add":
        return add_tag(db, data, record=record)
    tag, version = data["tag"], data["version"]
    if type(tag) is not int or type(version) is not int or action not in ("edit", "deactivate", "activate"):
        raise ValueError
    values = read_tag(data) if action == "edit" else None
    with db.cursor(row_factory=tuple_row) as cursor:
        current = cursor.execute("SELECT name,description,active FROM tag WHERE id=%s AND version=%s FOR UPDATE", (tag, version)).fetchone()
        if not current:
            raise Conflict("다른 화면에서 먼저 바꾼 태그입니다. 새로고침해 확인해 주세요.")
        changed = (*values, current[2]) if values else (*current[:2], action == "activate")
        if changed == current:
            return
        taken = values and same_tag(cursor, values[0], other_than=tag)
        if taken:
            raise taken
        cursor.execute("UPDATE tag SET name=%s,description=%s,active=%s,version=version+1 WHERE id=%s", (*changed, tag))
    if record is not None:
        record(db, "tag", tag, action)


def change_mail_tag(db, data, *, record=None):
    """직원 메일함의 메일에 태그를 붙이거나(add) 뗀다(remove). 실제로 바뀌었는지 돌려준다."""
    action, mid, tag = data["action"], data["mail"], data["tag"]
    if action not in ("add", "remove") or type(tag) is not int:
        raise ValueError
    lock_tags(db, mid)
    with db.cursor(row_factory=tuple_row) as cursor:
        if action == "add":
            # 사용하지 않게 바꾸는 요청과 서로 기다린다. 외래 키의 잠금은 태그의 다른 열을 고치는 것을 막지 않는다.
            found = cursor.execute("SELECT name,active FROM tag WHERE id=%s FOR SHARE", (tag,)).fetchone()
            if cursor.execute("SELECT 1 FROM mail_tag WHERE mail_id=%s AND tag_id=%s", (mid, tag)).fetchone():
                return False
            if not found:
                raise Refused("없는 태그입니다. 새로고침해 확인해 주세요.", "no_tag", tag)
            if not found[1]:
                raise Refused(f"사용하지 않는 태그라 붙일 수 없습니다: {found[0]}", "inactive_tag", tag)
            query = "INSERT INTO mail_tag(mail_id,tag_id) VALUES (%s,%s) ON CONFLICT DO NOTHING"
        else:
            query = "DELETE FROM mail_tag WHERE mail_id=%s AND tag_id=%s"
        changed = cursor.execute(query, (mid, tag)).rowcount > 0
    if changed and record is not None:
        record(db, "mail", mid, "tag_" + action, related=tag)
    return changed


def overview(db):
    """태그 전부와 메일마다 붙은 태그의 번호. 직원 메일함에 있는 메일만 센다."""
    with db.cursor(row_factory=dict_row) as cursor:
        tags = cursor.execute("""
            SELECT id,name,description,active,version,
                   (SELECT count(*) FROM mail_tag JOIN mailbox_entry ON mid=mail_id AND mailbox='staff' WHERE tag_id=tag.id) AS count
            FROM tag ORDER BY name,id
        """).fetchall()
    with db.cursor(row_factory=tuple_row) as cursor:
        attached = cursor.execute("""
            SELECT mail_id,array_agg(tag_id ORDER BY name,tag_id) FROM mail_tag
            JOIN mailbox_entry ON mid=mail_id AND mailbox='staff' JOIN tag ON tag.id=tag_id GROUP BY mail_id
        """).fetchall()
    return {"tags": tags, "mail_tags": dict(attached)}
