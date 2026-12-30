"""사양서 저장과 회수, 삭제, 작지번호의 QR. 칸의 이름은 화면(frontend/specifications/view.js)의 headNames, rowNames와 같다."""

import io
import logging
import re

import segno
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from backend.common import publication
from backend.common.documents import MAX_TEXT, Conflict, Invalid, next_turn, read_reason, read_text
from backend.processes import service as processes

from . import holds

HEAD = ("print", "kind", "cut", "per_panel", "per_kit", "per_sheet", "deliver", "put", "panel_width", "panel_height", "company", "plating",
        "layers", "thickness", "cu_inner", "cu_outer", "link", "special", "gap", "loss_width", "loss_height", "panels", "due", "method")
ROW = ("name", "pcs_size", "array", "kit_size", "quantity", "kit", "cu_outer", "psr_top", "psr_bottom", "silk_top", "silk_bottom", "finish", "due")
# 화면이 넣은 모델의 특이사항을 모두 이어 적으므로 다른 칸보다 길게 받는다.
LONGER = {"special": 20_000}


# 공정에 들어간 뒤에는 바꾸지 않는 줄의 칸
AMOUNTS = ("quantity", "kit")


def amounts(rows):
    """모델마다의 수량. 줄의 차례는 가리지 않는다."""
    return {row["model"]: [row["cells"].get(key, "") for key in AMOUNTS] for row in rows}


def read_cell(key, value):
    # 너무 길면 앞의 글자로 어느 칸인지 알린다.
    start = " ".join(str(value)[:40].split())[:20]
    return read_text(value, LONGER.get(key, MAX_TEXT), f"사양서의 ‘{start}…’ 칸은")


def read_cells(raw, keys):
    if not isinstance(raw, dict) or raw.keys() - set(keys):
        raise ValueError
    cells = {key: read_cell(key, value) for key, value in raw.items()}
    return {key: value for key, value in cells.items() if value}


def read_head(raw):
    """머리 칸과 사람이 고쳐서 다시 계산하지 않는 칸(manual)."""
    manual = raw["manual"]
    if not isinstance(manual, list) or set(manual) - set(HEAD):
        raise ValueError
    return {"cells": read_cells(raw["cells"], HEAD), "manual": [key for key in HEAD if key in manual]}


def read_rows(raws):
    """넣은 차례대로 모델 번호와 줄의 값."""
    if not isinstance(raws, list) or any(type(raw["model"]) is not int for raw in raws):
        raise ValueError
    if len({raw["model"] for raw in raws}) != len(raws):
        raise ValueError
    if not raws:
        raise Invalid("수주 대기 모델을 하나 이상 넣어 주세요.")
    return [{"model": raw["model"], "cells": read_cells(raw["cells"], ROW)} for raw in raws]


# 스캐너와 QR, 주소에서 모두 읽히는 글자만 쓴다. 찍은 글자도 대문자로 바꾸어 찾는다.
NUMBER = re.compile(r"[A-Z0-9][A-Z0-9-]{0,39}")


class NumberTaken(Conflict):
    """직접 적은 작지번호를 이미 썼다. sheet는 그 번호의 사양서 id이고, 지운 사양서면 None이다."""
    sheet = None


def spec_number(day, turn):
    """앱을 띄우는 쪽이 형식을 넘기지 않았을 때의 작지번호. turn은 그날의 순번이다."""
    return f"W-{day:%y%m%d}{turn:04}"


def read_new_number(text):
    """새 사양서에 직접 적은 작지번호. 비워 두었으면 빈 글자다."""
    number = processes.read_number(text)
    if number and not NUMBER.fullmatch(number):
        raise Invalid("작지번호는 영문, 숫자, -로 40자까지 적을 수 있고 첫 글자는 영문이나 숫자여야 합니다.")
    return number


def reserve_number(db, number):
    return db.execute("""INSERT INTO spec_number(number) VALUES(%s)
                         ON CONFLICT DO NOTHING RETURNING number""", (number,)).fetchone()


def issue_number(db, number, make_number):
    if number:
        created = reserve_number(db, number)
        if created is None:
            sheet = db.execute("SELECT id FROM spec_sheet WHERE number=%s", (number,)).fetchone()
            why = (f"‘{number}’ 번호의 사양서가 이미 있습니다." if sheet else
                   f"‘{number}’ 번호는 삭제한 사양서가 쓰던 번호라 다시 쓸 수 없습니다. 인쇄한 종이가 남아 있을 수 있습니다.")
            taken = NumberTaken(why + " 다른 번호를 적거나 비워 두고 저장해 주세요.")
            taken.sheet = sheet and sheet[0]
            raise taken
        return created[0]
    tried = set()
    while True:
        turn, made = next_turn(db, "spec_counter"), None
        try:
            made = make_number(*turn)
            usable = NUMBER.fullmatch(made) and made not in tried
        except Exception:
            logging.getLogger(__name__).exception("작지번호를 만드는 함수가 실패했습니다.")
            usable = False
        if not usable:
            logging.getLogger(__name__).error("작지번호를 만드는 함수의 결과를 쓸 수 없습니다: %r", made)
            raise Conflict("작지번호를 붙이지 못해 저장하지 않았습니다. 번호를 직접 적어 저장하거나 관리자에게 알려 주세요.")
        # 이미 쓴 번호면 다음 순번으로 넘어간다.
        created = reserve_number(db, made)
        if created is not None:
            return created[0]
        tried.add(made)


GONE = "다른 화면에서 삭제한 사양서입니다. 적은 값을 따로 복사해 두고 새로고침해 확인해 주세요."
CHANGED = "다른 화면에서 이 사양서를 먼저 저장했습니다. 적은 값을 따로 복사해 두고 새로고침해 확인해 주세요."


def lock_sheet(db, sid, version):
    """화면에서 본 그대로이고 회수하지 않은 사양서를 잠그고 저장된 줄을 돌려준다."""
    if type(sid) is not int or type(version) is not int:
        raise ValueError
    found = db.execute("SELECT version,rows,recalled FROM spec_sheet WHERE id=%s FOR UPDATE", (sid,)).fetchone()
    if not found:
        raise Conflict(GONE)
    if found[2]:
        raise Conflict("이미 회수한 사양서입니다. 고치거나 다시 회수할 수 없습니다. 새로고침해 확인해 주세요.")
    if found[0] != version:
        raise Conflict(CHANGED)
    return found[1]


def refused_model(raw, found):
    """사양서에 넣을 수 없는 까닭. seen은 화면이 불러올 때 읽은 수주의 값이다."""
    name, seen = raw["cells"].get("name") or "제품명 없음", raw["seen"]
    if not found:
        return f"‘{name}’ 모델은 다른 화면에서 삭제했습니다."
    if found["number"]:
        return f"‘{name}’ 모델은 사양서 {found['number']}에 들어 있습니다."
    if found["status"] == "분석":
        return f"‘{name}’ 모델은 제품 분석이 끝나지 않았습니다."
    if found["status"] != "대기":
        return f"‘{name}’ 모델은 이미 {found['status']} 상태입니다."
    if found["quantity"] is None:
        return f"‘{name}’ 모델은 수주에 수량이 없습니다."
    if found["holder"]:
        return f"‘{name}’ 모델은 다른 사양서에 넣는 중입니다. (사용 중 · {found['holder']})"
    due = found["due_date"] and found["due_date"].isoformat()
    if (seen["spec"], seen["quantity"], seen["due_date"]) != (found["spec"], found["quantity"], due):
        return f"‘{name}’ 모델은 불러온 뒤에 수주의 내용이 바뀌었습니다."


def check_targets(db, sid, raws, holders):
    wanted = [raw["model"] for raw in raws]
    with db.cursor(row_factory=dict_row) as cursor:
        models = {model["id"]: {**model, "holder": holders.get(model["id"])} for model in cursor.execute("""
            SELECT m.id,CASE WHEN m.status='대기' AND m.analysis='분석' THEN '분석' ELSE m.status END AS status,
                   m.spec,m.quantity,m.due_date,coalesce(s.number,case when c.sheet_id<>%s then concat('초안 #',c.sheet_id) end) as number FROM order_model m LEFT JOIN spec_sheet s ON s.id=m.sheet_id
            LEFT JOIN spec_claim c ON c.model_id=m.id WHERE m.id=ANY(%s)""", (sid or 0, list(wanted)))}
    refused = [reason for raw in raws if raw["model"] in wanted and (reason := refused_model(raw, models.get(raw["model"])))]
    if refused:
        raise Conflict("\n".join([*refused, "줄을 빼고 저장하거나, 뺀 뒤 다시 불러와 주세요."]))


def save(db, data, *, lock_models, move_models, record, actor=None, make_number=spec_number):
    if data.get("action") == "issue":
        return issue(db, data, lock_models, move_models, record, actor, make_number)
    if set(data) - {"head", "rows", "sheet", "version", "number", "screen", "extensions", "source"}:
        raise ValueError
    if type(data["rows"]) is not list or type(data["head"]) is not dict:
        raise ValueError
    if any(type(row) is not dict or type(row["seen"]) is not dict or set(row["seen"]) != {"spec", "quantity", "due_date"} for row in data["rows"]):
        raise ValueError
    if set(data["head"]) - {"cells", "manual"} or any(set(row) - {"model", "cells", "seen"} for row in data["rows"]):
        raise ValueError
    head, rows, sid = read_head(data["head"]), read_rows(data["rows"]), data.get("sheet")
    number = read_new_number(data["number"]) if "number" in data else None
    screen = holds.read_screen(data["screen"]) if "screen" in data else None
    wanted = {row["model"] for row in rows}
    before = set()
    created = None
    if sid is not None:
        lock_sheet(db, sid, data["version"])
        if db.execute("SELECT number FROM spec_sheet WHERE id=%s", (sid,)).fetchone()[0]:
            raise Conflict("발행한 사양서는 복사해 정정해 주세요.")
        if "source" in data:
            raise ValueError
        earlier = dict(db.execute("SELECT model_id,evidence FROM spec_claim WHERE sheet_id=%s", (sid,)).fetchall())
        before = set(earlier)
        if any(raw["model"] in earlier and earlier[raw["model"]] != raw["seen"] for raw in data["rows"]):
            raise Conflict("확보한 모델의 수주 내용이 바뀌었습니다.")
    holds.lock(db)
    lock_models(db, wanted | before)
    check_targets(db, sid, data["rows"], holds.others(db, wanted - before, screen, actor))
    if sid is None:
        if "version" in data:
            raise ValueError
        source = data.get("source")
        if source is not None and (type(source) is not int or not db.execute("SELECT id FROM spec_sheet WHERE id=%s AND number IS NOT NULL", (source,)).fetchone()):
            raise ValueError
        sid, = db.execute("""INSERT INTO spec_sheet(requested_number,made,head,rows,source_id)
                             VALUES(%s,(now() AT TIME ZONE 'Asia/Seoul')::date,%s,%s,%s) RETURNING id""",
                          (number, Jsonb(head), Jsonb(rows), source)).fetchone()
        if source:
            db.execute("UPDATE spec_sheet SET extensions=(SELECT extensions FROM spec_sheet WHERE id=%s) WHERE id=%s",
                       (source, sid))
        created = sid
        record(db, "spec_sheet", sid, "create")
    else:
        db.execute("UPDATE spec_sheet SET head=%s,rows=%s,requested_number=coalesce(%s,requested_number),version=version+1 WHERE id=%s",
                   (Jsonb(head), Jsonb(rows), number, sid))
        record(db, "spec_sheet", sid, "edit")
    publication.prepare(db, "spec", sid, dict(head=head, rows=rows), data.get("extensions"))
    db.execute("DELETE FROM spec_claim WHERE sheet_id=%s", (sid,))
    for raw in data["rows"]:
        db.execute("INSERT INTO spec_claim VALUES (%s,%s,%s)", (raw["model"], sid, Jsonb(raw["seen"])))
    holds.release(db, wanted - before, screen, actor)
    return created


def issue(db, data, lock_models, move_models, record, actor, make_number):
    if set(data) != {"action", "sheet", "version"}:
        raise ValueError
    sid, version = data["sheet"], data["version"]
    if publication.replay(db, "spec", sid, version):
        return
    rows = lock_sheet(db, sid, version)
    number, requested, head = db.execute("SELECT number,requested_number,head FROM spec_sheet WHERE id=%s", (sid,)).fetchone()
    if number:
        raise Conflict("이미 발행한 사양서입니다.")
    if not rows:
        raise Conflict("모델을 하나 이상 넣어 주세요.")
    claims = dict(db.execute("SELECT model_id,evidence FROM spec_claim WHERE sheet_id=%s", (sid,)).fetchall())
    if claims.keys() != {row["model"] for row in rows} or not claims:
        raise Conflict("모델 확보 상태를 확인해 주세요.")
    lock_models(db, claims)
    check_targets(db, sid, [dict(row, seen=claims[row["model"]]) for row in rows], {})
    # 타 업무의 기준정보가 바뀌어도 재출력에는 이때의 회사·담당자·주문 수량과 가격 근거를 쓴다. 회사와 담당자는 수주에 적힌 것이고,
    # 담당자를 적지 않은 수주는 처음 이은 메일의 보낸 사람, 견적서에 적은 담당자 차례다.
    captured = db.execute("""SELECT jsonb_object_agg(m.id,jsonb_build_object(
                             'evidence',c.evidence,'order',o.number,'customer',o.party->>'customer',
                             'contact',coalesce(nullif(o.party->>'person',''),nullif(sender.name,''),person.sender,qr.sheet#>>'{head,person}',''),
                             'phone',CASE WHEN written.found THEN o.party->>'phone' ELSE coalesce(sender.phone,'') END,
                             'email',CASE WHEN written.found THEN o.party->>'email' ELSE coalesce(person.sender_address,'') END,'company_id',o.customer_id,'type',m.type,'product',m.product_id,
                             'estimate',m.estimate_id,'revision',m.revision,'price',m.price_id))
                             FROM spec_claim c JOIN order_model m ON m.id=c.model_id
                             JOIN sales_order o ON o.id=m.order_id JOIN customer u ON u.id=o.customer_id
                             CROSS JOIN LATERAL (SELECT concat(o.party->>'person',o.party->>'email',o.party->>'phone')<>'' AS found) written
                             LEFT JOIN LATERAL (SELECT e.sender,e.sender_address FROM order_mail l JOIN mail e ON e.id=l.mid
                                                WHERE l.order_id=o.id ORDER BY l.linked,l.mid LIMIT 1) person ON true
                             LEFT JOIN LATERAL (SELECT name,phone FROM customer_contact WHERE customer_id=o.customer_id
                                                AND lower(address)=lower(person.sender_address) AND address<>'' AND active AND u.active ORDER BY id LIMIT 1) sender ON true
                             LEFT JOIN quote_revision qr ON qr.quote_id=m.estimate_id AND qr.revision=m.revision
                             WHERE c.sheet_id=%s""", (sid,)).fetchone()[0]
    document = dict(head=head, rows=rows, models=captured)
    extensions = publication.prepare(db, "spec", sid, document, issue=True)
    number = issue_number(db, requested, make_number)
    frozen = publication.snapshot(db, "spec", sid, 1, version, actor and actor.actor_id, number, document, extensions)
    db.execute("""UPDATE spec_sheet SET number=%s,publication=%s,version=version+1,
                  made=(now() AT TIME ZONE 'Asia/Seoul')::date WHERE id=%s""", (number, frozen, sid))
    move_models(db, claims, "투입", sid)
    db.execute("DELETE FROM spec_claim WHERE sheet_id=%s", (sid,))
    record(db, "spec_sheet", sid, "issue")


def models_in(db, sid):
    return [row[0] for row in db.execute("SELECT id FROM order_model WHERE sheet_id=%s", (sid,))]


def recall(db, data, *, lock_models, move_models, record):
    """중간에 멈춘 사양서를 회수한다. 넣은 모델은 모두 대기로 돌아가고 양식과 사유, 있던 공정은 남는다. 되돌릴 수 없다."""
    sid, moves, reason = data["sheet"], data["moves"], read_reason(data["reason"], "회수 사유")
    if type(moves) is not int:
        raise ValueError
    # 찍기와 같은 차례(현황, 사양서)로 잠근다. 수주는 저장과 같이 맨 뒤다.
    processes.lock_board(db)
    lock_sheet(db, sid, data["version"])
    # 찍기는 사양서의 version을 올리지 않으므로 옛 화면의 회수가 방금 찍은 공정을 지우지 않게 따로 본다.
    if not db.execute("SELECT number FROM spec_sheet WHERE id=%s", (sid,)).fetchone()[0]:
        raise Conflict("초안은 작성 취소를 이용해 주세요.")
    processes.check_moves(db, sid, moves)
    place = processes.take_out(db, "sheet_id", sid)
    db.execute("""UPDATE spec_sheet SET recalled=clock_timestamp(),recall_reason=%s,recalled_from=%s,version=version+1 WHERE id=%s""",
               (reason, place and place[1], sid))
    record(db, "spec_sheet", sid, "recall")
    models = models_in(db, sid)
    lock_models(db, models)
    move_models(db, models, "대기", None)


def deletion_info(db, sid, *, lock=False):
    clause = " FOR UPDATE" if lock else ""
    found = db.execute(f"SELECT recalled,number FROM spec_sheet WHERE id=%s{clause}", (sid,)).fetchone()
    if not found:
        return None
    info = {"links": [], "count": 0}
    if found[0]:
        info["blocked"] = "회수한 사양서는 멈춘 기록으로 남기므로 삭제할 수 없습니다."
    elif found[1]:
        info["blocked"] = "발행한 사양서는 삭제할 수 없습니다."
    elif processes.recorded(db, sid):
        info["blocked"] = "공정에서 찍은 기록이 있는 사양서는 삭제할 수 없습니다."
    return info


def cancel(db, sid, version, record):
    lock_sheet(db, sid, version)
    if db.execute("SELECT number FROM spec_sheet WHERE id=%s", (sid,)).fetchone()[0]:
        raise Conflict("발행한 사양서는 회수할 수 있습니다.")
    db.execute("DELETE FROM spec_sheet WHERE id=%s", (sid,))
    record(db, "spec_sheet", sid, "delete")


def delete(db, sid, count, *, lock_models, move_models, record):
    """넣은 모델을 모두 대기로 되돌리고 지운다. 상태 코드와 삭제할 수 없는 까닭을 돌려준다."""
    with db.transaction():
        info = deletion_info(db, sid, lock=True)
        if info is None:
            return 404, {}
        if info.get("blocked") or info["count"] != count:
            return 409, info
        models = models_in(db, sid)
        lock_models(db, models)
        move_models(db, models, "대기", None)
        db.execute("DELETE FROM spec_sheet WHERE id=%s", (sid,))
        record(db, "spec_sheet", sid, "delete")
        return 200, {}


def qr(db, number):
    """작지번호만 담은 QR 그림(SVG). 둘레의 여백 네 칸을 넣고 바탕은 비운다. 저장한 사양서의 번호가 아니면 None이다."""
    if not db.execute("SELECT 1 FROM spec_sheet WHERE number=%s", (number,)).fetchone():
        return None
    image = io.BytesIO()
    # 작은 형식(Micro QR)은 읽지 못하는 스캐너가 있어 쓰지 않는다.
    segno.make_qr(number, error="m").save(image, kind="svg", border=4, omitsize=True)
    return image.getvalue()
