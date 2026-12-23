"""데모 전용 로컬 배달."""
from uuid import UUID
from history import record

from mail_store import (PostgresMailbox as StoredMailbox, RetryConflict, address, add_entry, check_reply,
                        decode_files, save_files, stored_files, MAX_BYTES as MAX_BYTES)

STAFF = "desk@example.test"


class PostgresMailbox(StoredMailbox):
    """기존 가상 메일함 호출 호환."""
    def __init__(self, db, box):
        super().__init__(db, box, deliver)


def deliver(db, box, draft, parent):
    staff = box == "staff"
    sender = STAFF if staff else box
    name = "PCB Desk" if staff else draft["name"].strip()
    to = address(draft["to"]).lower()
    cc = [address(item).lower() for item in draft.get("cc", "").split(",") if item.strip()]
    if (not staff and to != STAFF) or sender in [to, *cc]:
        raise ValueError
    if not name or not draft["title"].strip() or not isinstance(draft["body"], str):
        raise ValueError
    # 발신함마다 재시도 키를 분리해 다른 발신자의 원문을 참조하지 않는다.
    key = sender + "/" + str(UUID(draft["key"]))
    files = decode_files(draft)
    envelope = (name, sender, [to], cc, draft["title"], draft["body"])
    with db.transaction():
        check_reply(db, box, parent, None)
        row = db.execute("""
            INSERT INTO mail(sender,sender_address,recipients,cc,title,body,sent_at,received_at,
                             source,message_id,reply_to)
            VALUES (%s,%s,%s,%s,%s,%s,now(),now(),'virtual',%s,%s)
            ON CONFLICT(source,message_id) DO NOTHING RETURNING id
        """, (*envelope, key, parent)).fetchone()
        if not row:
            mid, *saved = db.execute("""
                SELECT id,sender,sender_address,recipients,cc,title,body,reply_to
                FROM mail WHERE source='virtual' AND message_id=%s
            """, (key,)).fetchone()
            if saved != [*envelope, parent]:
                raise RetryConflict
            if stored_files(db, mid) != files:
                raise RetryConflict
            return mid
        mid = row[0]
        save_files(db, mid, files)
        for recipient in {sender, to, *cc}:
            target = "staff" if recipient == STAFF else recipient
            add_entry(db, target, mid, target == box)
        record(db, "mail", mid, "virtual_reply" if parent else "virtual_send", related=parent)
        return mid
