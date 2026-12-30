"""견적과 수주에 적힌 거래처(party). 고객사명, 담당자명, 이메일, 전화이고 주소록을 고쳐도 바뀌지 않는다. 문서는 호출자가 잠근다."""
import re

from psycopg.types.json import Jsonb

from backend.common.documents import MAX_TEXT, Invalid, read_text

from . import service

PERSON = ("person", "email", "phone")


def carry(db, customer, written):
    """앞 업무로 만드는 새 견적의 거래처. 고객사명은 지금 이름이고 담당자는 앞 업무에 적힌 것(written)이다."""
    return {**service.party(db, customer), **{name: written[name] for name in PERSON}}


def choose(db, kind, key, customer, contact):
    """문서(quote, sales_order)의 담당자를 바꾸고 그 담당자의 지금 값으로 다시 적는다. 고객사명은 접수할 때의 값 그대로다."""
    chosen = service.party(db, customer, contact)
    db.execute(f"UPDATE {kind} SET contact_id=%s,party=party||%s,version=version+1 WHERE id=%s",
               (contact, Jsonb({name: chosen[name] for name in PERSON}), key))


def correct(db, kind, key, data, *, record=None):
    """이 문서에 적힌 담당자명, 이메일, 전화만 바로잡는다. 비울 수 있다. 주소록과 다른 업무, 발행본은 그대로다."""
    values = {"person": read_text(data["person"], MAX_TEXT, "담당자 이름은"), "email": read_text(data["email"], MAX_TEXT, "메일 주소는"),
              "phone": read_text(data["phone"], service.MAX_PHONE, "전화번호는")}
    if values["email"] and not re.fullmatch(r"[^\s@]+@[^\s@]+", values["email"]):
        raise Invalid("메일 주소를 확인해 주세요.")
    changed = db.execute(f"UPDATE {kind} SET party=party||%(new)s,version=version+1 WHERE id=%(id)s AND NOT party@>%(new)s RETURNING id",
                         {"new": Jsonb(values), "id": key}).fetchone()
    if changed and record is not None:
        record(db, kind, key, "party")
