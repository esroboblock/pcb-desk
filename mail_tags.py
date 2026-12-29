"""메일 분류기 같은 외부 프로그램이 태그를 읽고 붙이고 떼는 함수. 규칙은 직원 화면과 같은 backend/mail/tags.py에 있다.

연결과 커밋은 호출자가 맡는다. 태그와 메일은 이름이 아니라 정수 ID로 받는다.
"""
from functools import partial

from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row, tuple_row

from backend.mail.tags import Refused, change_mail_tag, lock_tags, why_missing
from history import record
from identity import MAIL_CLASSIFIER

__all__ = ["Refused", "active_tags", "mail_tags", "change_tags"]


def active_tags(db):
    """새로 붙일 수 있는 태그의 ID, 이름, 적용 기준을 이름순으로 돌려준다."""
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("SELECT id,name,description FROM tag WHERE active ORDER BY name,id").fetchall()


def mail_tags(db, mid, *, lock=False):
    """메일에 지금 붙은 태그(attached)와, 마지막 실제 변경이 떼기인 태그(removed)의 ID. 둘 다 사용하지 않는 태그도 담는다.

    누가 뗐는지는 가리지 않는다. 한 번도 붙지 않은 태그는 어느 쪽에도 없다.
    lock이면 이 메일의 태그를 바꾸는 다른 요청이 끝나기를 기다렸다 읽고, 그 뒤의 요청은 호출자가 커밋하거나 되돌릴 때까지 기다리게 한다."""
    _check_id("메일", mid)
    if lock:
        _lock(db, mid)
    with db.cursor(row_factory=tuple_row) as cursor:
        # 읽는 사이에 태그가 바뀌어도 둘이 어긋나지 않게 한 문장으로 읽는다. 잠갔으면 그다음 문장이므로 기다린 뒤의 상태가 보인다.
        found = cursor.execute("""
            SELECT ARRAY(SELECT tag_id FROM mail_tag WHERE mail_id=mail.id ORDER BY tag_id),
                   ARRAY(SELECT related_id FROM (
                             SELECT DISTINCT ON (related_id) related_id,action FROM business_history
                             WHERE target_kind='mail' AND target_id=mail.id::text AND action IN ('tag_add','tag_remove')
                             ORDER BY related_id,id DESC) last
                         WHERE action='tag_remove' AND NOT EXISTS (SELECT 1 FROM mail_tag WHERE mail_id=mail.id AND tag_id=related_id)
                         ORDER BY related_id)
            FROM mail JOIN mailbox_entry ON mid=mail.id AND mailbox='staff' WHERE mail.id=%s
        """, (mid,)).fetchone()
    if not found:
        raise Refused(f"직원 메일함에 없는 메일입니다: {mid}", why_missing(db, mid), mid)
    return {"attached": found[0], "removed": found[1]}


def change_tags(db, mid, *, add=(), remove=()):
    """메일에 태그를 붙이고(add) 뗀다(remove). 실제로 붙인 것(added)과 뗀 것(removed)의 ID를 돌려준다.

    호출자가 커밋할 때 저장되고 되돌리면 이력과 함께 취소된다. 하나라도 거절되거나 이력을 저장하지 못하면 이 호출에서 바꾼 것을 모두 취소한다.
    이미 붙은 태그를 붙이거나 붙어 있지 않은 태그를 떼면 아무 일도 하지 않고 이력도 남기지 않는다."""
    _check_id("메일", mid)
    add, remove = _tag_ids("add", add), _tag_ids("remove", remove)
    if add & remove:
        raise ValueError("같은 태그를 붙이면서 뗄 수 없습니다.")
    # 먼저 잠가 호출자의 트랜잭션을 연다. 열지 않고 아래로 가면 db.transaction()이 끝날 때 호출자보다 먼저 저장된다.
    _lock(db, mid)
    changed = {"added": [], "removed": []}
    with db.transaction():
        for tag in sorted(add | remove):
            action, done = ("add", "added") if tag in add else ("remove", "removed")
            if change_mail_tag(db, {"action": action, "mail": mid, "tag": tag}, record=partial(record, actor=MAIL_CLASSIFIER)):
                changed[done].append(tag)
    return changed


def _lock(db, mid):
    """호출자의 트랜잭션이 끝날 때까지 메일의 태그를 잠근다. 잠가도 소용없는 연결은 조용히 넘어가지 않고 거절한다."""
    if db.autocommit and db.info.transaction_status == TransactionStatus.IDLE:
        raise ValueError("트랜잭션 안에서 불러야 합니다. 자동 커밋 연결이면 db.transaction()을 먼저 여세요.")
    with db.cursor(row_factory=tuple_row) as cursor:
        # 격리 수준이 더 높으면 기다린 뒤에도 트랜잭션을 시작한 때의 상태가 보인다.
        if cursor.execute("SELECT current_setting('transaction_isolation')").fetchone() != ("read committed",):
            raise ValueError("READ COMMITTED 트랜잭션에서 불러야 합니다.")
    lock_tags(db, mid)


def _check_id(what, value):
    if type(value) is not int:
        raise ValueError(f"{what} ID에는 정수가 필요합니다.")


def _tag_ids(field, values):
    if not isinstance(values, (list, tuple, set, frozenset)):
        raise ValueError(f"{field}에는 태그 ID의 목록(list, tuple 또는 set)이 필요합니다.")
    for value in values:
        _check_id(f"{field}의 태그", value)
    return set(values)
