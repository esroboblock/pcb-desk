"""공정 이동. 찍은 작지번호를 읽어 사양서가 지금 있는 공정을 기록한다."""

import unicodedata

from backend.common.documents import Conflict, Invalid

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
    """찍은 글자의 사양서. 화면이 양식을 그대로 보이도록 지금 저장된 칸을 모두 준다."""
    number = read_number(text)
    if not number:
        raise Invalid("작지번호가 비어 있습니다.")
    # 기록하는 사이에 사양서가 지워지거나 바뀌지 않게 한다.
    found = db.execute(f"SELECT id,made,head,rows,{korean('recalled')} FROM spec_sheet WHERE number=%s FOR KEY SHARE", (number,)).fetchone()
    if not found:
        shown = number if len(number) <= 40 else number[:40] + "…"
        raise Invalid(f"‘{shown}’ 번호로 저장한 사양서가 없습니다.")
    sid, made, head, rows, recalled = found
    return {"sheet": sid, "number": number, "made": made, "head": head, "rows": rows, "recalled": recalled}


def korean(column):
    return f"to_char({column} AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD HH24:MI')"


def place_of(db, sid):
    """현황의 번호와 그때 사양서가 있던 공정, 들어온 시각. 화면이 늦게 온 답을 가려내도록 한 문장으로 읽는다."""
    return db.execute(f"SELECT version,process,{korean('entered')} FROM process_board LEFT JOIN process_place ON sheet_id=%s", (sid,)).fetchone()


def find(db, text):
    found = find_sheet(db, text)
    version, process, entered = place_of(db, found["sheet"])
    return {**found, "board": version, "process": process, "entered": entered}


def lock_board(db):
    """찍기와 빼기, 회수를 한 줄로 세운다. 회수가 이 줄에서 기다리는 찍기와 서로 기다리지 않게 사양서보다 먼저 잠근다."""
    db.execute("SELECT 1 FROM process_board FOR UPDATE")


def scan(db, data, *, record):
    """사양서를 찍은 공정으로 옮긴다. 이미 그 공정에 있으면 아무것도 바꾸지 않는다. record는 업무 이력을 남기는 함수다."""
    process, text = data["process"], data["text"]
    if process not in PROCESSES:
        raise Invalid("모르는 공정입니다. 새로고침해 이 기기의 공정을 다시 골라 주세요.")
    lock_board(db)
    found = find_sheet(db, text)
    if found["recalled"]:
        raise Invalid(f"회수한 사양서입니다. 공정에 넣지 마세요. (회수한 시각 {found['recalled']})")
    version, before, entered = place_of(db, found["sheet"])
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
        version, _, entered = place_of(db, found["sheet"])
    return {**found, "board": version, "result": result, "process": process, "came_from": before, "entered": entered}


def take_out(db, key, value):
    """그 자리의 사양서를 공정에서 빼고 뺀 기록과 현황의 번호를 남긴다. 뺀 사양서와 공정을 돌려주고, 자리가 없으면 None이다."""
    gone = db.execute(f"""WITH gone AS (DELETE FROM process_place WHERE {key}=%s RETURNING *)
                          INSERT INTO process_removal(scan_id,sheet_id,process,removed)
                          SELECT scan_id,sheet_id,process,clock_timestamp() FROM gone RETURNING sheet_id,process""", (value,)).fetchone()
    if gone:
        db.execute("UPDATE process_board SET version=version+1")
    return gone


def remove(db, data, *, record):
    """화면에서 본 자리에 그대로 있으면 공정에서 뺀다. 그사이 옮겨졌으면 빼지 않는다."""
    sid = data["scan"]
    if type(sid) is not int:
        raise ValueError
    lock_board(db)
    removed = take_out(db, "scan_id", sid)
    if removed:
        record(db, "process_place", removed[0], "remove", related=sid)
        return
    found = db.execute("SELECT sheet_id,process FROM process_scan WHERE id=%s", (sid,)).fetchone()
    if not found:
        raise ValueError
    _, now, entered = place_of(db, found[0])
    if not now:
        raise Conflict("다른 화면에서 이미 뺀 사양서입니다.")
    name = PROCESSES.get(now, now)
    if now == found[1]:
        raise Conflict(f"빼지 않았습니다. 그사이 {name}에 다시 들어왔습니다. ({entered})")
    raise Conflict(f"빼지 않았습니다. 그사이 다른 공정으로 옮겨져 지금은 {name}에 있습니다. ({entered})")


def recorded(db, sheet):
    """공정에서 찍은 적이 있는 사양서인지. 뺀 뒤에도 참이다."""
    return db.execute("SELECT EXISTS(SELECT 1 FROM process_scan WHERE sheet_id=%s)", (sheet,)).fetchone()[0]


# 빼지 않은 기록이 하나라도 있으면 모델과 수량을 잠근다. 잘못 찍은 것을 모두 빼면 풀리고, 한 공정이라도 지나갔으면 마지막에 빼도 잠긴 채다.
LOCKED = """EXISTS(SELECT 1 FROM process_scan WHERE sheet_id={} AND NOT EXISTS(SELECT 1 FROM process_removal WHERE scan_id=process_scan.id))"""


# 회수한 것이 아니면 모델과 수량이 잠겼을 때가 진행이다. 저장하지 않고 읽을 때마다 정한다.
STATUS = f"CASE WHEN s.number IS NULL THEN '초안' WHEN s.recalled IS NOT NULL THEN '회수' WHEN {LOCKED.format('s.id')} THEN '진행' ELSE '등록' END AS status"


# 공정이 바뀐 횟수. 찍은 기록과 뺀 기록을 센다. 화면이 본 뒤에 옮기거나 뺐는지를 이 수로 안다.
MOVES = "SELECT p.sheet_id AS moved,count(*)+count(r.scan_id) AS moves FROM process_scan p LEFT JOIN process_removal r ON r.scan_id=p.id"


def check_moves(db, sheet, seen):
    """화면에서 본 뒤에 공정이 바뀌었으면 지금 있는 공정을 알리고 멈춘다. 현황을 잠근 뒤에 부른다."""
    found = db.execute(f"{MOVES} WHERE p.sheet_id=%s GROUP BY 1", (sheet,)).fetchone()
    if (found[1] if found else 0) == seen:
        return
    _, now, _ = place_of(db, sheet)
    place = f"지금 {PROCESSES.get(now, now)}에 있습니다." if now else "지금 어느 공정에도 없습니다."
    raise Conflict(f"그사이 공정이 바뀌었습니다. {place} 새로고침해 확인한 뒤 다시 회수해 주세요.")


def locked(db, sheet):
    return db.execute(f"SELECT {LOCKED.format('%s')}", (sheet,)).fetchone()[0]


def with_places(db):
    """사양서에 지금 있는 공정과 들어온 시각, 찍은 적이 있는지, 공정이 바뀐 횟수, 모델과 수량이 잠겼는지, 상태를 붙인다."""
    return db.execute(f"""SELECT s.*,process,{korean('entered')} AS entered,EXISTS(SELECT 1 FROM process_scan WHERE sheet_id=s.id) AS recorded,coalesce(m.moves,0) AS moves,
                                 {LOCKED.format('s.id')} AS locked,{STATUS},{korean('s.recalled')} AS recalled
                          FROM spec_sheet s LEFT JOIN process_place ON sheet_id=id LEFT JOIN ({MOVES} GROUP BY 1) m ON moved=id ORDER BY id DESC""").fetchall()


def board(db, seen=None):
    """공정마다 지금 있는 사양서를 들어온 순서로 준다. 화면이 이미 본 번호와 같으면 None이다."""
    version = db.execute("SELECT version FROM process_board").fetchone()[0]
    if version == seen:
        return None
    places = db.execute(f"""SELECT sheet_id,number,process,{korean('entered')},scan_id
                            FROM process_place JOIN spec_sheet ON id=sheet_id ORDER BY scan_id""").fetchall()
    return {"version": version, "places": [dict(zip(("sheet", "number", "process", "entered", "scan"), row)) for row in places]}
