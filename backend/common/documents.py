"""업무 문서를 저장하는 서비스가 함께 쓰는 번호와 예외. Flask를 쓰지 않는다."""


class Conflict(Exception):
    """다른 요청이 먼저 저장한 상태를 덮어쓰지 않는다. 메시지는 화면에 그대로 보여 준다."""


def next_number(db, counter, prefix):
    """한국 시간 날짜와 그날의 순번으로 번호를 만든다. counter는 날짜별 마지막 순번을 둔 테이블이다."""
    # 같은 날짜의 등록은 이 행의 잠금을 기다리므로 순번이 겹치지 않는다. 삭제한 번호도 다시 쓰지 않는다.
    day, last = db.execute(f"""
        INSERT INTO {counter}(day,last) VALUES ((CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Seoul')::date,1)
        ON CONFLICT(day) DO UPDATE SET last={counter}.last+1 RETURNING day,last
    """).fetchone()
    return f"{prefix}{day:%y%m%d}{last:04}"
