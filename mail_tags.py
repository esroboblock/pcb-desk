"""메일 분류기 같은 외부 프로그램이 태그를 읽고 붙이고 떼는 함수. 규칙은 직원 화면과 같은 backend/mail/tags.py에 있다.

연결은 호출자가 맡는다. 태그와 메일은 이름이 아니라 정수 ID로 받는다.
"""
from functools import partial

from psycopg.rows import dict_row, tuple_row

from backend.mail.tags import Refused, change_mail_tag, why_missing
from history import record
from identity import MAIL_CLASSIFIER

__all__ = ["Refused", "active_tags", "mail_tags", "change_tags"]


def active_tags(db):
    """새로 붙일 수 있는 태그의 ID, 이름, 적용 기준을 이름순으로 돌려준다."""
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("SELECT id,name,description FROM tag WHERE active ORDER BY name,id").fetchall()


def mail_tags(db, mid):
    """메일에 지금 붙은 태그(attached)와, 직원이 마지막으로 뗀 뒤 아무도 다시 붙이지 않은 태그(removed)의 ID.

    둘 다 사용하지 않는 태그도 담는다. 프로그램이 뗀 태그는 removed에 넣지 않는다."""
    _check_id("메일", mid)
    with db.cursor(row_factory=tuple_row) as cursor:
        # 읽는 사이에 태그가 바뀌어도 둘이 어긋나지 않게 한 문장으로 읽는다.
        found = cursor.execute("""
            SELECT ARRAY(SELECT tag_id FROM mail_tag WHERE mail_id=mail.id ORDER BY tag_id),
                   ARRAY(SELECT related_id FROM (
                             SELECT DISTINCT ON (related_id) related_id,action,actor_kind FROM business_history
                             WHERE target_kind='mail' AND target_id=mail.id::text AND action IN ('tag_add','tag_remove')
                             ORDER BY related_id,id DESC) last
                         WHERE action='tag_remove' AND actor_kind='user'
                           AND NOT EXISTS (SELECT 1 FROM mail_tag WHERE mail_id=mail.id AND tag_id=related_id)
                         ORDER BY related_id)
            FROM mail JOIN mailbox_entry ON mid=mail.id AND mailbox='staff' WHERE mail.id=%s
        """, (mid,)).fetchone()
    if not found:
        raise Refused(f"직원 메일함에 없는 메일입니다: {mid}", why_missing(db, mid), mid)
    return {"attached": found[0], "removed": found[1]}


def change_tags(db, mid, *, add=(), remove=()):
    """메일에 태그를 붙이고(add) 뗀다(remove). 하나라도 거절되거나 이력을 저장하지 못하면 모두 취소한다.

    mail_sync.register처럼 열린 트랜잭션이 있으면 그 커밋 때, 없으면 돌아올 때 저장된다.
    이미 붙은 태그를 붙이거나 붙어 있지 않은 태그를 떼면 아무 일도 하지 않고 이력도 남기지 않는다."""
    _check_id("메일", mid)
    add, remove = _tag_ids("add", add), _tag_ids("remove", remove)
    if add & remove:
        raise ValueError("같은 태그를 붙이면서 뗄 수 없습니다.")
    with db.transaction():
        # 함께 부른 프로그램끼리 서로를 기다리다 멈추지 않도록 늘 같은 차례로 바꾼다.
        for tag in sorted(add | remove):
            change_mail_tag(db, {"action": "add" if tag in add else "remove", "mail": mid, "tag": tag},
                            record=partial(record, actor=MAIL_CLASSIFIER))


def _check_id(what, value):
    if type(value) is not int:
        raise ValueError(f"{what} ID에는 정수가 필요합니다.")


def _tag_ids(field, values):
    if not isinstance(values, (list, tuple, set, frozenset)):
        raise ValueError(f"{field}에는 태그 ID의 목록(list, tuple 또는 set)이 필요합니다.")
    for value in values:
        _check_id(f"{field}의 태그", value)
    return set(values)
