"""공정 이동. 찍은 작지번호를 읽어 사양서가 지금 있는 공정을 기록한다."""

import io
import unicodedata

import segno

from sheet import Invalid

# 공정의 부호와 이름을 순서대로 둔다. 기록에는 부호만 남으므로 이름은 바꿔도 되고, 쓴 부호는 다른 공정에 다시 쓰지 않는다.
PROCESSES = {"P1": "드릴", "P2": "도금", "P3": "회로", "P4": "표면처리", "P5": "검사"}


def keys(first, letters):
    return {first + i: key for i, key in enumerate(letters.split())}


# 두벌식 자판에서 첫소리, 가운뎃소리, 끝소리 글자가 놓인 자리의 영문자. 대소문자는 가리지 않는다.
KEYS = {
    **keys(0x1100, "R R S E E F A Q Q T T D W W C Z X V G"),
    **keys(0x1161, "K O I O J P U P H HK HO HL Y N NJ NP NL B M ML L"),
    **keys(0x11A8, "R R RT S SW SG E F FR FA FQ FT FX FV FG A Q QT T T D W C Z X V G"),
    # 홀로 쓴 ㅀ과 ㅄ은 따로 떨어진 부호로 풀린다.
    0x111A: "FG", 0x1121: "QT",
}


def read_number(text):
    """찍거나 적은 글자를 작지번호의 모양으로 바꾼다. 한글 입력 상태에서 찍힌 글자와 전각 글자도 읽는다."""
    if not isinstance(text, str):
        raise ValueError
    return unicodedata.normalize("NFKD", text).translate(KEYS).strip().upper()


def find_sheet(db, text):
    """찍은 글자의 사양서. 요약은 종이에 인쇄된 사양서의 값이다."""
    number = read_number(text)
    if not number:
        raise Invalid("작지번호가 비어 있습니다.")
    # 기록하는 사이에 사양서가 지워지거나 바뀌지 않게 한다.
    found = db.execute("SELECT id,head,rows FROM spec_sheet WHERE number=%s FOR KEY SHARE", (number,)).fetchone()
    if not found:
        shown = number if len(number) <= 40 else number[:40] + "…"
        raise Invalid(f"‘{shown}’ 번호로 저장한 사양서가 없습니다.")
    sid, head, rows = found
    return {"sheet": sid, "number": number, "company": head["cells"].get("company", ""),
            "models": [{key: row["cells"].get(key, "") for key in ("name", "quantity", "due")} for row in rows]}


def qr(db, number):
    """작지번호만 담은 QR 그림(SVG). 둘레의 여백 네 칸을 넣고 바탕은 비운다. 저장한 사양서의 번호가 아니면 None이다."""
    if not db.execute("SELECT 1 FROM spec_sheet WHERE number=%s", (number,)).fetchone():
        return None
    image = io.BytesIO()
    # 작은 형식(Micro QR)은 읽지 못하는 스캐너가 있어 쓰지 않는다.
    segno.make_qr(number, error="m").save(image, kind="svg", border=4, omitsize=True)
    return image.getvalue()


def korean(column):
    return f"to_char({column} AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD HH24:MI')"


def place_of(db, sid):
    row = db.execute(f"SELECT process,{korean('entered')} FROM process_place WHERE sheet_id=%s", (sid,)).fetchone()
    return row or (None, None)


def find(db, text):
    found = find_sheet(db, text)
    process, entered = place_of(db, found["sheet"])
    return {**found, "process": process, "entered": entered}


def lock_board(db):
    """찍기와 빼기를 한 줄로 세운다."""
    db.execute("SELECT 1 FROM process_board FOR UPDATE")


def scan(db, data, *, record):
    """사양서를 찍은 공정으로 옮긴다. 이미 그 공정에 있으면 아무것도 바꾸지 않는다. record는 업무 이력을 남기는 함수다."""
    process, text = data["process"], data["text"]
    if process not in PROCESSES:
        raise Invalid("모르는 공정입니다. 새로고침해 이 기기의 공정을 다시 골라 주세요.")
    found = find_sheet(db, text)
    lock_board(db)
    before, entered = place_of(db, found["sheet"])
    result = "이미 있음"
    if before != process:
        result = "옮김" if before else "들어옴"
        # 차례를 기다린 뒤의 시각이어야 기록의 순서와 시각의 순서가 같다.
        sid, now = db.execute("""INSERT INTO process_scan(sheet_id,process,came_from,scanned) VALUES(%s,%s,%s,clock_timestamp())
                                 RETURNING id,scanned""", (found["sheet"], process, before)).fetchone()
        db.execute("""INSERT INTO process_place(sheet_id,process,entered,scan_id) VALUES(%s,%s,%s,%s) ON CONFLICT (sheet_id)
                      DO UPDATE SET process=excluded.process,entered=excluded.entered,scan_id=excluded.scan_id""",
                   (found["sheet"], process, now, sid))
        db.execute("UPDATE process_board SET version=version+1")
        record(db, "process_place", found["sheet"], "move" if before else "enter", related=sid)
        entered = place_of(db, found["sheet"])[1]
    return {**found, "result": result, "process": process, "came_from": before, "entered": entered}


def remove(db, data, *, record):
    """화면에서 본 자리에 그대로 있으면 공정에서 뺀다. 빼지 못하면 그 까닭을 돌려준다."""
    sid = data["scan"]
    if type(sid) is not int:
        raise ValueError
    lock_board(db)
    removed = db.execute("""WITH gone AS (DELETE FROM process_place WHERE scan_id=%s RETURNING *)
                            INSERT INTO process_removal(scan_id,sheet_id,process,removed)
                            SELECT scan_id,sheet_id,process,clock_timestamp() FROM gone RETURNING sheet_id""", (sid,)).fetchone()
    if removed:
        db.execute("UPDATE process_board SET version=version+1")
        record(db, "process_place", removed[0], "remove", related=sid)
        return None
    found = db.execute("SELECT sheet_id,process FROM process_scan WHERE id=%s", (sid,)).fetchone()
    if not found:
        raise ValueError
    now, entered = place_of(db, found[0])
    if not now:
        return "다른 화면에서 이미 뺀 사양서입니다."
    name = PROCESSES.get(now, now)
    if now == found[1]:
        return f"빼지 않았습니다. 그사이 {name}에 다시 들어왔습니다. ({entered})"
    return f"빼지 않았습니다. 그사이 다른 공정으로 옮겨져 지금은 {name}에 있습니다. ({entered})"


def recorded(db, sheet):
    """공정에서 찍은 적이 있는 사양서인지. 뺀 뒤에도 참이다."""
    return db.execute("SELECT EXISTS(SELECT 1 FROM process_scan WHERE sheet_id=%s)", (sheet,)).fetchone()[0]


# 빼지 않은 기록이 하나라도 있으면 모델과 수량을 잠근다. 잘못 찍은 것을 모두 빼면 풀리고, 한 공정이라도 지나갔으면 마지막에 빼도 잠긴 채다.
LOCKED = """EXISTS(SELECT 1 FROM process_scan WHERE sheet_id={} AND NOT EXISTS(SELECT 1 FROM process_removal WHERE scan_id=process_scan.id))"""


def locked(db, sheet):
    return db.execute(f"SELECT {LOCKED.format('%s')}", (sheet,)).fetchone()[0]


def with_places(db):
    """사양서에 지금 있는 공정과 들어온 시각, 찍은 적이 있는지, 모델과 수량이 잠겼는지를 붙인다."""
    return db.execute(f"""SELECT s.*,process,{korean('entered')} AS entered,EXISTS(SELECT 1 FROM process_scan WHERE sheet_id=s.id) AS recorded,
                                 {LOCKED.format('s.id')} AS locked
                          FROM spec_sheet s LEFT JOIN process_place ON sheet_id=id ORDER BY id DESC""").fetchall()


def board(db, seen=None):
    """공정마다 지금 있는 사양서를 들어온 순서로 준다. 화면이 이미 본 번호와 같으면 None이다."""
    version = db.execute("SELECT version FROM process_board").fetchone()[0]
    if version == seen:
        return None
    places = db.execute(f"""SELECT sheet_id,number,process,{korean('entered')},scan_id
                            FROM process_place JOIN spec_sheet ON id=sheet_id ORDER BY scan_id""").fetchall()
    return {"version": version, "places": [dict(zip(("sheet", "number", "process", "entered", "scan"), row)) for row in places]}
