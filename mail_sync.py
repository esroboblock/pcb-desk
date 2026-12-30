"""외부 프로그램이 호출하는 등록·발송 인터페이스. 네트워크 I/O는 호출자가 맡는다."""
import json
import logging
import re
import unicodedata
from contextlib import contextmanager, nullcontext
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from database import connect
from history import WriteError, record
from identity import MAIL_COLLECTOR, MAIL_SENDER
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


def _names(field, names, addresses):
    """주소와 짝이 맞는 표시 이름. 넘기지 않았거나 모두 비었으면 None이다."""
    if not isinstance(names, (list, tuple)) or not all(isinstance(name, str) for name in names):
        raise ValueError(f"{field}에는 문자열 목록(list 또는 tuple)이 필요합니다.")
    if names and len(names) != len(addresses):
        raise ValueError(f"{field}의 수가 주소의 수와 다릅니다. 이름이 없는 자리에는 빈 글자를 넣으세요.")
    # 제어 문자와 줄바꿈, 머리글을 못 읽어 생긴 글자(Cs)는 빈칸으로 바꾼다. 너무 긴 이름 때문에 메일을 잃지 않도록 잘라 저장한다.
    clean = ["".join(" " if unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") else c for c in name).strip()[:200].rstrip() for name in names]
    return clean if any(clean) else None


def register(db, *, source, account, folder, uid, sender, sender_address, recipients,
             title, body, sent, sent_at=None, received_at=None, cc=(), original_id=None,
             in_reply_to=None, refs=(), files=(), uidvalidity="", recipient_names=(), cc_names=()):
    """정규화한 외부 원문과 (파일명, bytes) 목록을 저장하고 내부 ID를 반환한다."""
    recipients = _strings("recipients", recipients)
    cc = _strings("cc", cc)
    refs = _strings("refs", refs)
    names = [_names("recipient_names", recipient_names, recipients), _names("cc_names", cc_names, cc)]
    identity = (source, account, folder, uid)
    if not all(isinstance(v, str) and v.strip() for v in identity) or type(sent) is not bool:
        raise ValueError("메일 식별자와 방향을 확인하세요.")
    if not isinstance(uidvalidity, str) or (uidvalidity and not uidvalidity.strip()):
        raise ValueError("UIDVALIDITY를 확인하세요.")
    files = [(name, content) for name, content in files]
    validate_files(files)
    for value in (sent_at, received_at):
        if value is not None and value.utcoffset() is None:
            raise ValueError("시각에는 시간대가 필요합니다.")
    with db.transaction():
        mid = _store(db, identity, uidvalidity, sent, (sender, sender_address, recipients, cc, title, body),
                     files, sent_at, received_at, original_id, in_reply_to, refs)
        # 이름은 나중에 더해진 값이라 같은 메일인지 견줄 때 보지 않는다. 비어 있는 것만 채우고 있는 것은 바꾸지 않는다.
        for column, value in zip(("recipient_names", "cc_names"), names):
            if value:
                db.execute(f"UPDATE mail SET {column}=%s WHERE id=%s AND {column} IS NULL", (value, mid))
        if sent and original_id:
            _reconcile(db, source, account, original_id, MAIL_COLLECTOR)
        return mid


def _store(db, identity, uidvalidity, sent, envelope, files, sent_at, received_at,
           original_id, in_reply_to, refs):
    # 세대가 없는 기존 외부 키는 네 문자열 그대로 사용한다.
    parts = (*identity, uidvalidity) if uidvalidity else identity
    key = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    row = db.execute("""
        INSERT INTO mail(source,message_id,sender,sender_address,recipients,cc,title,body,sent_at,received_at)
        VALUES ('external',%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT(source,message_id) DO NOTHING RETURNING id
    """, (key, *envelope, sent_at, received_at)).fetchone()
    if row:
        mid = row[0]
        db.execute("""
            INSERT INTO external_mail(source,account,folder,uid,uidvalidity,mid,original_id,in_reply_to,refs,collected,sent)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,true,%s)
        """, (*identity, uidvalidity, mid, original_id, in_reply_to, refs, sent))
        save_files(db, mid, files)
        add_entry(db, "staff", mid, sent)
        record(db, "mail", mid, "collect", actor=MAIL_COLLECTOR)
        return mid

    existing = db.execute("""
        SELECT m.id,x.collected,m.sent_at,m.received_at,x.original_id,x.in_reply_to,x.refs,
               m.sender,m.sender_address,m.recipients,m.cc,m.title,m.body,x.sent
        FROM mail m JOIN external_mail x ON x.mid=m.id
        WHERE m.source='external' AND m.message_id=%s
    """, (key,)).fetchone()
    if not existing:
        raise RetryConflict
    mid, synced, *saved = existing
    if saved[5:] != [*envelope, sent] or stored_files(db, mid) != files:
        raise RetryConflict
    if synced:
        if saved[:5] != [sent_at, received_at, original_id, in_reply_to, refs]:
            raise RetryConflict
    else:
        # 0014에서 접수만 한 원본에 한해 최초 수집 시각과 헤더를 채운다.
        if not db.execute("""UPDATE external_mail SET original_id=%s,in_reply_to=%s,refs=%s,collected=true
                             WHERE mid=%s AND NOT collected""", (original_id, in_reply_to, refs, mid)).rowcount:
            return _store(db, identity, uidvalidity, sent, envelope, files, sent_at, received_at,
                          original_id, in_reply_to, refs)
        db.execute("UPDATE mail SET sent_at=%s,received_at=%s WHERE id=%s", (sent_at, received_at, mid))
        record(db, "mail", mid, "collect", actor=MAIL_COLLECTOR)
    return mid


def enqueue(db, box, draft, parent, *, source, account, sender_address):
    if box != "staff" or not draft["title"].strip() or not isinstance(draft["body"], str):
        raise ValueError
    key = str(UUID(draft["key"]))
    decode_files(draft)
    payload = dict(sender="PCB Desk", sender_address=sender_address, recipients=[external_address(draft["to"])],
                   cc=[external_address(v) for v in draft.get("cc", "").split(",") if v.strip()],
                   title=draft["title"], body=draft["body"], files=draft.get("files", []))
    quote, estimate = draft.get("quote_id"), draft.get("estimate_id")
    order = draft.get("order_id")
    if sum(v is not None for v in (quote, estimate, order)) > 1:
        raise ValueError
    with db.transaction():
        check_reply(db, box, parent, (source, account))
        if parent and "quote_id" not in draft and estimate is None and order is None:
            match = db.execute("SELECT id FROM quote WHERE mid=%s FOR KEY SHARE", (parent,)).fetchone()
            quote = match[0] if match else None
        for table, value in (("quote", quote), ("estimate", estimate), ("sales_order", order)):
            if value is not None and (type(value) is not int or not db.execute(
                    f"SELECT 1 FROM {table} WHERE id=%s FOR KEY SHARE", (value,)).fetchone()):
                raise LookupError
        inserted = db.execute("""
            INSERT INTO mail_dispatch(request_id,requester,source,account,payload,parent,quote_id,estimate_id,order_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT DO NOTHING RETURNING request_id
        """, (key, box, source, account, Jsonb(payload), parent, quote, estimate, order)).fetchone()
        if not inserted and db.execute("""
            SELECT requester,source,account,payload,parent,quote_id,estimate_id,order_id
            FROM mail_dispatch WHERE request_id=%s
        """, (key,)).fetchone() != (box, source, account, payload, parent, quote, estimate, order):
            raise RetryConflict
        if inserted:
            record(db, "mail_dispatch", key, "reply" if parent else "send", related=parent, attempt=0)
    return {"request_id": key}


# 이전 버전에서 이미 저장된 답장에도 동일한 외부 계정 규칙을 적용한다.
_MATCHING_PARENT = """(parent IS NULL OR EXISTS (
    SELECT 1 FROM external_mail x WHERE x.mid=mail_dispatch.parent
    AND x.source=mail_dispatch.source AND x.account=mail_dispatch.account
))"""


# 내용이 달라지거나 UID가 여러 개여도 현재 시도의 발신 후보는 재발송을 막는다.
_SENT_CANDIDATE = """EXISTS (
    SELECT 1 FROM dispatch_key k JOIN external_mail x ON x.original_id=k.message_id
    WHERE k.request_id=mail_dispatch.request_id AND k.attempt=mail_dispatch.attempt
      AND x.sent AND x.source=mail_dispatch.source AND x.account=mail_dispatch.account
)"""


def _sender_updates(db, action, sql, params=()):
    for key, attempt in db.execute(sql + " RETURNING request_id,attempt", params):
        record(db, "mail_dispatch", key, action, attempt=attempt, actor=MAIL_SENDER)


def recover(db):
    """작업자 세션이 사라진 처리 건만 미확인으로 돌린다."""
    # claim과 조회의 기존 커밋 경계를 유지하고 자동 커밋 연결도 한 단위로 처리한다.
    with db.transaction() if db.autocommit else nullcontext():
        _sender_updates(db, "recover", """
            UPDATE mail_dispatch SET state='unknown',updated=now()
            WHERE state='processing' AND pg_try_advisory_xact_lock(hashtextextended(request_id::text,37))
        """)


@contextmanager
def claim(source, account):
    """대기 요청 하나를 선점하고 커밋한 뒤 반환한다. 세션 잠금만 유지한다."""
    with connect() as db, db.cursor(row_factory=dict_row) as cur:
        recover(db)
        _sender_updates(db, "blocked", f"""
            UPDATE mail_dispatch SET state='failed',updated=now(),result='원문과 발송 계정이 달라 차단했습니다.'
            WHERE source=%s AND account=%s AND state='pending' AND NOT {_MATCHING_PARENT}
        """, (source, account))
        # 재시도 신청 후 수집된 원본도 확인한다. 대조 실패로 연결이 없어도 보호한다.
        _sender_updates(db, "blocked", f"""
            UPDATE mail_dispatch SET state='failed',updated=now()
            WHERE source=%s AND account=%s AND state='pending' AND attempt>0 AND {_SENT_CANDIDATE}
        """, (source, account))
        job = cur.execute(f"""
            UPDATE mail_dispatch SET state='processing',attempt=attempt+1,result='',updated=now()
            WHERE request_id=(
                SELECT request_id FROM mail_dispatch
                WHERE source=%s AND account=%s AND state='pending' AND {_MATCHING_PARENT}
                AND (attempt=0 OR NOT {_SENT_CANDIDATE})
                ORDER BY updated FOR UPDATE SKIP LOCKED LIMIT 1
            ) RETURNING request_id::text,source,account,attempt,payload,parent
        """, (source, account)).fetchone()
        if job:
            payload = job.pop("payload")
            job.update(payload, files=decode_files(payload))
            job["message_id"] = f"<{uuid4().hex}@{job['sender_address'].split('@')[-1]}>"
            db.execute("INSERT INTO dispatch_key(request_id,attempt,message_id) VALUES (%s,%s,%s)",
                       (job["request_id"], job["attempt"], job["message_id"]))
            record(db, "mail_dispatch", job["request_id"], "claim", attempt=job["attempt"], actor=MAIL_SENDER)
            if job["parent"]:
                job["reply"] = cur.execute("""
                    SELECT source,account,folder,uid,uidvalidity,original_id,in_reply_to,refs
                    FROM external_mail WHERE mid=%s
                """, (job["parent"],)).fetchone()
            db.execute("SELECT pg_advisory_lock(hashtextextended(%s,37))", (job["request_id"],))
        db.commit()
        try:
            yield job
        finally:
            if job:
                with db.transaction():
                    _sender_updates(db, "recover", """
                        UPDATE mail_dispatch SET state='unknown',updated=now()
                        WHERE request_id=%s AND attempt=%s AND state='processing'
                    """, (job["request_id"], job["attempt"]))


def finish(request_id, attempt, state, *, result=""):
    """현재 시도의 SMTP 결과만 확정한다. 원본 ID는 requests에서 조회한다."""
    if state not in ("success", "failed", "unknown") or type(attempt) is not int:
        raise ValueError
    with connect() as db:
        row = db.execute("""
            UPDATE mail_dispatch SET state=%s,result=%s,updated=now()
            WHERE request_id=%s AND attempt=%s AND state IN ('processing','unknown')
            RETURNING source,account,request_id, (old.state,old.result) IS DISTINCT FROM (new.state,new.result)
        """, (state, result, request_id, attempt)).fetchone()
        if not row:
            raise RetryConflict
        source, account, key_id, changed = row
        if changed:
            record(db, "mail_dispatch", key_id, state, attempt=attempt, actor=MAIL_SENDER)
        key = db.execute("SELECT message_id FROM dispatch_key WHERE request_id=%s AND attempt=%s",
                         (request_id, attempt)).fetchone()
        if key:
            _reconcile(db, source, account, key[0], MAIL_SENDER)


def _reconcile(db, source, account, message_id, actor):
    """원본과 결과를 먼저 저장하고 대조만 별도 세이브포인트에서 재시도한다."""
    try:
        with db.transaction():
            # 같은 시도에 대한 수집·결과·수동 연결을 요청 행으로 직렬화한다.
            # READ COMMITTED에서 잠금을 얻은 뒤 별도 문장으로 후보를 다시 읽는다.
            row = db.execute("""
                SELECT d.request_id,d.payload,d.parent,d.mid,d.state,d.attempt FROM mail_dispatch d
                JOIN dispatch_key k USING(request_id,attempt)
                WHERE k.message_id=%s AND d.source=%s AND d.account=%s
                  AND (d.mid IS NULL OR d.link_method='auto')
                FOR UPDATE OF d
            """, (message_id, source, account)).fetchone()
            if not row:
                return
            key, payload, parent, linked, state, attempt = row
            if state == "pending":
                # 시도 키가 있는 대기는 실패 후 재시도를 신청한 이전 시도다.
                db.execute("UPDATE mail_dispatch SET state='failed',updated=now() WHERE request_id=%s", (key,))
                record(db, "mail_dispatch", key, "blocked", attempt=attempt, actor=actor)
            candidates = db.execute("""
                SELECT mid,in_reply_to FROM external_mail
                WHERE source=%s AND account=%s AND sent AND original_id=%s LIMIT 2
            """, (source, account, message_id)).fetchall()
            if len(candidates) > 1 and linked:
                # 뒤늦게 같은 키가 발견되면 자동으로 부여한 관계만 거둔다.
                db.execute("UPDATE mail_dispatch SET mid=NULL,link_method=NULL WHERE request_id=%s", (key,))
                db.execute("UPDATE mail SET reply_to=NULL WHERE id=%s AND reply_to=%s", (linked, parent))
                record(db, "mail_dispatch", key, "auto_unlink", related=linked, attempt=attempt, actor=actor)
            if linked or len(candidates) != 1:
                return
            mid, reply_header = candidates[0]
            if reply_header and not db.execute("""
                SELECT 1 FROM external_mail WHERE mid=%s AND original_id=%s
            """, (parent, reply_header)).fetchone():
                return
            if parent:
                _check_chain(db, source, account, parent, mid)
            evidence = _lock_original(db, source, account, mid)
            if not _differences(db, mid, payload, evidence):
                _link(db, key, parent, mid, "auto")
                record(db, "mail_dispatch", key, "auto_link", related=mid, attempt=attempt, actor=actor)
    except (psycopg.Error, WriteError, RetryConflict, PermissionError, KeyError, TypeError, ValueError, OverflowError):
        logging.getLogger(__name__).warning("발신 원본 대조를 완료하지 못했습니다. 재수집해 확인하세요.")


def _differences(db, mid, payload, evidence):
    fields = [("sender_address", "발신 주소"), ("recipients", "수신 주소"), ("cc", "참조"),
              ("title", "제목"), ("body", "본문")]
    different = [label for (key, label), value in zip(fields, evidence, strict=True) if payload[key] != value]
    if stored_files(db, mid) != decode_files(payload):
        different.append("첨부")
    return different


class LinkConflict(RetryConflict):
    """직원에게 표시할 원본 연결 거부 사유."""


def _check_chain(db, source, account, parent, mid):
    # 같은 계정에서 두 답장 관계를 동시에 추가해도 순환하지 않도록
    # 메일 행을 잠그기 전에 직렬화한 뒤 최신 조상을 읽는다.
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,45))", (json.dumps([source, account]),))
    if db.execute("""
        WITH RECURSIVE ancestors(id) AS (
            SELECT %s::bigint
            UNION
            SELECT m.reply_to FROM mail m JOIN ancestors a ON a.id=m.id WHERE m.reply_to IS NOT NULL
        )
        SELECT 1 FROM ancestors WHERE id=%s
    """, (parent, mid)).fetchone():
        raise LinkConflict("답장 관계가 순환합니다. 다른 발신 원본을 선택하세요.")


def _lock_original(db, source, account, mid):
    # 요청을 잠근 상태에서 실제 직원 메일함과 방향을 확인하고 다른 요청과의 경쟁을 막는다.
    evidence = db.execute("""
        SELECT m.sender_address,m.recipients,m.cc,m.title,m.body
        FROM external_mail x JOIN mailbox_entry b USING(mid) JOIN mail m ON m.id=x.mid
        WHERE x.mid=%s AND b.mailbox='staff' AND b.sent AND x.sent AND x.collected
          AND x.source=%s AND x.account=%s AND m.source='external'
        FOR UPDATE OF m,x,b
    """, (mid, source, account)).fetchone()
    if not evidence:
        raise PermissionError
    if db.execute("SELECT 1 FROM mail_dispatch WHERE mid=%s", (mid,)).fetchone():
        raise LinkConflict("이미 연결된 원본입니다. 다른 원본을 선택하세요.")
    return evidence


def _link(db, key, parent, mid, method):
    if not db.execute("UPDATE mail SET reply_to=%s WHERE id=%s AND reply_to IS NULL", (parent, mid)).rowcount:
        raise LinkConflict("답장 관계가 이미 있는 원본입니다. 다른 원본을 선택하세요.")
    db.execute("UPDATE mail_dispatch SET mid=%s,link_method=%s WHERE request_id=%s", (mid, method, key))


def link_original(db, box, source, account, sender, key, attempt, mid, *, compare=False):
    if box != "staff":
        raise PermissionError
    if type(attempt) is not int or type(mid) is not int:
        raise ValueError
    with db.transaction():
        row = db.execute(f"""
            SELECT parent,attempt,state,mid,payload FROM mail_dispatch
            WHERE request_id=%s AND requester=%s AND source=%s AND account=%s
              AND payload->>'sender_address'=%s AND {_MATCHING_PARENT}
            FOR UPDATE
        """, (UUID(key), box, source, account, sender)).fetchone()
        if not row:
            raise PermissionError
        parent, current, state, linked, payload = row
        if attempt != current or state not in ("success", "unknown") or linked:
            raise LinkConflict("요청 상태 또는 연결이 변경됐습니다. 결과를 새로고침하세요.")
        if parent:
            _check_chain(db, source, account, parent, mid)
            check_reply(db, box, parent, (source, account))
        evidence = _lock_original(db, source, account, mid)
        if db.execute("""
            SELECT 1 FROM external_mail x JOIN dispatch_key k ON k.message_id=x.original_id
            WHERE x.mid=%s AND (k.request_id,k.attempt)<>(%s,%s)
        """, (mid, UUID(key), attempt)).fetchone():
            raise LinkConflict("다른 발송 시도의 Message-ID가 있는 원본입니다. 해당 시도를 확인하세요.")
        if compare:
            return {"different": _differences(db, mid, payload, evidence)}
        _link(db, key, parent, mid, "manual")
        record(db, "mail_dispatch", UUID(key), "manual_link", related=mid, attempt=attempt)
    return {"mid": mid}


def retry(db, source, account, sender, key, attempt):
    # 이전 시도의 재시도 버튼을 늦게 다시 눌러도 새 시도를 시작하지 않는다.
    with db.transaction():
        # 수집 쪽의 잠금을 기다렸다면 다음 SQL에서 새로 커밋된 후보까지 읽는다.
        if not db.execute(f"""
            SELECT 1 FROM mail_dispatch
            WHERE requester='staff' AND source=%s AND account=%s AND payload->>'sender_address'=%s
              AND request_id=%s AND attempt=%s AND state='failed' AND mid IS NULL AND {_MATCHING_PARENT}
            FOR UPDATE
        """, (source, account, sender, UUID(key), attempt)).fetchone():
            raise RetryConflict
        if not db.execute(f"""
            UPDATE mail_dispatch SET state='pending',updated=now()
            WHERE request_id=%s AND NOT {_SENT_CANDIDATE}
        """, (UUID(key),)).rowcount:
            raise RetryConflict
        record(db, "mail_dispatch", UUID(key), "retry", attempt=attempt)
    return {"request_id": key}


_RETRY_BLOCKED = f"(state='failed' AND (mid IS NOT NULL OR {_SENT_CANDIDATE}))"


# 발신 후보와 답장 원문을 대조하기 전에 최근 요청으로 범위를 제한한다.
_REQUEST_WINDOW = """
    FROM (
        SELECT *,xmin FROM mail_dispatch ORDER BY updated DESC,request_id LIMIT %s
    ) AS mail_dispatch
    ORDER BY updated DESC,mail_dispatch.request_id
"""


def progress(db, limit):
    """첨부가 큰 요청도 폴링할 때는 payload를 읽지 않는다."""
    return db.execute(f"""
        SELECT request_id::text,xmin::text,{_RETRY_BLOCKED}
        {_REQUEST_WINDOW}
    """, (limit,)).fetchall()


def requests(db, *, limit=None):
    with db.cursor(row_factory=dict_row) as cur:
        return cur.execute(f"""
            SELECT request_id::text,xmin::text AS version,requester,source,account,state,attempt,updated,result,
                   parent,mid,link_method,quote_id,estimate_id,order_id,
                   {_MATCHING_PARENT} AS matching_parent,
                   {_RETRY_BLOCKED} AS retry_blocked,
                   (parent IS NULL OR EXISTS (
                       SELECT 1 FROM mailbox_entry b WHERE b.mailbox='staff' AND b.mid=parent
                   )) AS visible_parent,
                   payload->>'sender_address' AS sender_address,payload->>'title' AS title,payload->'recipients' AS recipients
            {_REQUEST_WINDOW}
        """, (limit,)).fetchall()
