"""한국 시간의 오늘과 근무일, 보고 업무일의 구간. Flask와 DB를 쓰지 않는다.

is_workday는 날짜를 받아 근무일인지 돌려주는 함수다. 회사의 달력이 따로 있으면 아래의 표 대신 넘긴다."""
from datetime import date, datetime, time, timedelta, timezone

from .documents import Invalid

KST = timezone(timedelta(hours=9), "KST")
CLOSING = time(17, tzinfo=KST)
DAY = timedelta(days=1)
LONGEST_BREAK = 31

# 관공서의 공휴일과 대체공휴일. 다음 해의 월력요항이 나오면 그해를 통째로 더한다. 표에 없는 해의 평일은 근무일인지 알 수 없다.
HOLIDAYS = {date.fromisoformat(day): name for day, name in (line.split(maxsplit=1) for line in """
2026-01-01 신정
2026-02-16 설날 연휴
2026-02-17 설날
2026-02-18 설날 연휴
2026-03-01 3·1절
2026-03-02 3·1절 대체공휴일
2026-05-01 노동절
2026-05-05 어린이날
2026-05-24 부처님오신날
2026-05-25 부처님오신날 대체공휴일
2026-06-03 지방선거일
2026-06-06 현충일
2026-07-17 제헌절
2026-08-15 광복절
2026-08-17 광복절 대체공휴일
2026-09-24 추석 연휴
2026-09-25 추석
2026-09-26 추석 연휴
2026-10-03 개천절
2026-10-05 개천절 대체공휴일
2026-10-09 한글날
2026-12-25 기독탄신일
2027-01-01 신정
2027-02-06 설날 연휴
2027-02-07 설날
2027-02-08 설날 연휴
2027-02-09 설날 대체공휴일
2027-03-01 3·1절
2027-05-01 노동절
2027-05-03 노동절 대체공휴일
2027-05-05 어린이날
2027-05-13 부처님오신날
2027-06-06 현충일
2027-07-17 제헌절
2027-07-19 제헌절 대체공휴일
2027-08-15 광복절
2027-08-16 광복절 대체공휴일
2027-09-14 추석 연휴
2027-09-15 추석
2027-09-16 추석 연휴
2027-10-03 개천절
2027-10-04 개천절 대체공휴일
2027-10-09 한글날
2027-10-11 한글날 대체공휴일
2027-12-25 기독탄신일
2027-12-27 기독탄신일 대체공휴일
""".strip().splitlines())}
YEARS = {day.year for day in HOLIDAYS}


class NoReport(Invalid):
    """날짜는 읽었지만 보고의 구간을 셈할 수 없다. 쉬는 날을 골랐으면 next가 대신 고를 다음 근무일이다."""

    def __init__(self, message, next=None):
        super().__init__(message)
        self.next = next


def now():
    return datetime.now(KST)


def is_workday(day):
    """월요일부터 금요일까지에서 공휴일을 뺀 날. 공휴일을 모르는 해의 평일은 근무일로 세지 않고 까닭을 알린다."""
    if day.weekday() >= 5:
        return False
    if day.year not in YEARS:
        raise NoReport(f"{day.year}년의 공휴일을 몰라 보고 업무일을 셈할 수 없습니다. 기간을 직접 지정해 주세요.")
    return day not in HOLIDAYS


def day_range(first, last):
    """한국 시간으로 first의 0시부터 last 다음 날 0시까지. 끝은 들지 않는다."""
    return datetime.combine(first, time(tzinfo=KST)), datetime.combine(last + DAY, time(tzinfo=KST))


def report_day(moment, is_workday=is_workday):
    """moment에 보는 보고일. 근무일이면 마감이 지나도 그날이고, 쉬는 날이면 다음 근무일이다."""
    today = moment.astimezone(KST).date()
    return today if is_workday(today) else _next_workday(today, DAY, is_workday)


def report_range(day, is_workday=is_workday):
    """보고일의 구간. 직전 근무일 17시부터 보고일 17시까지이고 끝은 들지 않는다.

    쉬는 날의 구간은 다음 근무일의 보고와 겹치므로 셈하지 않고 다음 근무일을 알린다."""
    if not is_workday(day):
        following = _next_workday(day, DAY, is_workday)
        raise NoReport(f"쉬는 날은 보고일로 고를 수 없습니다: {_day_text(day)}. 다음 근무일은 {_day_text(following)}입니다.", following)
    return datetime.combine(_next_workday(day, -DAY, is_workday), CLOSING), datetime.combine(day, CLOSING)


def _day_text(day):
    return f"{day.isoformat()}({'월화수목금토일'[day.weekday()]})"


def _next_workday(day, step, is_workday):
    for _ in range(LONGEST_BREAK):
        day += step
        if is_workday(day):
            return day
    raise NoReport("근무일을 찾지 못해 보고 업무일을 셈할 수 없습니다. 기간을 직접 지정해 주세요.")
