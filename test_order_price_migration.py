"""0040 기존 수주와 실제 발행된 견적 가격의 대응."""
import pytest
from alembic import command
from psycopg import errors
from psycopg.types.json import Jsonb

from test_migrations import CONFIG, read, version

pytestmark = pytest.mark.common


def test_only_matching_issued_tier(db, migrate):
    command.downgrade(CONFIG, "0039")
    db.execute("INSERT INTO customer(name) VALUES ('제어')")
    db.execute("INSERT INTO product(customer_id,code,name) VALUES (1,'P1','제어')")
    db.execute("INSERT INTO quote(customer_id,number,stage,estimate_created) VALUES (1,'E1','발행 완료',now())")
    spec = {"name": "제어", "thickness": 1.6, "array_none": False}
    doc = {"rows": [{"quote_item": 21, "price_id": n, "product": 1, "spec": spec,
                     "cells": {"model": "제어", "pcs": str(qty)}} for n, qty in enumerate([100, 500, 1000], 1)],
           "prices": [dict(id=n, item_id=21, combo_id=None, quantity=qty, unit="PCS",
                           price=10, amount=10*qty, position=n) for n, qty in enumerate([100, 500, 1000], 1)]}
    db.execute("INSERT INTO quote_revision(quote_id,revision,sheet) VALUES(1,1,%s)", (Jsonb(doc),))
    db.execute("INSERT INTO sales_order(customer_id,number) VALUES (1,'S-1')")
    db.execute("""INSERT INTO order_model(order_id,type,product_id,spec,quantity,estimate_id,revision)
                  VALUES (1,'반복',1,%s,500,1,1),(1,'반복',1,%s,200,1,1)""", (Jsonb(spec), Jsonb(spec)))
    original = read(db, ["order_model", "quote_revision"])
    migrate()
    assert db.execute("SELECT quote_item_id,price_id FROM order_model ORDER BY id").fetchall() == [(21, 2), (None, None)]
    assert db.execute("SELECT model_id FROM order_price_review").fetchall() == [(2,)]
    for revision in original["quote_revision"]:
        revision["publication"] = None
    assert read(db, ["quote_revision"])["quote_revision"] == original["quote_revision"]
    command.downgrade(CONFIG, "0039")
    for revision in original["quote_revision"]:
        del revision["publication"]
    assert read(db, original) == original


def prepare_legacy(db):
    command.downgrade(CONFIG, "0039")
    db.execute("INSERT INTO customer(name) VALUES ('전원')")
    db.execute("INSERT INTO product(customer_id,code,name) VALUES (1,'A','회로'),(1,'B','전원')")
    db.execute("INSERT INTO quote(customer_id,number,stage,estimate_created) VALUES (1,'E1','발행 완료',now())")
    db.execute("INSERT INTO sales_order(customer_id,number) VALUES (1,'S-1')")


def old_line(db, pid, spec, qty=100, revision=1):
    db.execute("""INSERT INTO order_model(order_id,type,product_id,spec,quantity,estimate_id,revision)
                  VALUES (1,'반복',%s,%s,%s,1,%s)""", (pid, Jsonb(spec), qty, revision))


def test_ambiguous_tier_and_legacy_paper_keep_original_revision(db, migrate):
    prepare_legacy(db)
    spec = {"name": "회로", "layers": 4, "array_none": False}
    published = {"rows": [{"quote_item": 11, "price_id": pid, "product": 1, "spec": spec,
                           "cells": {"model": "회로", "pcs": "100"}} for pid in (1, 2)],
                 "prices": [dict(id=n, item_id=11, combo_id=None, quantity=100, unit="PCS",
                                 price=50*n, amount=5000*n, position=n) for n in (1, 2)]}
    old = {"rows": [{"cells": {"model": "회로", "pcs": "100", "price": "50"}, "product": 1}]}
    db.execute("INSERT INTO quote_revision(quote_id,revision,sheet) VALUES (1,1,%s),(1,2,%s)", (Jsonb(published), Jsonb(old)))
    old_line(db, 1, spec)
    old_line(db, 1, spec, revision=2)
    old_line(db, 1, spec, revision=None)
    db.execute("""INSERT INTO order_model(order_id,type,product_id,spec,quantity)
                  VALUES (1,'반복',1,%s,100)""", (Jsonb(spec),))
    migrate()
    assert db.execute("SELECT estimate_id,revision,price_id FROM order_model ORDER BY id").fetchall() == [
        (1, 1, None), (1, 2, None), (1, None, None), (None, None, None)]
    assert db.execute("SELECT model_id FROM order_price_review ORDER BY 1").fetchall() == [(1,), (2,), (3,)]
    assert db.execute("SELECT sheet FROM quote_revision ORDER BY revision").fetchall() == [(published,), (old,)]


@pytest.mark.parametrize("missing", ["없음", "구성", "크기", "수량", "사양"])
def test_combo_needs_every_kit_member(db, migrate, missing):
    prepare_legacy(db)
    parts = [{"name": "회로", "layers": 4}, {"name": "전원", "layers": 2}]
    doc = {"rows": [{"quote_item": 20+n, "product": n, "price_id": 5, "spec": spec, "combo_id": 9,
                     "combo": 1, "own": f"{n}*1", "cells": {"model": spec["name"]}} for n, spec in enumerate(parts, 1)],
           "prices": [dict(id=5, item_id=None, combo_id=9, quantity=50, unit="KIT", price=5000, amount=250000, position=1)],
           "combos": [dict(id=9, items=[21,22], kit_width=80, kit_height=60)]}
    db.execute("INSERT INTO quote_revision(quote_id,revision,sheet) VALUES (1,1,%s)", (Jsonb(doc),))
    for n, spec in enumerate(parts, 1):
        if n == 2 and missing == "구성":
            continue
        detail = dict(spec, array_none=False, array_cols=n, array_rows=1, kit_width=80, kit_height=60)
        if n == 2 and missing == "크기":
            detail.update(kit_width=None, kit_height=None)
        if n == 2 and missing == "사양":
            detail["layers"] = 6
        old_line(db, n, detail, 50*n + (1 if n==2 and missing=="수량" else 0))
    migrate()
    assert db.execute("""SELECT item_id,price_id,position,quantity,unit,kit_width,kit_height
                         FROM quote_revision_price ORDER BY 1""").fetchall() == [
        (21, 5, 1, 50, "KIT", 80, 60), (22, 5, 1, 50, "KIT", 80, 60)]
    linked = db.execute("SELECT quote_item_id,price_id FROM order_model WHERE price_id IS NOT NULL ORDER BY 1").fetchall()
    assert linked == ([(21, 5), (22, 5)] if missing == "없음" else [])
    expected = {"없음": 0, "구성": 1}.get(missing, 2)
    assert db.execute("SELECT count(*) FROM order_price_review").fetchone() == (expected,)


def test_restrict_bad_links_and_unsafe_downgrade(db, migrate):
    prepare_legacy(db)
    doc = {"rows": [{"quote_item": 11, "price_id": 31, "product": 1,
                     "spec": {"name": "회로"}, "cells": {"model":"회로", "pcs": "100"}}],
           "prices": [dict(id=31, item_id=11, combo_id=None, quantity=100, unit="PCS",
                           price=25, amount=2500, position=1)]}
    db.execute("INSERT INTO quote_revision(quote_id,revision,sheet) VALUES (1,1,%s),(1,2,'{}')", (Jsonb(doc),))
    migrate()
    sql = """INSERT INTO order_model(order_id,product_id,type,spec,quantity,estimate_id,revision,quote_item_id,price_id)
             VALUES (1,1,'반복','{}',150,1,%s,%s,%s)"""
    with pytest.raises(errors.CheckViolation):
        db.execute(sql, (1, None, 31))
    for values in ((1, 10, 31), (1, 11, 32), (2, 11, 31)):
        with pytest.raises(errors.ForeignKeyViolation):
            db.execute(sql, values)
    db.execute(sql, (1, 11, 31))
    kept = read(db, ["order_model", "quote_revision_price"])
    with pytest.raises(RuntimeError, match="가격 연결"):
        command.downgrade(CONFIG, "0039")
    assert version(db) == ["0043"] and read(db, kept) == kept


def test_new_analysis_source_prevents_data_loss(db):
    db.execute("INSERT INTO customer(name) VALUES ('전원')")
    db.execute("INSERT INTO sales_order(customer_id,number) VALUES (1,'S-1')")
    db.execute("""INSERT INTO order_model(order_id,type,spec,quantity,analysis_source)
                  VALUES (1,'신규','{}',100,'{"kind":"quote_item","id":1}')""")
    with pytest.raises(RuntimeError, match="분석 근거"):
        command.downgrade(CONFIG, "0039")
    assert db.execute("SELECT analysis_source FROM order_model").fetchone() == ({"kind": "quote_item", "id": 1},)


def test_missing_legacy_component_does_not_shrink_a_kit(db, migrate):
    """옛 발행본에 가격 대상 번호가 없는 조합 구성원이 있으면 남은 한 품목으로 조합을 추정하지 않는다."""
    prepare_legacy(db)
    doc = {
        "rows": [{"quote_item": 4, "price_id": 8, "product": 1, "combo_id": 6, "spec": {"name": "회로"},
                  "combo": 1, "own": "1*1", "cells": {"model": "회로"}},
                 {"product": 2, "combo": 1, "own": "1*1", "cells": {"model": "전원"}}],
        "prices": [dict(id=8, item_id=None, combo_id=6, quantity=100, unit="KIT",
                        price=2000, amount=200000, position=1)],
        "combos": [dict(id=6, items=[4, 5], kit_width=100, kit_height=50)],
    }
    db.execute("INSERT INTO quote_revision(quote_id,revision,sheet) VALUES (1,1,%s)", (Jsonb(doc),))
    old_line(db, 1, dict(name="회로", array_none=False, array_cols=1, array_rows=1, kit_width=100, kit_height=50))
    migrate()
    assert db.execute("SELECT price_id,quote_item_id FROM order_model").fetchone() == (None, None)
    assert db.execute("SELECT model_id FROM order_price_review").fetchall() == [(1,)]


@pytest.mark.parametrize("mode", ["세로 병합", "조합별 개별", "조합 공통"])
def test_effective_array_and_dimensions_on_issue_and_conversion(db, migrate, mode):
    """이전 발행본과 새 발행본이 병합 표시·가격 단위에 관계없이 같은 제작 크기를 쓴다."""
    from migrations.order_prices_0040 import index_revision

    prepare_legacy(db)
    rows = []
    common = mode == "조합 공통"
    joined = mode != "세로 병합"
    for n in (1, 2):
        line = dict(quote_item=n, price_id=1 if common else n, product=n, spec={"name": f"P{n}"},
                    cells={"model": f"P{n}", "pcs": "100"})
        if joined:
            line.update(combo=7, combo_id=8, own="2*1")
        if n == 1:
            line["cells"].update(array="2종조합" if joined else "2*1", kit_size="120*80")
        else:
            line["merged"] = ["array", "kit_size"] + (["kit"] if joined else [])
            if common:
                line["merged"] += ["price", "amount"]
        rows.append(line)
    document = {"rows": rows,
                "combos": [dict(id=8, items=[1, 2], kit_width=120, kit_height=80)] if joined else [],
                "prices": [dict(id=1, item_id=None, combo_id=8, quantity=50, unit="KIT", price=2000, amount=100000, position=1)]
                          if common else [dict(id=n, item_id=n, combo_id=None, quantity=100, unit="PCS",
                                               price=1000, amount=100000, position=n) for n in (1, 2)]}
    db.execute("INSERT INTO quote_revision(quote_id,revision,sheet) VALUES(1,1,%s)", (Jsonb(document),))
    for n in (1, 2):
        old_line(db, n, dict(name=f"P{n}", array_none=False, array_cols=2, array_rows=1,
                             kit_width=120, kit_height=80))
    migrate()
    db.execute("INSERT INTO quote_revision(quote_id,revision,sheet) VALUES(1,2,%s)", (Jsonb(document),))
    index_revision(db, 1, 2, document)
    saved = db.execute("""SELECT item_id,combo_id,spec->'array_cols',spec->'array_rows',spec->'kit_width',spec->'kit_height',
                          kit_width,kit_height FROM quote_revision_price ORDER BY revision,item_id""").fetchall()
    expected = [(n, 8 if common else None, 2, 1, 120, 80, 120 if joined else None, 80 if joined else None) for n in (1, 2)]
    assert saved == expected*2
    assert db.execute("SELECT quote_item_id,price_id FROM order_model ORDER BY id").fetchall() == [(1, 1), (2, 1 if common else 2)]


@pytest.mark.parametrize("array,count", [("2*1", 200), ("무", 100), ("", None)])
def test_legacy_standalone_kit_requires_array_evidence(db, migrate, array, count):
    prepare_legacy(db)
    original = {"name": "회로", "array_none": array == "무"}
    if array == "2*1":
        original.update(array_cols=2, array_rows=1)
    row = dict(quote_item=1, product=1, price_id=2, spec=original, cells={"model": "회로", "array": array, "kit": "100"})
    doc = {"rows": [row], "prices": [dict(id=2, item_id=1, combo_id=None, quantity=100, unit="KIT",
                                          price=50, amount=5000, position=1)]}
    db.execute("INSERT INTO quote_revision(quote_id,revision,sheet) VALUES (1,1,%s)", (Jsonb(doc),))
    for quantity in (100, 200):
        old_line(db, 1, original, quantity)
    migrate()
    assert db.execute("SELECT quantity,price_id FROM order_model ORDER BY id").fetchall() == [
        (quantity, 2 if quantity == count else None) for quantity in (100, 200)]
    assert db.execute("SELECT model_id FROM order_price_review ORDER BY 1").fetchall() == [
        (mid,) for mid, quantity in enumerate((100, 200), 1) if quantity != count]
