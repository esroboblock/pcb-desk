"""0038 가격 이관의 소유권, 원본 보존, 복구."""
import pytest
from alembic import command
from psycopg import errors
from psycopg.types.json import Jsonb

from test_migrations import CONFIG, read, shape, version

pytestmark = pytest.mark.common


def test_price_belongs_to_one_target_in_its_quote(db, quote):
    db.execute("INSERT INTO mail(title) VALUES ('두 번째')")
    db.execute("INSERT INTO quote(mid,customer_id,number) VALUES (2,1,'E-2')")
    db.execute("INSERT INTO quote_combo(quote_id) VALUES (1),(2)")
    statement = "INSERT INTO quote_price(quote_id,item_id,combo_id,position) VALUES (2,%s,%s,0)"
    for item, combo, error in [(None, None, errors.CheckViolation), (1, 2, errors.CheckViolation),
                               (1, None, errors.ForeignKeyViolation), (None, 1, errors.ForeignKeyViolation)]:
        with pytest.raises(error):
            db.execute(statement, (item, combo))
    db.execute(statement, (None, 2))
    assert db.execute("SELECT quantity,unit,price,amount FROM quote_price").fetchone() == (None,) * 4
    assert db.execute("SELECT count(*) FROM quote_price WHERE quote_id=1").fetchone() == (0,)


def test_unregistered_items_and_removed_specs(db, quote):
    db.execute("INSERT INTO quote_item(quote_id,spec) SELECT quote_id,spec FROM quote_item WHERE id=1")
    db.execute("INSERT INTO quote_item(quote_id,spec) SELECT quote_id,spec FROM quote_item WHERE id=1")
    db.execute("UPDATE quote_item SET sales_removed=true WHERE id=1")
    db.execute("INSERT INTO quote_item(quote_id,product_id,spec) SELECT quote_id,product_id,spec FROM quote_item WHERE id=1")
    with pytest.raises(errors.UniqueViolation):
        db.execute("UPDATE quote_item SET sales_removed=false WHERE id=1")
    current = version(db)
    with pytest.raises(RuntimeError):
        command.downgrade(CONFIG, "0037")
    assert version(db) == current


def test_only_saved_drafts_migrate(db, migrate):
    new = shape(db)
    command.downgrade(CONFIG, "0037")
    db.execute("INSERT INTO customer(name) VALUES ('제어')")
    document = {"head": {}, "rows": [{"cells": {"model": "직접 입력", "pcs": "100", "price": "120", "amount": "12000"}}]}
    db.execute("""INSERT INTO quote(customer_id,number,stage,estimate_created,sheet,drafting)
                  SELECT 1,'E-'||n,CASE WHEN n=3 THEN '발행 완료' ELSE '작성 중' END,
                         now(),%s,n<>3 FROM generate_series(1,3) n""", (Jsonb(document),))
    db.execute("""INSERT INTO quote_revision(quote_id,revision,sheet)
                  SELECT id,1,sheet FROM quote WHERE id IN (2,3)""")
    before = read(db, ["quote", "quote_item", "quote_combo", "quote_revision"])
    migrate()
    assert shape(db) == new
    assert db.execute("""SELECT p.quote_id,i.product_id,p.quantity,p.unit,p.price,p.amount FROM quote_price p
                         JOIN quote_item i ON i.id=p.item_id ORDER BY p.quote_id""").fetchall() == [
        (1, None, 100, "PCS", 120, 12000), (2, None, 100, "PCS", 120, 12000)]
    assert db.execute("SELECT sheet FROM quote WHERE id=3").fetchone() == (document,)
    assert read(db, ["quote_revision"]) == {"quote_revision": [dict(row, publication=None) for row in before["quote_revision"]]}
    command.downgrade(CONFIG, "0037")
    assert read(db, before) == before


@pytest.mark.parametrize("mode", ["조합 공통", "조합 개별", "비조합 병합", "수량별"])
def test_legacy_values_and_target_identity(db, migrate, mode):
    command.downgrade(CONFIG, "0037")
    db.execute("INSERT INTO customer(name) VALUES ('제어')")
    db.execute("INSERT INTO product(customer_id,code,name) VALUES (1,'P1','제어'),(1,'P2','전원')")
    rows = [
        {"product": 1, "cells": {"model": "제어", "pcs": "100", "kit": "100", "price": "5,000", "amount": "500000"}},
        {"product": 2, "cells": {"model": "전원", "pcs": "100", "kit": "100", "price": "2,000", "amount": "200000"}},
    ]
    if mode.startswith("조합"):
        rows[0].update(combo=8, own="1*1")
        rows[0]["cells"].update(array="2종조합", kit_size="50*40")
        rows[1].update(combo=8, own="1*1", merged=["array", "kit_size", "kit"])
        rows[1]["cells"].pop("kit")
    if mode in ("조합 공통", "비조합 병합"):
        rows[1].setdefault("merged", []).extend(["price", "amount"])
        del rows[1]["cells"]["price"], rows[1]["cells"]["amount"]
    if mode == "수량별":
        rows[1].update(product=1, cells={"model": "제어", "pcs": "500", "price": "2000", "amount": "1000000"})
        rows.append({"product": 1, "cells": {"model": "제어", "pcs": "1000", "price": "1500", "amount": "1500000"}})
    rows.append({"fee": True, "cells": {"model": "별도 비용", "amount": "1000"}})
    db.execute("""INSERT INTO quote(customer_id,number,stage,estimate_created,sheet)
                  VALUES (1,'E-1','작성 중',now(),%s)""", (Jsonb({"head": {"terms": "기존 조건"}, "rows": rows}),))
    migrate()
    updated, = db.execute("SELECT sheet FROM quote").fetchone()
    assert updated["head"] == {"terms": "기존 조건"}
    assert [r["cells"] for r in updated["rows"]] == [r["cells"] for r in rows]
    prices = db.execute("SELECT item_id,combo_id,unit,quantity,price,amount FROM quote_price ORDER BY position").fetchall()
    pending = db.execute("SELECT original FROM quote_price_review ORDER BY position").fetchall()
    if mode == "비조합 병합":
        assert not prices and pending == [(rows[0],), (rows[1],)]
        assert db.execute("SELECT count(*) FROM quote_combo").fetchone() == (0,)
    elif mode == "조합 공통":
        assert not pending and prices == [(None, 1, "KIT", 100, 5000, 500000)]
        assert db.execute("SELECT combo_id FROM quote_item ORDER BY id").fetchall() == [(1,), (1,)]
    elif mode == "조합 개별":
        assert not pending and prices == [(1, None, "PCS", 100, 5000, 500000), (2, None, "PCS", 100, 2000, 200000)]
    else:
        assert not pending and prices == [(1, None, "PCS", 100, 5000, 500000), (1, None, "PCS", 500, 2000, 1000000),
                                          (1, None, "PCS", 1000, 1500, 1500000)]
    if prices:
        assert sum(p[-1] for p in prices) == sum(int(r["cells"].get("amount", 0)) for r in rows if not r.get("fee"))
    command.downgrade(CONFIG, "0037")
    assert db.execute("SELECT sheet->'rows' FROM quote").fetchone() == (rows,)


def test_mismatch_rolls_back_and_later_edits_are_safe(db, migrate, monkeypatch):
    from migrations import quote_prices_0038

    command.downgrade(CONFIG, "0037")
    db.execute("INSERT INTO customer(name) VALUES ('제어')")
    draft = {"rows": [{"cells": {"model": "제어", "pcs": "100", "price": "2500", "amount": "250000"}}]}
    db.execute("""INSERT INTO quote(customer_id,number,stage,sheet)
                  VALUES (1,'E-1','작성 중',%s)""", (Jsonb(draft),))
    original = read(db, ["quote", "quote_item"])
    sync = quote_prices_0038.sync

    def wrong_total(conn, qid, document, **options):
        sync(conn, qid, document, **options)
        document["prices"][0]["amount"] = 1
        conn.execute("UPDATE quote_price SET amount=1")

    with monkeypatch.context() as patch:
        patch.setattr(quote_prices_0038, "sync", wrong_total)
        with pytest.raises(RuntimeError, match="amount"):
            migrate()
    assert version(db) == ["0037"] and read(db, original) == original
    migrate()
    current = version(db)
    db.execute("UPDATE quote SET version=version+1,sheet=sheet||'{\"memo\":\"이관 후 변경\"}'")
    with pytest.raises(RuntimeError, match="이관 후"):
        command.downgrade(CONFIG, "0037")
    assert version(db) == current
    assert db.execute("SELECT sheet->>'memo' FROM quote").fetchone() == ("이관 후 변경",)
