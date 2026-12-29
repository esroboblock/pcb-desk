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


def mixed_units(merged_total):
    """PCS 칸이 이어져도 둘째 줄의 개별 단가는 직접 적은 20 KIT에 적용한다."""
    return [
        {"product": 1, "cells": {"model": "제어", "pcs": "100", "price": "10",
                                 "amount": "2000" if merged_total else "1000"}},
        {"product": 2, "cells": {"model": "전원", "kit": "20", "price": "50",
                                 **({} if merged_total else {"amount": "1000"})},
         "merged": ["pcs", "amount"] if merged_total else ["pcs"], "manual": ["kit"]},
    ]


def check_unit_prices(prices):
    assert [(p["quantity"], p["unit"], p["price"], p["amount"]) for p in prices] == [
        (100, "PCS", 10, 1000), (20, "KIT", 50, 1000)]
    assert sum(p["amount"] for p in prices) == 2000


@pytest.mark.parametrize("merged_total", [False, True])
def test_merged_pcs_keeps_local_kit_in_migration(db, migrate, merged_total):
    converted = convert(db, migrate, mixed_units(merged_total))
    assert not converted["pending"]
    check_unit_prices(converted["prices"])


@pytest.mark.parametrize("merged_total", [False, True])
def test_merged_pcs_keeps_local_kit_on_issue(db, quote, merged_total):
    import app
    from test_estimate import change, finish_reanalysis, save, sheet_of

    eid = app.create_estimate(db, {"customer": 1})
    rows = mixed_units(merged_total)
    rows[1]["product"] = 3
    save(db, rows, eid)
    document = sheet_of(db, eid)
    assert [r["cells"].get("amount") for r in document["rows"]] == (
        ["2000", None] if merged_total else ["1000", "1000"])
    check_unit_prices(document["prices"])
    finish_reanalysis(db, eid)
    change(db, "complete", eid)
    issued, = db.execute("SELECT sheet FROM quote_revision WHERE quote_id=%s AND revision=1", (eid,)).fetchone()
    assert issued["rows"] == document["rows"]
    check_unit_prices(issued["prices"])


def test_merged_pcs_wrong_unit_stops_conversion(db, migrate, monkeypatch):
    """양식 금액이 그대로여도 다른 수량으로 저장했다면 이관을 중단한다."""
    from migrations import quote_prices_0038

    sync = quote_prices_0038.sync

    def inherited_unit(conn, qid, document, **options):
        sync(conn, qid, document, **options)
        document["prices"][1].update(unit="PCS", quantity=100)
        conn.execute("UPDATE quote_price SET unit='PCS',quantity=100 WHERE position=2")

    monkeypatch.setattr(quote_prices_0038, "sync", inherited_unit)
    with pytest.raises(RuntimeError, match="수량 단위"):
        convert(db, migrate, mixed_units(False))
    assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("0037",)


def test_unknown_pcs_stays_pending_without_kit_fallback(db, migrate):
    row = {"product": 1, "manual": ["kit"], "cells": {"model": "제어", "pcs": "미정", "kit": "20", "price": "50"}}
    converted = convert(db, migrate, [row])
    price, = converted["prices"]
    assert (price["unit"], price["quantity"], price["amount"]) == ("PCS", None, None)
    assert [entry["original"] for entry in converted["pending"]] == [row]
