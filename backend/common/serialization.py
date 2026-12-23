"""기존 HTTP JSON 날짜 표현을 보존한다."""
from datetime import date, datetime


def json_date(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError


