"""메일함 공통 저장·조회와 작성 검증."""
import base64
import re
from typing import Protocol

from psycopg.rows import dict_row, tuple_row

import preview


MAX_BYTES = 10 * 1024 * 1024
# 메일(mid)에 이어진 업무. 하나라도 있으면 등록 완료다. 원본으로 접수만 한 견적은 아직 quote_mail에 없고, 그 뒤에는 두 곳에 다 있어 하나로 센다.
# company는 업무에 적힌 고객사명이다.
WORKS = """(SELECT mid,'quote' AS kind,id,number,customer_id,true AS original,party->>'customer' AS company FROM quote WHERE mid IS NOT NULL
    UNION ALL SELECT l.mid,'quote',q.id,q.number,q.customer_id,false,q.party->>'customer' FROM quote_mail l JOIN quote q ON q.id=l.quote_id WHERE q.mid IS DISTINCT FROM l.mid
    UNION ALL SELECT l.mid,'order',o.id,o.number,o.customer_id,false,o.party->>'customer' FROM order_mail l JOIN sales_order o ON o.id=l.order_id)"""


def works_version(db):
    """직원 메일함의 메일에 이어진 업무 전체의 표시값. 연결이나 업무 번호가 바뀌면 달라져, 화면이 가진 목록이 옛것인지 안다."""
    with db.cursor(row_factory=tuple_row) as cur:
        return cur.execute(f"""SELECT coalesce(md5(string_agg(w::text,' ' ORDER BY mid,kind,id)),'') FROM {WORKS} w
                               WHERE mid IN (SELECT mid FROM mailbox_entry WHERE mailbox='staff')""").fetchone()[0]


class RetryConflict(Exception):
    """이미 저장한 발송 키로 다른 원문을 보냈다."""


class ReplyBlocked(Exception):
    """원문과 발송 경로가 달라 답장할 수 없다."""


def reply_allowed(source, provider, account, channel):
    if channel is None:
        return source in ("virtual", "legacy")
    return source == "external" and (provider, account) == channel


def check_reply(db, box, parent, channel):
    if parent is None:
        return
    row = db.execute("""
        SELECT m.source,x.source,x.account
        FROM mailbox_entry b JOIN mail m ON m.id=b.mid
        LEFT JOIN external_mail x ON x.mid=m.id
        WHERE b.mid=%s AND b.mailbox=%s FOR SHARE OF b,m
    """, (parent, box)).fetchone()
    if not row:
        raise LookupError
    if not reply_allowed(*row, channel):
        raise ReplyBlocked


class Mailbox(Protocol):
    def messages(self) -> list[dict]: ...
    def bodies(self) -> dict[int, str]: ...
    def detail(self, mid: int) -> dict: ...
    def send(self, draft: dict) -> int | dict: ...
    def reply(self, mid: int, draft: dict) -> int | dict: ...
    def attachment(self, mid: int, fid: int) -> dict: ...


def address(value):
    value = value.strip()
    if len(value) > 254 or not re.fullmatch(r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+", value):
        raise ValueError
    return value


def lock_incoming(db, mid):
    if type(mid) is not int or not db.execute("""
        SELECT 1 FROM mail JOIN mailbox_entry ON mid=id
        WHERE id=%s AND mailbox='staff' AND NOT sent FOR UPDATE OF mail, mailbox_entry
    """, (mid,)).fetchone():
        raise ValueError


def incoming_sender(db, mid):
    """받은 메일의 보낸 사람과 주소. 모르는 것은 빈 글이고, 보낸 메일이면 둘 다 빈 글이다."""
    return db.execute("""
        SELECT coalesce(sender,''),coalesce(sender_address,'') FROM mail JOIN mailbox_entry ON mid=id
        WHERE id=%s AND mailbox='staff' AND NOT sent
    """, (mid,)).fetchone() or ("", "")


def decode_files(draft):
    files = [(f["filename"], base64.b64decode(f["data"], validate=True)) for f in draft.get("files", [])]
    validate_files(files)
    return files


def validate_files(files):
    total = 0
    for filename, content in files:
        if not isinstance(content, bytes):
            raise ValueError
        total += len(content)
        if total > MAX_BYTES:
            raise OverflowError
        if not filename.strip() or len(filename.encode()) > 255 or re.search(r'[\\/\x00-\x1f]', filename):
            raise ValueError


class PostgresMailbox:
    def __init__(self, db, box, deliver=None):
        self.deliver = deliver
        self.db = db
        self.box = box

    def messages(self, works=True):
        """메일함의 목록. 직원 메일함에는 메일마다 이어진 업무(works)를 견적부터 번호순으로 싣는다."""
        fields = joins = ""
        if self.box == "staff":
            fields = """,m.type,m.sender_company_id,s.name AS company,
                EXISTS(SELECT 1 FROM order_mail o WHERE o.mid=m.id) AS ordered,
                coalesce(l.customers,'[]') AS order_customers,
                q.id AS qid,q.customer_id,q.contact_id,q.party,q.party->>'customer' AS customer,q.version AS quote_version,q.created,q.number,q.memo,q.cancel_reason,
                q.stage,q.legacy_number,CASE WHEN q.canceled THEN '취소' ELSE q.stage END AS status"""
            joins = """LEFT JOIN customer s ON s.id=m.sender_company_id
                LEFT JOIN quote q ON q.mid=m.id
                LEFT JOIN (SELECT mid,jsonb_agg(DISTINCT jsonb_build_object('id',o.customer_id,'name',o.party->>'customer')) AS customers
                           FROM order_mail JOIN sales_order o ON o.id=order_id GROUP BY mid) l ON l.mid=m.id"""
        with self.db.cursor(row_factory=dict_row) as cur:
            rows = cur.execute(f"""
                SELECT m.id,m.sender,m.sender_address,m.title,m.recipients,m.source,b.sent,b.is_read,
                    coalesce(to_char((CASE WHEN b.sent THEN sent_at ELSE received_at END) AT TIME ZONE 'Asia/Seoul',
                                     'YYYY-MM-DD HH24:MI:SS'),m.time) AS time,
                    EXISTS(SELECT 1 FROM mail_file f WHERE f.mid=m.id) AS attached
                    {fields}
                FROM mailbox_entry b JOIN mail m ON m.id=b.mid {joins}
                WHERE b.mailbox=%s ORDER BY m.id DESC
            """, (self.box,)).fetchall()
        if self.box == "staff" and works:
            linked = {row["id"]: row.setdefault("works", []) for row in rows}
            for mid, kind, wid, number, original, customer, name, now in self.db.execute(f"""
                SELECT mid,kind,w.id,number,original,k.id,w.company,k.name FROM {WORKS} w JOIN customer k ON k.id=customer_id
                ORDER BY kind DESC,number COLLATE "C",w.id
            """):
                if mid in linked:  # 목록을 읽은 뒤에 온 메일이면 없다.
                    linked[mid].append({"kind": kind, "id": wid, "number": number, "original": original,
                                        # 그 뒤에 고객사의 이름을 고쳤으면 지금 이름(now)으로도 찾는다.
                                        "customer": {"id": customer, "name": name, **({"now": now} if now != name else {})}})
        return rows

    def bodies(self):
        """목록에는 본문을 싣지 않는다. 본문에서 찾을 때만 따로 읽는다."""
        return dict(self.db.execute("SELECT id,body FROM mail JOIN mailbox_entry ON mid=id WHERE mailbox=%s",
                                    (self.box,)).fetchall())

    def detail(self, mid):
        with self.db.cursor(row_factory=dict_row) as cur:
            result = cur.execute("""
                SELECT m.id,m.sender,m.sender_address,m.recipients,m.recipient_names,m.cc,m.cc_names,m.title,m.body,m.time,
                       m.sent_at,m.received_at,m.source,m.message_id,p.mid AS reply_to,b.sent,
                       x.source AS provider,x.account,x.folder,x.uid,x.uidvalidity,x.original_id,x.in_reply_to,x.refs,
                       d.request_id::text,d.result,d.state AS dispatch_state,d.quote_id,d.estimate_id,d.order_id
                FROM mail m JOIN mailbox_entry b ON b.mid=m.id
                LEFT JOIN external_mail x ON x.mid=m.id
                LEFT JOIN mail_dispatch d ON d.mid=m.id
                LEFT JOIN mailbox_entry p ON p.mailbox=b.mailbox AND p.mid=m.reply_to
                WHERE b.mailbox=%s AND m.id=%s
            """, (self.box, mid)).fetchone()
            if not result:
                raise LookupError
            cur.execute("UPDATE mailbox_entry SET is_read=true WHERE mailbox=%s AND mid=%s AND NOT is_read",
                        (self.box, mid))
            result["files"] = cur.execute("""
                SELECT id,filename,octet_length(content) AS size FROM mail_file WHERE mid=%s ORDER BY id
            """, (mid,)).fetchall()
            for file in result["files"]:
                file["kind"] = preview.kind(file["filename"])
            result["replies"] = cur.execute("""
                SELECT m.id FROM mail m JOIN mailbox_entry b ON b.mid=m.id
                WHERE b.mailbox=%s AND m.reply_to=%s ORDER BY m.id
            """, (self.box, mid)).fetchall()
            return result

    def attachment(self, mid, fid):
        with self.db.cursor(row_factory=dict_row) as cur:
            row = cur.execute("""
                SELECT filename,content FROM mail_file JOIN mailbox_entry USING(mid)
                WHERE mailbox=%s AND mid=%s AND id=%s
            """, (self.box, mid, fid)).fetchone()
            if not row:
                raise LookupError
            return row

    def send(self, draft):
        return self.deliver(self.db, self.box, draft, None)

    def reply(self, mid, draft):
        if type(mid) is not int:
            raise ValueError
        return self.deliver(self.db, self.box, draft, mid)


def save_files(db, mid, files):
    for filename, content in files:
        db.execute("INSERT INTO mail_file(mid,filename,content) VALUES (%s,%s,%s)",
                   (mid, filename, content))


def stored_files(db, mid):
    return db.execute("SELECT filename,content FROM mail_file WHERE mid=%s ORDER BY id", (mid,)).fetchall()


def add_entry(db, box, mid, sent):
    db.execute("INSERT INTO mailbox_entry(mailbox,mid,sent,is_read) VALUES (%s,%s,%s,%s)",
               (box, mid, sent, sent))
