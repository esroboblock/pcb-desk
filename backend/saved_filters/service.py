"""조회 조건에 이름을 붙여 저장하는 개인 필터. Flask를 쓰지 않고, 연결과 트랜잭션, 소유자는 호출자가 정한다.

조건의 모양과 확인은 조회하는 업무가 맡는다. 다른 업무의 목록에서도 쓰려면 TARGETS에 한 줄을 더한다."""
import json
from urllib.parse import urlencode

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from backend.common.documents import Conflict, Invalid
from backend.common.names import read_name
from backend.mail import search

MAX_NAME = 30


def _mail(db, data):
    conditions = search.read_conditions(data)
    search.check_tags(db, conditions)
    return conditions


def _mail_address(conditions):
    given = search.to_address(conditions)
    return f"{given.pop('box')}?{urlencode(given)}"


# 조회 대상마다 조건을 확인하고 정리해 돌려주는 함수와, 그 조건으로 보는 화면의 주소를 만드는 함수.
# 앞의 함수는 조건을 읽을 수 없으면 까닭과 함께 Invalid를 낸다.
TARGETS = {"mail": (_mail, _mail_address)}


def list_filters(db, owner, target):
    """소유자의 필터를 이름순으로 돌려준다. address는 그 조건으로 보는 화면의 주소다.

    조건을 읽을 수 없는 필터는 conditions와 address 대신 까닭(problem)을 싣고 나머지는 그대로 보인다."""
    _, address = TARGETS[target]
    with db.cursor(row_factory=dict_row) as cursor:
        filters = cursor.execute("SELECT id,name,version,conditions FROM saved_filter WHERE owner_id=%s AND target_kind=%s ORDER BY name,id",
                                 (owner, target)).fetchall()
    for saved in filters:
        # jsonb는 항목의 차례를 지키지 않는다. 다시 정리해야 화면이 지금 조건과 그대로 견줄 수 있다.
        try:
            saved["conditions"] = _read(db, target, saved["conditions"])
            saved["address"] = address(saved["conditions"])
        except Invalid as error:
            del saved["conditions"]
            saved["problem"] = str(error)
    return filters


def _read(db, target, data):
    """저장하거나 열 수 있는 조건. 메일함뿐인 조건은 전체 조회가 되므로 두 때 모두 거절한다. 쉬는 날을 고른 보고일은 달력이 바뀔 수 있으므로 여기서 막지 않고 조회할 때 알린다."""
    conditions = TARGETS[target][0](db, data)
    if not conditions.keys() - {"direction"}:
        raise Invalid("조건을 하나 이상 골라 주세요.")
    return conditions


def change_filter(db, data, *, owner):
    """필터를 추가하거나(add) 이름을 고치거나(rename) 조건을 바꾸거나(update) 삭제한다(delete). 저장한 필터의 '번호-버전'을 돌려준다.

    소유자의 필터만, 화면이 읽은 버전일 때만 바꾼다. 남의 필터와 없는 필터는 구분하지 않고 같은 말로 알린다.
    같은 소유자의 같은 대상에 이름이 같은 필터가 있으면 UniqueViolation이다."""
    action = data["action"]
    if action == "add":
        target = data["target"]
        if target not in TARGETS:
            raise ValueError
        name, conditions = read_name(data["name"], MAX_NAME, "필터"), _read(db, target, data["conditions"])
        with db.cursor(row_factory=dict_row) as cursor:
            added = cursor.execute("INSERT INTO saved_filter(owner_id,target_kind,name,conditions) VALUES (%s,%s,%s,%s) RETURNING id",
                                   (owner, target, name, Jsonb(conditions))).fetchone()
        return f"{added['id']}-1"
    number, version = data["filter"], data["version"]
    if type(number) is not int or type(version) is not int or action not in ("rename", "update", "delete"):
        raise ValueError
    with db.cursor(row_factory=dict_row) as cursor:
        current = cursor.execute("SELECT target_kind,name,conditions,version FROM saved_filter WHERE id=%s AND owner_id=%s FOR UPDATE",
                                 (number, owner)).fetchone()
        if not current:
            raise Conflict("없는 저장 필터입니다. 이미 삭제했을 수 있습니다.", missing=True)
        if current["version"] != version:
            raise Conflict("다른 화면에서 먼저 바꾼 필터입니다. 최신 필터를 다시 열어 주세요.", stale=True)
        if action == "delete":
            cursor.execute("DELETE FROM saved_filter WHERE id=%s", (number,))
            return None
        name, conditions = current["name"], current["conditions"]
        if action == "rename":
            name = read_name(data["name"], MAX_NAME, "필터")
        else:
            conditions = _read(db, current["target_kind"], data["conditions"])
        # 파이썬에서는 1과 True가 같으므로 저장할 글로 견준다.
        if (name, _text(conditions)) == (current["name"], _text(current["conditions"])):
            return f"{number}-{version}"
        cursor.execute("UPDATE saved_filter SET name=%s,conditions=%s,version=version+1 WHERE id=%s", (name, Jsonb(conditions), number))
    return f"{number}-{version + 1}"


def _text(conditions):
    return json.dumps(conditions, sort_keys=True)
