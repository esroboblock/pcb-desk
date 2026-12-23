"""PostgreSQL 가상 메일함. 주소는 로컬 배달 키로만 사용한다."""
import base64
import re
from typing import Protocol
from uuid import UUID

from psycopg.rows import dict_row

STAFF = "desk@example.test"
MAX_BYTES = 10 * 1024 * 1024


class RetryConflict(Exception):
    """이미 저장한 발송 키로 다른 원문을 보냈다."""


class Mailbox(Protocol):
    def messages(self) -> list[dict]: ...
    def bodies(self) -> dict[int, str]: ...
    def detail(self, mid: int) -> dict: ...
    def send(self, draft: dict) -> int: ...
    def reply(self, mid: int, draft: dict) -> int: ...
    def attachment(self, mid: int, fid: int) -> dict: ...


def address(value):
    value = value.strip().lower()
    if len(value) > 254 or not re.fullmatch(r"[a-z0-9._+-]+@[a-z0-9.-]+", value):
        raise ValueError
    return value


def lock_incoming(db, mid):
    if type(mid) is not int or not db.execute("""
        SELECT 1 FROM mail JOIN mailbox_entry ON mid=id
        WHERE id=%s AND mailbox='staff' AND NOT sent FOR UPDATE OF mail, mailbox_entry
    """, (mid,)).fetchone():
        raise ValueError


def supplement(db, mid, qid, remove):
    lock_incoming(db, mid)
    if type(qid) is not int or type(remove) is not bool:
        raise ValueError
    if remove:
        db.execute("DELETE FROM quote_extra WHERE mid=%s AND quote_id=%s", (mid, qid))
    else:
        if db.execute("SELECT 1 FROM quote WHERE mid=%s", (mid,)).fetchone():
            raise ValueError
        db.execute("INSERT INTO quote_extra VALUES (%s,%s) ON CONFLICT DO NOTHING", (mid, qid))
        if not db.execute("SELECT 1 FROM quote_extra WHERE mid=%s AND quote_id=%s", (mid, qid)).fetchone():
            raise ValueError


def decode_files(draft):
    files = []
    total = 0
    for file in draft.get("files", []):
        content = base64.b64decode(file["data"], validate=True)
        total += len(content)
        if total > MAX_BYTES:
            raise OverflowError
        filename = file["filename"]
        if not filename.strip() or len(filename.encode()) > 255 or re.search(r'[\\/\x00-\x1f]', filename):
            raise ValueError
        files.append((filename, content))
    return files


class PostgresMailbox:
    def __init__(self, db, box):
        self.db = db
        self.box = box

    def messages(self):
        fields = joins = ""
        if self.box == "staff":
            fields = """,m.type,m.sender_company_id,s.name AS company,x.quote_id AS extra,
                q.id AS qid,q.customer_id,c.name AS customer,q.created,q.number,q.memo,
                CASE WHEN q.canceled THEN '취소'
                     WHEN EXISTS(SELECT 1 FROM estimate e WHERE e.quote_id=q.id AND NOT e.canceled) THEN '완료'
                     WHEN q.id IS NOT NULL THEN '접수' END AS status"""
            joins = """LEFT JOIN customer s ON s.id=m.sender_company_id
                LEFT JOIN quote q ON q.mid=m.id LEFT JOIN customer c ON c.id=q.customer_id
                LEFT JOIN quote_extra x ON x.mid=m.id"""
        with self.db.cursor(row_factory=dict_row) as cur:
            return cur.execute(f"""
                SELECT m.id,m.sender,m.sender_address,m.title,m.recipients,b.sent,b.is_read,
                    coalesce(to_char(CASE WHEN b.sent THEN sent_at ELSE received_at END,
                                     'YYYY-MM-DD HH24:MI:SS'),m.time) AS time,
                    EXISTS(SELECT 1 FROM mail_file f WHERE f.mid=m.id) AS attached
                    {fields}
                FROM mailbox_entry b JOIN mail m ON m.id=b.mid {joins}
                WHERE b.mailbox=%s ORDER BY m.id DESC
            """, (self.box,)).fetchall()

    def bodies(self):
        """목록에는 본문을 싣지 않는다. 본문에서 찾을 때만 따로 읽는다."""
        return dict(self.db.execute("SELECT id,body FROM mail JOIN mailbox_entry ON mid=id WHERE mailbox=%s",
                                    (self.box,)).fetchall())

    def detail(self, mid):
        with self.db.cursor(row_factory=dict_row) as cur:
            result = cur.execute("""
                SELECT m.id,m.sender,m.sender_address,m.recipients,m.cc,m.title,m.body,m.time,
                       m.sent_at,m.received_at,m.source,m.message_id,p.mid AS reply_to,b.sent
                FROM mail m JOIN mailbox_entry b ON b.mid=m.id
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
        return self._deliver(draft, None)

    def reply(self, mid, draft):
        if type(mid) is not int:
            raise ValueError
        parent = self.db.execute("""
            SELECT 1 FROM mailbox_entry WHERE mid=%s AND mailbox=%s
        """, (mid, self.box)).fetchone()
        if not parent:
            raise LookupError
        return self._deliver(draft, mid)

    def _deliver(self, draft, parent):
        staff = self.box == "staff"
        sender = STAFF if staff else self.box
        name = "PCB Desk" if staff else draft["name"].strip()
        to = address(draft["to"])
        cc = [address(item) for item in draft.get("cc", "").split(",") if item.strip()]
        if (not staff and to != STAFF) or sender in [to, *cc]:
            raise ValueError
        if not name or not draft["title"].strip() or not isinstance(draft["body"], str):
            raise ValueError
        # 발신함마다 재시도 키를 분리해 다른 발신자의 원문을 참조하지 않는다.
        key = sender + "/" + str(UUID(draft["key"]))
        files = decode_files(draft)
        envelope = (name, sender, [to], cc, draft["title"], draft["body"])
        with self.db.transaction():
            row = self.db.execute("""
                INSERT INTO mail(sender,sender_address,recipients,cc,title,body,sent_at,received_at,
                                 source,message_id,reply_to)
                VALUES (%s,%s,%s,%s,%s,%s,now(),now(),'virtual',%s,%s)
                ON CONFLICT(source,message_id) DO NOTHING RETURNING id
            """, (*envelope, key, parent)).fetchone()
            if not row:
                mid, *saved = self.db.execute("""
                    SELECT id,sender,sender_address,recipients,cc,title,body,reply_to
                    FROM mail WHERE source='virtual' AND message_id=%s
                """, (key,)).fetchone()
                if saved != [*envelope, parent]:
                    raise RetryConflict
                stored_files = self.db.execute("""
                    SELECT filename,content FROM mail_file WHERE mid=%s ORDER BY id
                """, (mid,)).fetchall()
                if stored_files != files:
                    raise RetryConflict
                return mid
            mid = row[0]
            for filename, content in files:
                self.db.execute("INSERT INTO mail_file(mid,filename,content) VALUES (%s,%s,%s)",
                                (mid, filename, content))
            for recipient in {sender, to, *cc}:
                box = "staff" if recipient == STAFF else recipient
                self.db.execute("""
                    INSERT INTO mailbox_entry(mailbox,mid,sent,is_read) VALUES (%s,%s,%s,%s)
                """, (box, mid, box == self.box, box == self.box))
            return mid
