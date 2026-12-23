"""외부 프로그램이 호출하는 등록·발송 인터페이스. 네트워크 I/O는 호출자가 맡는다."""
import json
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from database import connect
from mail_store import RetryConflict, add_entry, check_reply, decode_files, save_files, stored_files, validate_files


def external_address(value):
    """표시 이름을 뺀 일반 ASCII 주소. 가상 메일함 키와 달리 대소문자를 보존한다."""
    value = value.strip()
    local, _, domain = value.partition("@")
    if (len(value) > 254 or len(local) > 64 or
            not all(re.fullmatch(r"[a-zA-Z0-9!#$%&'*+/=?^_`{|}~-]+", part) for part in local.split(".")) or
            not all(re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
                    for label in domain.split("."))):
        raise ValueError("이메일 주소를 확인하세요.")
    return value


def _strings(field, values):
    if not isinstance(values, (list, tuple)):
        raise ValueError(f"{field}에는 문자열 목록(list 또는 tuple)이 필요합니다.")
    for i, value in enumerate(values):
        if not isinstance(value, str) or not value or any(c.isspace() or not c.isprintable() for c in value):
            raise ValueError(f"{field}[{i}]에는 공백과 제어 문자가 없는 문자열이 필요합니다.")
        if field != "refs":
            try:
                external_address(value)
            except ValueError:
                raise ValueError(f"{field}[{i}]의 이메일 주소를 확인하세요.") from None
    return list(values)


def register(db, *, source, account, folder, uid, sender, sender_address, recipients,
             title, body, sent, sent_at=None, received_at=None, cc=(), original_id=None,
             in_reply_to=None, refs=(), files=()):
    """정규화한 외부 원문과 (파일명, bytes) 목록을 저장하고 내부 ID를 반환한다."""
    recipients = _strings("recipients", recipients)
    cc = _strings("cc", cc)
    refs = _strings("refs", refs)
    with db.transaction():
        return _store(db, (source, account, folder, uid), sent,
                      (sender, sender_address, recipients, cc, title, body),
                      [(name, content) for name, content in files], sent_at, received_at, original_id, in_reply_to, refs)


def _store(db, identity, sent, envelope, files, sent_at, received_at, original_id,
           in_reply_to, refs, *, collected=True, parent=None):
    if not all(isinstance(v, str) and v.strip() for v in identity) or type(sent) is not bool:
        raise ValueError("메일 식별자와 방향을 확인하세요.")
    validate_files(files)
    for value in (sent_at, received_at):
        if value is not None and value.utcoffset() is None:
            raise ValueError("시각에는 시간대가 필요합니다.")
    # 구분자를 포함한 키도 구별한다. 기존 (source,message_id) 제약으로 동시 삽입을 직렬화한다.
    key = json.dumps(identity, ensure_ascii=False, separators=(",", ":"))
    row = db.execute("""
        INSERT INTO mail(source,message_id,sender,sender_address,recipients,cc,title,body,
                         sent_at,received_at,reply_to)
        VALUES ('external',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT(source,message_id) DO NOTHING RETURNING id
    """, (key, *envelope, sent_at, received_at, parent)).fetchone()
    if row:
        mid = row[0]
        db.execute("""
            INSERT INTO external_mail(source,account,folder,uid,mid,original_id,in_reply_to,refs,collected,sent)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (*identity, mid, original_id, in_reply_to, refs, collected, sent))
        save_files(db, mid, files)
        add_entry(db, "staff", mid, sent)
        return mid

    record = db.execute("""
        SELECT m.id,x.collected,m.sent_at,m.received_at,x.original_id,x.in_reply_to,x.refs,
               m.sender,m.sender_address,m.recipients,m.cc,m.title,m.body,x.sent
        FROM mail m JOIN external_mail x ON x.mid=m.id
        WHERE m.source='external' AND m.message_id=%s FOR UPDATE OF m,x
    """, (key,)).fetchone()
    if not record:
        raise RetryConflict
    mid, synced, *saved = record
    # 삭제된 직원 수신함 항목은 다시 만들지 않는다. 방향은 원문에 별도로 보존한다.
    if saved[5:] != [*envelope, sent] or stored_files(db, mid) != files:
        raise RetryConflict
    if collected and synced and saved[:5] != [sent_at, received_at, original_id, in_reply_to, refs]:
        raise RetryConflict
    if collected and not synced:
        # 접수 시점에는 서비스가 부여할 헤더와 실제 송수신 시각을 모른다.
        db.execute("UPDATE mail SET sent_at=%s,received_at=%s WHERE id=%s", (sent_at, received_at, mid))
        db.execute("""UPDATE external_mail SET original_id=%s,in_reply_to=%s,refs=%s,collected=true
                      WHERE mid=%s""", (original_id, in_reply_to, refs, mid))
    if parent is not None:
        db.execute("UPDATE mail SET reply_to=%s WHERE id=%s AND reply_to IS NULL", (parent, mid))
    return mid


def enqueue(db, box, draft, parent, *, source, account, sender_address):
    if box != "staff" or not draft["title"].strip() or not isinstance(draft["body"], str):
        raise ValueError
    key = str(UUID(draft["key"]))
    decode_files(draft)
    payload = dict(sender="PCB Desk", sender_address=sender_address, recipients=[external_address(draft["to"])],
                   cc=[external_address(v) for v in draft.get("cc", "").split(",") if v.strip()],
                   title=draft["title"], body=draft["body"], files=draft.get("files", []))
    with db.transaction():
        check_reply(db, box, parent, (source, account))
        inserted = db.execute("""
            INSERT INTO mail_dispatch(request_id,source,account,payload,parent) VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT DO NOTHING RETURNING request_id
        """, (key, source, account, Jsonb(payload), parent)).fetchone()
        if not inserted and db.execute("""
            SELECT source,account,payload,parent FROM mail_dispatch WHERE request_id=%s
        """, (key,)).fetchone() != (source, account, payload, parent):
            raise RetryConflict
    return {"request_id": key}


# 이전 버전에서 이미 저장된 답장에도 동일한 외부 계정 규칙을 적용한다.
_MATCHING_PARENT = """(parent IS NULL OR EXISTS (
    SELECT 1 FROM external_mail x WHERE x.mid=mail_dispatch.parent
    AND x.source=mail_dispatch.source AND x.account=mail_dispatch.account
))"""


def recover(db):
    """작업자 세션이 사라진 처리 건만 미확인으로 돌린다."""
    db.execute("""
        UPDATE mail_dispatch SET state='unknown',updated=now()
        WHERE state='processing' AND pg_try_advisory_xact_lock(hashtextextended(request_id::text,37))
    """)


@contextmanager
def claim(source, account):
    """대기 요청 하나를 선점하고 커밋한 뒤 반환한다. 세션 잠금만 유지한다."""
    with connect() as db, db.cursor(row_factory=dict_row) as cur:
        recover(db)
        db.execute(f"""
            UPDATE mail_dispatch SET state='failed',updated=now(),result='원문과 발송 계정이 달라 차단했습니다.'
            WHERE source=%s AND account=%s AND state='pending' AND NOT {_MATCHING_PARENT}
        """, (source, account))
        job = cur.execute(f"""
            UPDATE mail_dispatch SET state='processing',attempt=attempt+1,updated=now()
            WHERE request_id=(
                SELECT request_id FROM mail_dispatch
                WHERE source=%s AND account=%s AND state='pending' AND {_MATCHING_PARENT}
                ORDER BY updated FOR UPDATE SKIP LOCKED LIMIT 1
            ) RETURNING request_id::text,source,account,attempt,payload,parent
        """, (source, account)).fetchone()
        if job:
            payload = job.pop("payload")
            job.update(payload, files=decode_files(payload))
            if job["parent"]:
                job["reply"] = cur.execute("""
                    SELECT source,account,folder,uid,original_id,in_reply_to,refs
                    FROM external_mail WHERE mid=%s
                """, (job["parent"],)).fetchone()
            db.execute("SELECT pg_advisory_lock(hashtextextended(%s,37))", (job["request_id"],))
        db.commit()
        try:
            yield job
        finally:
            if job:
                with db.transaction():
                    db.execute("""
                        UPDATE mail_dispatch SET state='unknown',updated=now()
                        WHERE request_id=%s AND attempt=%s AND state='processing'
                    """, (job["request_id"], job["attempt"]))


def finish(request_id, attempt, state, *, result="", folder=None, uid=None):
    """이번 시도의 결과만 반영한다. 미확인 건은 확인 후 같은 시도 번호로 확정한다."""
    if state not in ("success", "failed", "unknown"):
        raise ValueError
    with connect() as db:
        row = db.execute("""
            SELECT source,account,payload,parent FROM mail_dispatch
            WHERE request_id=%s AND attempt=%s AND state IN ('processing','unknown') FOR UPDATE
        """, (request_id, attempt)).fetchone()
        if not row:
            raise RetryConflict
        source, account, payload, parent = row
        mid = None
        if state == "success":
            envelope = tuple(payload[k] for k in ("sender", "sender_address", "recipients", "cc", "title", "body"))
            mid = _store(db, (source, account, folder, uid), True, envelope, decode_files(payload),
                         datetime.now(timezone.utc), None, None, None, [], collected=False, parent=parent)
        db.execute("""
            UPDATE mail_dispatch SET state=%s,result=%s,mid=%s,updated=now() WHERE request_id=%s
        """, (state, result, mid, request_id))
        return mid


def retry(db, source, account, sender, key, attempt):
    # 이전 시도의 재시도 버튼을 늦게 다시 눌러도 새 시도를 시작하지 않는다.
    if not db.execute(f"""
        UPDATE mail_dispatch SET state='pending',updated=now(),result=''
        WHERE source=%s AND account=%s AND payload->>'sender_address'=%s
          AND request_id=%s AND attempt=%s AND state='failed' AND {_MATCHING_PARENT}
        RETURNING request_id
    """, (source, account, sender, UUID(key), attempt)).fetchone():
        raise RetryConflict
    return {"request_id": key}


def requests(db):
    with db.cursor(row_factory=dict_row) as cur:
        return cur.execute(f"""
            SELECT request_id::text,source,account,state,attempt,updated,result,
                   {_MATCHING_PARENT} AS matching_parent,
                   payload->>'sender_address' AS sender_address,payload->>'title' AS title,payload->'recipients' AS recipients
            FROM mail_dispatch WHERE state!='success' ORDER BY updated DESC
        """).fetchall()
