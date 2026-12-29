"""가격 행의 소속, 공통 사양 편집, 발행 당시의 조합과 금액을 함께 확인한다."""
from copy import deepcopy

import psycopg
import pytest

import app
from conftest import handoff_data
from test_estimate import change, finish_reanalysis, row, save, sheet_of, values
from test_quote_requests import client, mails

pytestmark = pytest.mark.module


def prices(db, quote=1):
    return db.execute("""SELECT id,item_id,combo_id,quantity,unit,price,amount,position FROM quote_price
                         WHERE quote_id=%s ORDER BY position""", (quote,)).fetchall()


def published(db, revision):
    return db.execute("SELECT sheet FROM quote_revision WHERE quote_id=1 AND revision=%s", (revision,)).fetchone()[0]


def test_three_quantities_share_one_spec(db, quote):
    db.execute("DELETE FROM quote_item")
    for thickness in (1.6, 2):
        app.update_item(db, dict(quote=quote, action="add", product=1, thickness=thickness))
    app.create_estimate(db, handoff_data(db, quote))
    thin, thick = sheet_of(db)["rows"]
    assert not prices(db)
    tiers = []
    for qty, price in [(100, 200), (500, 180), (1000, 150)]:
        part = deepcopy(thin)
        part["cells"].update(pcs=str(qty), price=str(price))
        tiers.append(part)
    saved = save(db, [*tiers, thick])
    iid = thin["quote_item"]
    assert [line["quote_item"] for line in saved] == [iid, iid, iid, thick["quote_item"]]
    assert "price_id" not in saved[-1]
    ids = [line["price_id"] for line in saved[:3]]
    assert len(set(ids)) == 3
    assert prices(db) == [(ids[0], iid, None, 100, "PCS", 200, 20000, 1),
                          (ids[1], iid, None, 500, "PCS", 180, 90000, 2),
                          (ids[2], iid, None, 1000, "PCS", 150, 150000, 3)]
    saved[1]["cells"]["thickness"] = "1.8"
    saved[1]["cells"]["price"] = "160"
    saved = save(db, saved)
    assert values(saved, "thickness") == [("1.8",)] * 3 + [("2.0",)]
    assert [line["price_id"] for line in saved[:3]] == ids
    assert [line["spec"]["thickness"] for line in saved] == [1.8, 1.8, 1.8, 2]
    assert db.execute("""SELECT spec->'thickness' FROM quote_item
                         WHERE quote_id=1 AND NOT sales_removed ORDER BY id""").fetchall() == [(1.8,), (2,)]
    assert db.execute("SELECT thickness FROM product WHERE id=1").fetchone() == (None,)
    assert prices(db)[1] == (ids[1], iid, None, 500, "PCS", 160, 80000, 2)
    assert save(db, saved) == saved


@pytest.mark.parametrize("merged", [True, False])
def test_combo_prices_and_issue_snapshot(db, quote, merged):
    db.execute("UPDATE quote_item SET array_cols=id%2+1,array_rows=1")
    app.save_combo(db, dict(action="create", quote=quote, items=[1, 2]))
    app.save_combo(db, dict(action="size", quote=quote, combo=1, kit_width=120, kit_height=80))
    app.create_estimate(db, handoff_data(db, quote))
    first, second = sheet_of(db)["rows"]
    first["cells"].update(pcs="200", price="5000")
    second["cells"].update(pcs="100")
    if merged:
        second["merged"].extend(["price", "amount"])
    else:
        second["cells"]["price"] = "100"
    lines = save(db, [first, second])
    assert values(lines, "kit", "amount") == ([("100", "500000"), ("", "")] if merged else
                                               [("100", "1000000"), ("", "10000")])
    assert [line["combo_id"] for line in lines] == [1, 1]
    pid = lines[0]["price_id"]
    if merged:
        assert prices(db) == [(pid, None, 1, 100, "KIT", 5000, 500000, 1)]
    else:
        assert prices(db) == [(pid, 1, None, 200, "PCS", 5000, 1000000, 1),
                              (lines[1]["price_id"], 2, None, 100, "PCS", 100, 10000, 2)]
    change(db, "complete")
    original = published(db, 1)
    assert original["rows"] == lines
    assert [price["id"] for price in original["prices"]] == [p[0] for p in prices(db)]
    assert [(c["id"], c["items"], c["kit_width"], c["kit_height"]) for c in original["combos"]] == [(1, [1, 2], 120, 80)]
    change(db, "revise")
    lines[0]["cells"].update(price="7000", kit_size="140*90")
    save(db, lines)
    change(db, "discard")
    assert sheet_of(db)["rows"] == original["rows"]
    assert db.execute("SELECT kit_width,kit_height FROM quote_combo WHERE id=1").fetchone() == (120, 80)
    assert prices(db)[0][5] == 5000
    change(db, "revise")
    lines[0]["cells"].update(price="8000", kit_size="150*90")
    save(db, lines)
    finish_reanalysis(db)
    change(db, "complete")
    assert published(db, 1) == original
    assert published(db, 2)["prices"][0]["price"] == 8000
    assert published(db, 2)["combos"][0]["kit_width"] == 150


def test_fee_and_conditions_stay_on_form(db, quote):
    app.create_estimate(db, handoff_data(db, quote))
    item, spare = sheet_of(db)["rows"]
    item["cells"].update(kit="100", price="5,000")
    item["manual"] = ["kit"]
    fee = row(model="운송비", amount=30000, manual=["amount"], fee=True)
    saved = save(db, [item, fee, spare], notice="출고 후 결제")
    assert prices(db) == [(saved[0]["price_id"], 1, None, 100, "KIT", 5000, 500000, 1)]
    assert "price_id" not in saved[1] and "quote_item" not in saved[1]
    assert saved[1]["cells"]["amount"] == "30000"
    assert sheet_of(db)["head"]["notice"] == "출고 후 결제"


def test_reject_new_shared_price_outside_combo(db, quote):
    app.create_estimate(db, handoff_data(db, quote))
    document = sheet_of(db)
    first, second = deepcopy(document["rows"])
    first["cells"].update(pcs="100", price="5000")
    second["cells"].update(pcs="100")
    second["merged"] = ["price", "amount"]
    with pytest.raises((ValueError, app.Invalid, app.Conflict)):
        save(db, [first, second])
    assert sheet_of(db) == document


def test_reject_foreign_price_item_and_combo_ids(db, quote):
    second = app.create_quote(db, mails(db, 1)[0], 1)
    for product in (1, 3):
        app.update_item(db, dict(action="add", quote=second, product=product))
    app.save_combo(db, dict(action="create", quote=second, items=[3, 4]))
    for qid in (quote, second):
        app.create_estimate(db, handoff_data(db, qid))
        rows = sheet_of(db, qid)["rows"]
        for part in rows:
            part["cells"].update(pcs="100", price="50")
        save(db, rows, qid)
    other = sheet_of(db, second)["rows"][0]
    original = sheet_of(db)
    before = prices(db)
    version, = db.execute("SELECT version FROM quote WHERE id=1").fetchone()
    desk = client("estimates")
    for key in ("price_id", "quote_item", "combo_id"):
        attempt = deepcopy(original)
        attempt["rows"][0][key] = other[key]
        attempt["rows"][1]["cells"]["price"] = "1000"
        reply = desk.post("/estimate-sheet", json={"estimate": quote, "version": version, **attempt})
        assert reply.status_code in (400, 409), (key, reply.data)
        assert prices(db) == before and sheet_of(db) == original
    assert db.execute("SELECT version FROM quote WHERE id=1").fetchone() == (version,)


def test_price_has_one_target_in_same_quote(db, quote):
    second = app.create_quote(db, mails(db, 1)[0], 1)
    for product in (1, 3):
        app.update_item(db, dict(action="add", quote=second, product=product))
    app.save_combo(db, dict(action="create", quote=second, items=[3, 4]))
    for item, combo in [(None, None), (1, 1), (3, None), (None, 1)]:
        with pytest.raises(psycopg.IntegrityError), db.transaction():
            db.execute("""INSERT INTO quote_price(quote_id,item_id,combo_id,quantity,unit,price,amount,position)
                          VALUES(1,%s,%s,100,'KIT',5000,500000,1)""", (item, combo))
    assert not prices(db)


def test_remove_only_the_price_or_the_whole_item(db, quote):
    app.create_estimate(db, handoff_data(db, quote))
    first, second = sheet_of(db)["rows"]
    first["cells"].update(pcs="100", price="10")
    second["cells"].update(pcs="200", price="20")
    saved = save(db, [first, second])
    original = deepcopy(saved)
    saved[0]["cells"].pop("price")
    saved[0]["cells"].pop("pcs")
    saved = save(db, saved[:1])
    assert "price_id" not in saved[0] and not prices(db)
    assert db.execute("SELECT id,sales_removed FROM quote_item ORDER BY id").fetchall() == [(1, False), (2, True)]
    assert save(db, original) == original
    assert db.execute("SELECT id FROM quote_item WHERE NOT sales_removed ORDER BY id").fetchall() == [(1,), (2,)]


def test_omitting_an_id_creates_a_new_price_for_the_same_item(db, quote):
    app.create_estimate(db, handoff_data(db, quote))
    first, second = sheet_of(db)["rows"]
    first["cells"].update(pcs="100", price="10")
    saved = save(db, [first, second])
    extra = deepcopy(saved[0])
    extra.pop("price_id")
    extra["cells"].update(pcs="500", price="8")
    saved = save(db, [saved[0], extra, saved[1]])
    assert saved[0]["quote_item"] == saved[1]["quote_item"]
    assert saved[0]["price_id"] != saved[1]["price_id"]
    assert [line[3:] for line in prices(db)] == [(100, "PCS", 10, 1000, 1), (500, "PCS", 8, 4000, 2)]


def test_productless_manual_quote_and_copy_have_independent_prices(db, quote):
    original = app.create_estimate(db, {"customer": 1})
    line = row(model="고객 제공 보드", thickness="1.6", pcs=50, price="1,000")
    saved, = save(db, [line], original)
    source, = prices(db, original)
    assert source == (saved["price_id"], saved["quote_item"], None, 50, "PCS", 1000, 50000, 1)
    assert db.execute("SELECT product_id,spec->>'name' FROM quote_item WHERE id=%s",
                      (source[1],)).fetchone() == (None, "고객 제공 보드")
    copy = app.create_estimate(db, {"copy": original})
    cloned, = sheet_of(db, copy)["rows"]
    copied, = prices(db, copy)
    assert copied[:2] == (cloned["price_id"], cloned["quote_item"])
    assert copied[0] != source[0] and copied[1] != source[1]
    assert copied[2:] == source[2:]
    cloned["cells"]["price"] = "600"
    save(db, [cloned], copy)
    assert prices(db, original) == [source]
    assert prices(db, copy)[0][5:7] == (600, 30000)


def test_reject_reused_price_id_within_one_save(db, quote):
    app.create_estimate(db, handoff_data(db, quote))
    one, two = sheet_of(db)["rows"]
    one["cells"].update(pcs="100", price="50")
    two["cells"].update(pcs="200", price="40")
    original = save(db, [one, two])
    before = prices(db)
    forged = deepcopy(original)
    forged[1]["price_id"] = forged[0]["price_id"]
    with pytest.raises((ValueError, app.Invalid, app.Conflict)):
        save(db, forged)
    assert prices(db) == before
    assert sheet_of(db)["rows"] == original


@pytest.mark.parametrize("common", [(120, 80), (240, 160)])
def test_combo_preserves_individual_kit_and_order_analysis(db, quote, common):
    from test_order import model, new_order

    db.execute("DELETE FROM quote_item")
    for name in ("제어 보드", "전원 보드"):
        app.update_item(db, dict(action="create", quote=quote, name=name, array_cols=2, array_rows=1,
                                 kit_width=120, kit_height=80))
    app.save_combo(db, dict(action="create", quote=quote, items=[3, 4]))
    app.save_combo(db, dict(action="size", quote=quote, combo=1, kit_width=common[0], kit_height=common[1]))

    def evidence():
        return db.execute("""SELECT kit_width,kit_height,analysis_result,confirmed_at
                             FROM quote_item ORDER BY id""").fetchall()

    eid = app.create_estimate(db, handoff_data(db, quote))
    confirmed = evidence()
    assert [(w, h, result, at is not None) for w, h, result, at in confirmed] == [(120, 80, "완료", True)] * 2
    rows = sheet_of(db, eid)["rows"]
    for line in rows:
        line["cells"].update(pcs="100", price="10")
    save(db, rows, eid)
    assert evidence() == confirmed
    assert db.execute("SELECT kit_width,kit_height FROM quote_combo").fetchone() == common
    change(db, "complete", eid)
    app.create_order(db, new_order(*[
        dict(model(line["spec"]["name"], product=line["product_id"], type="신규", estimate=eid, revision=1,
                   array_cols=2, array_rows=1, kit_width=common[0], kit_height=common[1]),
             quote_item_id=line["quote_item_id"], price_id=line["price_id"])
        for line in app.estimate_models(db, eid)["models"]
    ]))
    assert db.execute("""SELECT analysis,analysis_source->>'kind' FROM order_model ORDER BY id""").fetchall() == [
        ("", "quote_revision"), ("", "quote_revision")]


@pytest.mark.parametrize("width,height", [(None, None), (110, 70)])
def test_discard_restores_individual_kit_after_combo_release(db, quote, width, height):
    db.execute("UPDATE quote_item SET array_cols=2,array_rows=1,kit_width=%s,kit_height=%s", (width, height))
    app.save_combo(db, dict(action="create", quote=quote, items=[1, 2]))
    app.save_combo(db, dict(action="size", quote=quote, combo=1, kit_width=120, kit_height=80))
    app.create_estimate(db, handoff_data(db, quote))
    rows = sheet_of(db)["rows"]
    for line in rows:
        line["cells"].update(pcs="100", price="10")
    save(db, rows)
    change(db, "complete")
    original = published(db, 1)

    def individual_sizes():
        return db.execute("SELECT kit_width,kit_height FROM quote_item ORDER BY id").fetchall()

    change(db, "revise")
    for line in rows:
        line.pop("combo")
        line.pop("combo_id")
        line.pop("merged", None)
        line["cells"].update(array=line.pop("own"), kit_size="250*90")
    save(db, rows)
    assert individual_sizes() == [(250, 90)] * 2
    change(db, "discard")
    restored = individual_sizes()
    change(db, "revise")
    change(db, "complete")
    assert published(db, 1) == original
    assert restored == [(width, height)] * 2
    for revision in (1, 2):
        assert [line["item_kit"] for line in published(db, revision)["rows"]] == [[width, height]] * 2
