"""업무 문서를 저장하는 서비스가 함께 쓰는 번호, 예외, 글 검사, 삭제 순서. Flask를 쓰지 않는다."""

MAX_TEXT = 300
MAX_MEMO = 5000


class Conflict(Exception):
    """다른 요청이 먼저 저장한 상태를 덮어쓰지 않는다. 메시지는 화면에 그대로 보여 준다."""


class Invalid(ValueError):
    """입력값이 잘못된 이유를 화면에 그대로 보여 준다."""


def next_number(db, counter, prefix):
    """한국 시간 날짜와 그날의 순번으로 번호를 만든다. counter는 날짜별 마지막 순번을 둔 테이블이다."""
    # 같은 날짜의 등록은 이 행의 잠금을 기다리므로 순번이 겹치지 않는다. 삭제한 번호도 다시 쓰지 않는다.
    day, last = db.execute(f"""
        INSERT INTO {counter}(day,last) VALUES ((CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Seoul')::date,1)
        ON CONFLICT(day) DO UPDATE SET last={counter}.last+1 RETURNING day,last
    """).fetchone()
    return f"{prefix}{day:%y%m%d}{last:04}"


def read_text(value, limit, what):
    if type(value) is not str:
        raise ValueError
    if len(value) > limit:
        raise Invalid(f"{what} {limit}자까지 적을 수 있습니다.")
    return value.replace("\r\n", "\n").strip()


def read_memo(memo):
    if not isinstance(memo, str):
        raise ValueError
    memo = memo.replace("\r\n", "\n").strip()
    if len(memo) > MAX_MEMO:
        raise Invalid(f"업무 메모는 {MAX_MEMO:,}자 이내로 적어 주세요.")
    return memo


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
