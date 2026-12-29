"""공급가액만 병합한 초안과 단독·조합에 같은 제품을 쓴 초안을 확인한다."""
import pytest
from alembic import command
from psycopg.types.json import Jsonb

from test_migrations import CONFIG

pytestmark = pytest.mark.common


def convert(db, migrate, rows):
    command.downgrade(CONFIG, "0037")
    db.execute("INSERT INTO customer(name) VALUES ('제어')")
    db.execute("INSERT INTO product(customer_id,code,name) VALUES (1,'P1','제어'),(1,'P2','전원')")
    original = {"head": {"terms": "기존 조건"}, "rows": rows}
    db.execute("""INSERT INTO quote(customer_id,number,stage,estimate_created,sheet)
                  VALUES (1,'E-1','작성 중',now(),%s)""", (Jsonb(original),))
    migrate()
    saved, converted = db.execute("SELECT original, converted FROM quote_price_conversion").fetchone()
    assert saved["sheet"] == original
    assert converted["sheet"]["head"] == original["head"]
    assert [line["cells"] for line in converted["sheet"]["rows"]] == [line["cells"] for line in rows]
    command.downgrade(CONFIG, "0037")
    assert db.execute("SELECT sheet FROM quote").fetchone() == (original,)
    return converted


def test_amount_only_merge_counts_each_price_once(db, migrate):
    converted = convert(db, migrate, [
        {"product": 1, "cells": {"model": "제어", "pcs": "100", "price": "10", "amount": "3000"}},
        {"product": 2, "cells": {"model": "전원", "pcs": "200", "price": "10"}, "merged": ["amount"]},
    ])
    assert [p["amount"] for p in converted["prices"]] == [1000, 2000]
    assert sum(p["amount"] for p in converted["prices"]) == 3000


def test_same_product_alone_and_in_combo_survives_conversion(db, migrate):
    rows = [
        {"product": 1, "cells": {"model": "제어", "array": "1*1", "pcs": "100", "price": "10", "amount": "1000"}},
        {"product": 1, "combo": 8, "own": "1*1", "cells": {"model": "제어", "array": "2종조합",
         "kit_size": "50*40", "pcs": "100", "kit": "100", "price": "5000", "amount": "500000"}},
        {"product": 2, "combo": 8, "own": "1*1", "cells": {"model": "전원", "pcs": "100"},
         "merged": ["array", "kit_size", "kit", "price", "amount"]},
    ]
    converted = convert(db, migrate, rows)
    assert converted["pending"]
    for entry in converted["pending"]:
        assert entry["original"] == rows[entry["position"] - 1]


def test_unsplittable_manual_total_is_not_repriced(db, migrate):
    rows = [
        {"product": 1, "cells": {"model": "제어", "pcs": "100", "price": "10", "amount": "2800"}, "manual": ["amount"]},
        {"product": 2, "cells": {"model": "전원", "pcs": "200", "price": "10"}, "merged": ["amount"]},
    ]
    converted = convert(db, migrate, rows)
    assert not converted["prices"]
    assert [r["original"] for r in converted["pending"]] == rows
