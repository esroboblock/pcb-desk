"""업무 문서를 저장하는 서비스가 함께 쓰는 번호, 예외, 글 검사, 삭제 순서. Flask를 쓰지 않는다."""

MAX_TEXT = 300
MAX_MEMO = 5000


class Conflict(Exception):
    """다른 요청이 먼저 저장한 상태를 덮어쓰지 않는다. 메시지는 화면에 그대로 보여 준다.

    more는 메시지와 함께 돌려줄 값이다."""

    def __init__(self, *message, **more):
        super().__init__(*message)
        self.more = more


class Invalid(ValueError):
    """입력값이 잘못된 이유를 화면에 그대로 보여 준다."""


def next_turn(db, counter):
    """한국 시간 날짜와 그날의 다음 순번. counter는 날짜별 마지막 순번을 둔 테이블이다."""
    # 같은 날짜의 등록은 이 행의 잠금을 기다리므로 순번이 겹치지 않는다. 삭제한 번호도 다시 쓰지 않는다.
    return db.execute(f"""
        INSERT INTO {counter}(day,last) VALUES ((CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Seoul')::date,1)
        ON CONFLICT(day) DO UPDATE SET last={counter}.last+1 RETURNING day,last
    """).fetchone()


def next_number(db, counter, prefix):
    day, last = next_turn(db, counter)
    return f"{prefix}{day:%y%m%d}{last:04}"


def read_text(value, limit, what):
    if type(value) is not str:
        raise ValueError
    if len(value) > limit:
        raise Invalid(f"{what} {limit}자까지 적을 수 있습니다.")
    return value.replace("\r\n", "\n").strip()


def read_reason(value, what):
    """꼭 적어야 하는 사유. what은 받침이 없는 말로 끝난다."""
    reason = read_text(value, MAX_TEXT, f"{what}는")
    if not reason:
        raise Invalid(f"{what}를 적어 주세요.")
    return reason


def read_cancel_reason(value):
    return read_reason(value, "취소 사유")


def read_memo(memo):
    if not isinstance(memo, str):
        raise ValueError
    memo = memo.replace("\r\n", "\n").strip()
    if len(memo) > MAX_MEMO:
        raise Invalid(f"업무 메모는 {MAX_MEMO:,}자 이내로 적어 주세요.")
    return memo


def save_memo(db, kind, rid, data, *, lock, record=None):
    """업무 메모를 저장한다. 화면이 읽은 메모(before)가 그대로일 때만 바꾼다. kind는 문서의 테이블이자 이력의 종류다."""
    memo, before = read_memo(data["memo"]), data["before"]
    if not isinstance(before, str):
        raise ValueError
    lock(db, rid)
    if not db.execute(f"UPDATE {kind} SET memo=%s WHERE id=%s AND memo=%s", (memo, rid, before)).rowcount:
        raise Conflict("다른 화면에서 업무 메모를 고쳤습니다. 적은 내용을 따로 복사해 두고 새로고침해 확인해 주세요.")
    if memo != before and record is not None:
        record(db, kind, rid, "memo")


def delete_document(db, kind, rid, count, *, inspect, remove, record=None):
    """잠그고 다시 확인한 영향이 화면에서 본 것과 같을 때만 지운다. HTTP 상태 코드와 영향을 돌려준다."""
    with db.transaction():
        info = inspect(db, rid, lock=True)
        if info is None:
            return 404, {}
        if info["links"] or info.get("blocked") or info["count"] != count:
            return 409, info
        remove(db, rid)
        if record is not None:
            record(db, kind, rid, "delete")
        return 200, {}
