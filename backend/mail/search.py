"""직원 메일함의 조회 조건과 조회. 화면, 주소, 저장한 조건이 모두 이 규칙을 쓴다. Flask를 쓰지 않는다.

조건은 아래 모양의 dict다. direction만 꼭 있어야 하고, 없는 조건으로는 결과를 제한하지 않는다. 서로 다른 조건은 모두 맞아야 한다.
    {"direction": "received" | "sent" | "both", "words": "찾는 말", "address": "buyer@example.test", "registered": True | False,
     "tags": {"all": [1, 4], "exclude": [3]} | {"any": [1, 4]} | {"none": True},
     "period": {"kind": "today" | "report"} | {"kind": "report", "day": "2026-12-28"} | {"from": "2026-12-01", "to": "2026-12-28"},
     "receipt": "direct" | "cc", "replied": True | False}
"""
import re
import unicodedata
from datetime import date

from psycopg.rows import tuple_row

from backend.common import workdays
from backend.common.documents import Invalid
from mail_store import WORKS

LABELS = {"direction": "메일함", "words": "찾는 말", "address": "주소", "registered": "등록 여부", "tags": "태그", "period": "기간",
          "receipt": "수신 구분", "replied": "회신 여부"}
CHOICES = {"direction": ("received", "sent", "both"), "registered": (True, False), "receipt": ("direct", "cc"), "replied": (True, False)}
RECEIVED_ONLY = ("receipt", "replied")
# 주소에서 고르는 값. 주소의 이름마다 조건의 이름과 값을 적는다.
ADDRESS = {
    "box": ("direction", {"mail": "received", "sent": "sent", "all": "both"}),
    "state": ("registered", {"미등록": False, "등록 완료": True}),
    "receipt": ("receipt", {"direct": "direct", "cc": "cc"}),
    "replied": ("replied", {"yes": True, "no": False}),
}
PERIOD = {"period": "kind", "day": "day", "from": "from", "to": "to"}
ADDRESS_NAMES = (*ADDRESS, "q", "addr", "tags", "match", "without", "untagged", *PERIOD)


def _unreadable(label, value=""):
    return Invalid(f"{label} 조건을 읽을 수 없습니다" + (f": {str(value)[:30]}" if value != "" else "."))


def _tag_numbers(text):
    if not re.fullmatch(r"[0-9]{1,18}(,[0-9]{1,18})*", text):
        raise _unreadable("태그", text)
    return [int(tag) for tag in text.split(",")]


def from_address(pairs):
    """주소의 (이름, 값)들을 조건의 모양으로 바꾼다. 읽을 수 없는 것은 빼지 않고 거절한다. 함께 쓸 수 있는지는 read_conditions가 본다."""
    given = {}
    for name, value in pairs:
        if name not in ADDRESS_NAMES:
            raise Invalid(f"알 수 없는 조회 조건입니다: {name[:30]}")
        if name in given:
            raise Invalid(f"같은 조회 조건이 두 번 들어 있습니다: {name}")
        given[name] = value
    data, tags, period = {}, {}, {}
    for name, (field, values) in ADDRESS.items():
        if name in given:
            if given[name] not in values:
                raise _unreadable(LABELS[field], given[name])
            data[field] = values[given[name]]
    if "q" in given:
        data["words"] = given["q"]
    if "addr" in given:
        data["address"] = given["addr"]
    if "match" in given and (given["match"] != "any" or "tags" not in given):
        raise _unreadable("태그", f"match={given['match']}")
    if "tags" in given:
        tags["any" if "match" in given else "all"] = _tag_numbers(given["tags"])
    if "without" in given:
        tags["exclude"] = _tag_numbers(given["without"])
    if "untagged" in given:
        if given["untagged"] != "1":
            raise _unreadable("태그", f"untagged={given['untagged']}")
        tags["none"] = True
    for name, field in PERIOD.items():
        if name in given:
            period[field] = given[name]
    return {**data, **({"tags": tags} if tags else {}), **({"period": period} if period else {})}


def to_address(conditions):
    """from_address를 거꾸로 해, 확인을 마친 조건을 주소의 이름과 값으로 바꾼다. 조건을 더하면 두 함수를 함께 고친다."""
    given, tags, period = {}, conditions.get("tags", {}), conditions.get("period", {})
    for name, (field, values) in ADDRESS.items():
        if field in conditions:
            given[name] = next(text for text, value in values.items() if value == conditions[field])
    if "words" in conditions:
        given["q"] = conditions["words"]
    if "address" in conditions:
        given["addr"] = conditions["address"]
    for name, chosen in (("tags", tags.get("all") or tags.get("any")), ("without", tags.get("exclude"))):
        if chosen:
            given[name] = ",".join(map(str, chosen))
    if "any" in tags:
        given["match"] = "any"
    if "none" in tags:
        given["untagged"] = "1"
    for name, field in PERIOD.items():
        if field in period:
            given[name] = period[field]
    return given


def read_conditions(data):
    """조건을 확인하고 정리해 돌려준다. 모르는 항목이나 값, 함께 쓸 수 없는 조건은 까닭과 함께 거절한다. 태그가 있는지는 check_tags가 본다."""
    if type(data) is not dict:
        raise Invalid("조회 조건을 읽을 수 없습니다.")
    for name in data:
        if name not in LABELS:
            raise Invalid(f"알 수 없는 조회 조건입니다: {str(name)[:30]}")
    for name, values in CHOICES.items():
        # 1은 True와 같으므로 형식까지 본다.
        if name in data or name == "direction":
            value = data.get(name)
            if type(value) is not type(values[0]) or value not in values:
                raise _unreadable(LABELS[name], value or "")
    if data["direction"] != "received":
        for name in RECEIVED_ONLY:
            if name in data:
                raise Invalid(f"받은 메일에서만 고를 수 있는 조건입니다: {LABELS[name]}")
    read = {"words": _read_words, "address": _read_address, "tags": _read_tags, "period": _read_period}
    conditions = {name: read.get(name, lambda value: value)(data[name]) for name in LABELS if name in data}
    # 빈칸만 있는 찾는 말은 적지 않은 것과 같다.
    return {name: value for name, value in conditions.items() if value != ""}


def _read_words(words):
    if type(words) is not str:
        raise _unreadable("찾는 말")
    try:
        words.encode()
    except UnicodeEncodeError:
        raise _unreadable("찾는 말") from None
    if "\0" in words:
        raise _unreadable("찾는 말")
    return words if words.strip() else ""


def _read_address(address):
    """대소문자를 가리지 않는 주소 전체다. 비었거나 주소가 될 수 없는 값은 조건을 빼지 않고 거절한다.

    @가 하나이고 앞뒤에 글자가 있으면 받는다. 화면은 같은 규칙(view.js의 searchable)으로 링크를 만든다.
    """
    address = address.strip().lower() if type(address) is str else ""
    if len(address) > 254 or address.count("@") != 1 or not all(address.split("@")) or any(c.isspace() or not c.isprintable() for c in address):
        raise _unreadable("주소")
    return address


def _read_tags(tags):
    if type(tags) is not dict or not tags or tags.keys() - {"all", "any", "exclude", "none"}:
        raise _unreadable("태그")
    if "none" in tags:
        if tags["none"] is not True:
            raise _unreadable("태그")
        if len(tags) > 1:
            raise Invalid("'태그 없음'은 다른 태그 조건과 함께 쓸 수 없습니다.")
        return {"none": True}
    if "all" in tags and "any" in tags:
        raise Invalid("'모두 포함'과 '하나 이상 포함'은 함께 쓸 수 없습니다.")
    for chosen in tags.values():
        if type(chosen) is not list or not chosen or any(type(tag) is not int for tag in chosen):
            raise _unreadable("태그")
    if {*tags.get("all", []), *tags.get("any", [])} & {*tags.get("exclude", [])}:
        raise Invalid("같은 태그를 포함하면서 제외할 수 없습니다.")
    return {name: sorted(set(tags[name])) for name in ("all", "any", "exclude") if name in tags}


def _read_period(period):
    if type(period) is not dict:
        raise _unreadable("기간")
    if period.keys() == {"kind", "day"} and period["kind"] == "report":
        return {"kind": "report", "day": _read_day(period["day"]).isoformat()}
    if "kind" in period:
        if period not in ({"kind": "today"}, {"kind": "report"}):
            raise _unreadable("기간") if len(period) > 1 else _unreadable("기간", period["kind"])
        return dict(period)
    if "day" in period:
        raise _unreadable("보고일", period["day"])
    if period.keys() != {"from", "to"}:
        raise Invalid("기간은 시작일과 종료일을 모두 적어 주세요.")
    first, last = _read_day(period["from"]), _read_day(period["to"])
    if first > last:
        raise Invalid("기간의 시작일이 종료일보다 늦습니다.")
    return {"from": first.isoformat(), "to": last.isoformat()}


def _read_day(text):
    try:
        # 날짜 칸에 해를 다 적기 전의 0202년 같은 값도 걸러진다.
        if type(text) is str and re.fullmatch(r"(19|2[0-9])[0-9]{2}-[0-9]{2}-[0-9]{2}", text):
            return date.fromisoformat(text)
    except ValueError:
        pass
    raise Invalid(f"없는 날짜입니다: {str(text)[:30]}")


def check_tags(db, conditions):
    """고른 태그가 모두 있는지 본다. 사용하지 않는 태그도 고를 수 있다."""
    chosen = {tag for name, tags in conditions.get("tags", {}).items() if name != "none" for tag in tags}
    if chosen:
        with db.cursor(row_factory=tuple_row) as cursor:
            if chosen - {tag for tag, in cursor.execute("SELECT id FROM tag")}:
                raise Invalid("없는 태그가 들어 있습니다.")


def period_range(period, now, is_workday=workdays.is_workday):
    """기간 조건이 now에 뜻하는 (시작, 끝). 끝은 들지 않는다. 조건이 없으면 None이다. 고른 보고일의 구간은 언제 셈해도 같다."""
    if not period:
        return None
    if period.get("kind") == "report":
        day = date.fromisoformat(period["day"]) if "day" in period else workdays.report_day(now, is_workday)
        return workdays.report_range(day, is_workday)
    today = now.astimezone(workdays.KST).date()
    return workdays.day_range(today, today) if "kind" in period else workdays.day_range(*map(date.fromisoformat, (period["from"], period["to"])))


# 우리 주소가 참조에만 있으면 참조로 받은 것이다. 참조 칸이 없던 옛 메일과 숨은 참조로 온 메일은 직접 받은 것으로 본다.
_OURS = "EXISTS(SELECT 1 FROM unnest(m.{}) address WHERE lower(address)=ANY(%(addresses)s::text[] || lower(x.account)))"
_CC = f"({_OURS.format('cc')} AND NOT {_OURS.format('recipients')})"
# 보낸 사람, 받는 사람, 참조 가운데 하나와 주소 전체가 같아야 한다.
_ADDRESS = "(lower(m.sender_address COLLATE pg_c_utf8)=%(address)s OR EXISTS(SELECT 1 FROM unnest(m.recipients || m.cc) one WHERE lower(one COLLATE pg_c_utf8)=%(address)s))"
_REPLIED = "EXISTS(SELECT 1 FROM mail r JOIN mailbox_entry a ON a.mid=r.id AND a.mailbox='staff' AND a.sent WHERE r.reply_to=m.id)"
_TAGS = "ARRAY(SELECT tag_id FROM mail_tag WHERE mail_id=m.id)"
# 화면의 mailTexts와 같은 칸에 태그의 이름을 더한다. 화면의 hasWords와 같이 자모를 합치고 대소문자를 가리지 않는다.
# n.names는 이어진 업무의 고객사다. 자모를 합치는 것이 가장 느리고 거의 모든 글은 이미 합쳐져 있어 필요할 때만 한다. OFFSET 0은 글을 한 번만 만들게 한다.
_WORDS = r"""(SELECT lower(CASE WHEN text IS NFC NORMALIZED THEN text ELSE normalize(text,NFC) END COLLATE pg_c_utf8) LIKE ALL(%(words)s::text[])
              FROM (SELECT concat_ws(E'\n',m.sender,m.sender_address,s.name,n.names,m.title,m.body,array_to_string(m.recipients,E'\n'),
                           (SELECT string_agg('#' || tag.name,E'\n') FROM mail_tag JOIN tag ON tag.id=tag_id WHERE mail_id=m.id)) AS text OFFSET 0) t)"""


def search(db, conditions, *, addresses, now, is_workday=workdays.is_workday):
    """직원 메일함에서 조건에 맞는 메일 모두의 번호를 목록의 차례(새 메일부터)로 돌려준다. 쪽은 받는 쪽에서 나눈다.

    addresses는 우리 메일 주소, now는 시간대가 있는 지금이다. counts는 등록 여부만 빼고 나머지 조건에 맞는 메일의 수,
    period는 기간 조건의 실제 구간(끝은 들지 않음), undated는 시각을 몰라 기간 조건에서 빠진 메일의 수다."""
    conditions = read_conditions(conditions)
    check_tags(db, conditions)
    tags = conditions.get("tags", {})
    # 함께 찾을 때도 보낸 메일은 발신 시각, 받은 메일은 수신 시각으로 본다.
    at = "(CASE WHEN b.sent THEN m.sent_at ELSE m.received_at END)"
    where, values = ["b.mailbox='staff'"], {"addresses": [address.lower() for address in addresses if address], **tags}
    if conditions["direction"] != "both":
        where.append("b.sent" if conditions["direction"] == "sent" else "NOT b.sent")
    if "address" in conditions:
        where.append(_ADDRESS)
        values["address"] = conditions["address"]
    if "words" in conditions:
        where.append(_WORDS)
        words = unicodedata.normalize("NFC", conditions["words"]).lower().split()
        values["words"] = ["%" + re.sub(r"([\\%_])", r"\\\1", word) + "%" for word in words]
    for name, rule in (("all", "{} @> %(all)s::bigint[]"), ("any", "{} && %(any)s::bigint[]"), ("exclude", "NOT {} && %(exclude)s::bigint[]"), ("none", "{}='{{}}'")):
        if name in tags:
            where.append(rule.format(_TAGS))
    if "receipt" in conditions:
        where.append(_CC if conditions["receipt"] == "cc" else f"NOT {_CC}")
    if "replied" in conditions:
        where.append(_REPLIED if conditions["replied"] else f"NOT {_REPLIED}")
    period = period_range(conditions.get("period"), now, is_workday)
    if period:
        values["start"], values["end"] = period
        where.append(f"({at} IS NULL OR {at}>=%(start)s AND {at}<%(end)s)")
    with db.cursor(row_factory=tuple_row) as cursor:
        rows = cursor.execute(f"""
            SELECT m.id,m.id IN (SELECT mid FROM {WORKS} w),{at} IS NOT NULL
            FROM mailbox_entry b JOIN mail m ON m.id=b.mid LEFT JOIN external_mail x ON x.mid=m.id
            LEFT JOIN customer s ON s.id=m.sender_company_id
            LEFT JOIN (SELECT mid,string_agg(concat_ws(E'\n',w.company,k.name),E'\n') AS names FROM {WORKS} w JOIN customer k ON k.id=customer_id GROUP BY mid) n ON n.mid=m.id
            WHERE {' AND '.join(where)} ORDER BY m.id DESC
        """, values).fetchall()
    found = [(mid, registered) for mid, registered, dated in rows if dated or not period]
    wanted = conditions.get("registered")
    return {
        "ids": [mid for mid, registered in found if wanted in (None, registered)],
        "counts": {"미등록": sum(not registered for _, registered in found), "등록 완료": sum(registered for _, registered in found)},
        "period": period and {"from": period[0].isoformat(), "to": period[1].isoformat()},
        "undated": sum(not dated and wanted in (None, registered) for _, registered, dated in rows) if period else 0,
        "conditions": conditions,
    }
