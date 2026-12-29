"""견적 발행본과 수주에 공통으로 표시하는 가격 행."""
from psycopg.rows import dict_row

from .analysis import ISSUED_PROOF


def load(db, ids):
    if not ids:
        return {}
    with db.cursor(row_factory=dict_row) as cursor:
        return {(p["quote_id"], p["revision"], p["item_id"], p["price_id"]): p
                for p in cursor.execute(f"""SELECT p.*,{ISSUED_PROOF} AS proof
                    FROM quote_revision_price p JOIN quote_revision r USING(quote_id,revision)
                    WHERE p.quote_id=ANY(%s)""", (list(ids),))}


def display(line):
    result = {k: line[k] for k in ("position", "unit", "combo_id")}
    for field in ("quantity", "price", "amount"):
        number = line[field]
        if number is not None:
            number = int(number)
            if abs(number) >= 2**53:
                number = str(number)
        result[field] = number
    return result
