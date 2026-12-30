"""메일 한 통과 답장으로 이어진 대화. 한 메일함 안에서만 찾고, 읽음으로 바꾸지 않는다."""
from collections import defaultdict

from psycopg.rows import dict_row

LIMIT = 200


def related(db, box, mid):
    """mid와 이어진 메일의 번호. 저장된 답장 관계와, 같은 계정에서 가져온 메일의 머리글(Message-ID)을 끝까지 따라간다."""
    keys, holders = {}, defaultdict(list)
    for item, parent, source, account, *ids in db.execute("""
        SELECT m.id,m.reply_to,x.source,x.account,x.original_id,x.in_reply_to,array_to_string(x.refs,' ')
        FROM mailbox_entry b JOIN mail m ON m.id=b.mid LEFT JOIN external_mail x ON x.mid=m.id WHERE b.mailbox=%s
    """, (box,)):
        # 원문이 메일함에 없어도 같은 원문에 답장한 메일끼리는 이어진다. 머리글도 가진 메일 없이 이어 준다.
        keys[item] = {item, parent} - {None} | {(source, account, one) for text in ids if text for one in text.split()}
        for key in keys[item]:
            holders[key].append(item)
    if mid not in keys:
        raise LookupError
    found, waiting, passed = {mid}, [mid], set()
    while waiting:
        for key in keys[waiting.pop()] - passed:
            passed.add(key)
            new = set(holders[key]) - found
            found |= new
            waiting += new
    return found


def thread(db, box, mid):
    """오래된 순서의 대화. 너무 길면 최근 메일만 싣고 more로 알린다. mid는 언제나 든다."""
    with db.cursor(row_factory=dict_row) as cur:
        rows = cur.execute("""
            SELECT m.id,m.title,m.sender,b.sent,b.is_read,
                coalesce(to_char(at AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD HH24:MI:SS'),m.time) AS time,
                EXISTS(SELECT 1 FROM mail_file f WHERE f.mid=m.id) AS attached
            FROM mailbox_entry b JOIN mail m ON m.id=b.mid
            CROSS JOIN LATERAL (SELECT CASE WHEN b.sent THEN m.sent_at ELSE m.received_at END AS at) t
            WHERE b.mailbox=%s AND m.id=ANY(%s) ORDER BY at NULLS FIRST,m.id
        """, (box, list(related(db, box, mid)))).fetchall()
    older = rows[:-LIMIT]
    if older:
        opened = [row for row in older if row["id"] == mid]
        rows = opened + rows[-LIMIT + len(opened):]
    return {"messages": rows, "more": bool(older)}
