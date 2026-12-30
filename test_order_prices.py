"""발행 가격과 실주문, 발주 후 견적의 가격별 출처를 두 방향으로 검증한다."""
from copy import deepcopy

import pytest

import app
from conftest import handoff_data
from test_estimate import change as estimate_action, finish_reanalysis, save, sheet_of
from test_reanalysis import act, decide, finish_review, review_payload
from test_order import brought, change, model, new_order
from test_quote_requests import client

pytestmark = pytest.mark.integration


@pytest.fixture
def desk():
    return client("orders", "estimates", "products", "quotes")


def read(desk, eid, revision=1):
    response = desk.get(f"/estimate-models/{eid}?revision={revision}")
    assert response.status_code == 200, response.data
    return response.json["models"]


def orders(desk):
    return desk.get("/products").json["order_models"]


def place(desk, *lines):
    response = desk.post("/orders", json=new_order(*lines))
    assert response.status_code == 201, response.data
    return orders(desk)


def imported(line, required=False, **changes):
    return {**brought(line), "analysis_required": required, **changes}


def repeat(pid, quantity, required=False, **spec):
    return dict(model("제어", product=pid, quantity=quantity, **spec), analysis_required=required)


def issue_tiers(db, quote):
    db.execute("DELETE FROM quote_item WHERE id=2")
    eid = app.create_estimate(db, handoff_data(db, quote))
    source, = sheet_of(db, eid)["rows"]
    rows = []
    for quantity, price in [(100, 200), (500, 180), (1000, 150)]:
        line = deepcopy(source)
        line["cells"].update(pcs=str(quantity), price=str(price))
        rows.append(line)
    saved = save(db, rows, eid)
    estimate_action(db, "complete", eid)
    return eid, saved


def test_selected_price_is_frozen_even_when_actual_quantity_differs(db, quote, desk):
    eid, rows = issue_tiers(db, quote)
    choices = read(desk, eid)
    assert [m["quote_item_id"] for m in choices] == [rows[0]["quote_item"]] * 3
    assert [m["price_id"] for m in choices] == [r["price_id"] for r in rows]
    selected = choices[1]
    basis = dict(position=2, quantity=500, unit="PCS", price=180, amount=90000, combo_id=None)
    assert selected["price_line"] == basis
    original = db.execute("SELECT sheet FROM quote_revision WHERE quote_id=1 AND revision=1").fetchone()
    placed, = place(desk, imported(selected, quantity=520))
    assert placed["quantity"] == 520 and placed["price_line"] == basis
    estimate_action(db, "revise", eid)
    rows[1]["cells"]["price"] = "160"
    save(db, rows, eid)
    estimate_action(db, "complete", eid)
    estimate_action(db, "send", eid)
    assert read(desk, eid, 2)[1]["price_line"]["price"] == 160
    assert read(desk, eid)[1]["price_line"] == basis
    kept, = orders(desk)
    assert (kept["estimate_id"], kept["revision"], kept["quote_item_id"], kept["price_id"]) == (
        eid, 1, rows[1]["quote_item"], rows[1]["price_id"])
    assert kept["price_line"] == basis
    assert db.execute("SELECT sheet FROM quote_revision WHERE quote_id=1 AND revision=1").fetchone() == original


def test_invalid_price_or_item_rejects_entire_order(db, quote, desk):
    eid = app.create_estimate(db, handoff_data(db, quote))
    raw = new_order(dict(repeat(1, 100), estimate=eid))
    assert desk.post("/orders", json=raw).status_code == 400
    rows = sheet_of(db, eid)["rows"]
    for r in rows:
        r["cells"].update(pcs="100", price="10")
    save(db, rows, eid)
    estimate_action(db, "complete", eid)
    a, b = read(desk, eid)
    switched = imported(a, quote_item_id=b["quote_item_id"], price_id=b["price_id"])
    refused = desk.post("/orders", json=new_order(imported(b), switched))
    assert refused.status_code == 400, refused.data
    assert not db.execute("SELECT id FROM sales_order").fetchall()
    for changes in [dict(price_id=b["price_id"]), dict(quote_item_id=b["quote_item_id"]),
                    dict(price_id=99999), dict(quote_item_id=None), dict(estimate=None, revision=None)]:
        response = desk.post("/orders", json=new_order(imported(b), imported(a, **changes)))
        assert response.status_code in (400, 409), response.data
        assert not db.execute("SELECT id FROM sales_order").fetchall()

    db.execute("UPDATE quote SET canceled=true WHERE id=%s", (eid,))
    assert desk.post("/orders", json=new_order(imported(a))).status_code == 409
    assert not db.execute("SELECT id FROM sales_order").fetchall()


def test_shared_kit_price_and_member_sources_round_trip(db, quote, desk):
    db.execute("UPDATE quote_item SET array_cols=id%2+1,array_rows=1")
    app.save_combo(db, dict(action="create", quote=quote, items=[1, 2]))
    app.save_combo(db, dict(action="size", quote=quote, combo=1, kit_width=120, kit_height=80))
    eid = app.create_estimate(db, handoff_data(db, quote))
    first, second = sheet_of(db, eid)["rows"]
    first["cells"].update(pcs="200", price="5000")
    second["cells"].update(pcs="100")
    second["merged"].extend(["price", "amount"])
    saved = save(db, [first, second], eid)
    estimate_action(db, "complete", eid)
    a, b = read(desk, eid)
    basis = dict(position=1, quantity=100, unit="KIT", price=5000, amount=500000, combo_id=1)
    assert a["price_line"] == b["price_line"] == basis
    assert a["price_id"] == b["price_id"] == saved[0]["price_id"]
    for line in (a, b):
        line["spec"]["kit_width"] = 125
        line["type"] = "수정"
    placed = place(desk, imported(a, quantity=240), imported(b, quantity=120))
    assert [m["quantity"] for m in placed] == [240, 120]
    assert [m["quote_item_id"] for m in placed] == [1, 2]
    assert all(m["price_id"] == a["price_id"] and m["price_line"] == basis for m in placed)
    assert desk.post("/estimates", json={"order_models": [1, 2]}).status_code == 201
    reverse = sheet_of(db, 2)
    assert reverse["combos"][0]["kit_width"] == 125
    common, = reverse["prices"]
    assert sorted(common["sources"]) == [1, 2]
    assert (common["unit"], common["quantity"]) == ("KIT", 120)
    assert [line["order_model"] for line in reverse["rows"]] == [1, 2]
    reverse["rows"][0]["cells"]["price"] = "6000"
    save(db, reverse["rows"], 2)
    after, = sheet_of(db, 2)["prices"]
    assert after["amount"] == 720000 and sorted(after["sources"]) == [1, 2]

    # 같은 구성품을 다른 납기·수량으로 추가했을 때 수주 세 줄을 하나의 KIT로 오인하지 않는다.
    place(desk, imported(a, quantity=240), imported(a, quantity=300), imported(b, quantity=120))
    for eid, selected in [(3, [3, 4, 5]), (4, [1, 2, 3])]:
        response = desk.post("/estimates", json={"order_models": selected})
        assert response.status_code == 201, response.data
        prices = sheet_of(db, eid)["prices"]
        assert sorted(mid for p in prices for mid in p["sources"]) == selected
        assert len(prices) == 3


def test_reverse_tiers_exclude_only_ineligible_lines(db, quote, desk):
    placed = place(desk, repeat(1, 1000), repeat(1, 3000), repeat(1, 500, True), repeat(1, 40),
                   repeat(1, 50, thickness=2))
    change(db, placed[3]["id"], "취소", "중복")
    original = orders(desk)
    assert desk.post("/estimates", json={"order_models": [3, 4]}).status_code == 409
    assert db.execute("SELECT count(*) FROM estimate").fetchone() == (0,)
    assert desk.post("/estimates", json={"order_models": [1, 2, 3, 4, 5]}).status_code == 201
    document = sheet_of(db, 2)
    first, second, other = document["rows"]
    assert first["quote_item"] == second["quote_item"] != other["quote_item"]
    assert [(p["quantity"], p["sources"]) for p in document["prices"]] == [(1000, [1]), (3000, [2]), (50, [5])]
    for line in document["rows"]:
        line["cells"]["price"] = "15"
    save(db, document["rows"], 2)
    finish_reanalysis(db, 2)
    estimate_action(db, "complete", 2)
    issued, = db.execute("SELECT sheet FROM quote_revision WHERE quote_id=2 AND revision=1").fetchone()
    assert [p["sources"] for p in issued["prices"]] == [[1], [2], [5]]
    assert orders(desk) == original


@pytest.mark.parametrize("kind", ["반복", "수정"])
@pytest.mark.parametrize("required", [True, False])
def test_choice_applies_to_imported_and_direct_lines(db, quote, desk, kind, required):
    eid, _ = issue_tiers(db, quote)
    selected = read(desk, eid)[1]
    direct = repeat(1, 30, required, type=kind)
    placed = place(desk, direct, imported(selected, required, type=kind))
    expected = "분석" if required else "대기"
    assert [m["status"] for m in placed] == [expected] * 2
    assert placed[0]["price_id"] is None and placed[0]["quote_item_id"] is None
    for line in placed:
        mid = line["id"]
        change(db, mid, "취소", "재접수")
        change(db, mid, "대기")
        assert next(m for m in orders(desk) if m["id"] == mid)["status"] == expected
        if required:
            with pytest.raises(app.Conflict, match="분석"):
                change(db, mid, "투입")


def test_switch_to_new_does_not_cancel_requested_analysis(db, quote, desk):
    eid, _ = issue_tiers(db, quote)
    line = read(desk, eid)[0]
    waiting, pending = place(desk, imported(line, type="신규"), imported(line, True, type="수정"))
    assert waiting["analysis_source"] and pending["status"] == "분석"
    version, = db.execute("SELECT version FROM sales_order WHERE id=1").fetchone()
    models = [imported(line, id=entry["id"], type="신규") for entry in (waiting, pending)]
    response = desk.post("/order-models", json=dict(order=1, version=version, models=models))
    assert response.status_code == 204, response.data
    first, second = orders(desk)
    assert first["status"] == "대기" and first["analysis_source"] == waiting["analysis_source"]
    assert second["type"] == "신규" and second["status"] == "분석" and not second["analysis_source"]


def test_first_analysis_inherits_only_matching_spec(db, quote, desk):
    db.execute("DELETE FROM quote_item")
    app.update_item(db, dict(action="create", quote=quote, name="신규 보드", thickness=1.6,
                             array_cols=1, array_rows=1))
    eid = app.create_estimate(db, handoff_data(db, quote))
    rows = sheet_of(db, eid)["rows"]
    rows[0]["cells"].update(pcs="100", price="100")
    save(db, rows, eid)
    estimate_action(db, "complete", eid)
    line, = read(desk, eid)
    estimate_action(db, "revise", eid)
    rows = sheet_of(db, eid)["rows"]
    rows[0]["cells"]["thickness"] = "2.4"
    save(db, rows, eid)
    finish_reanalysis(db, eid)
    estimate_action(db, "complete", eid)
    assert read(desk, eid, 2)[0]["spec"]["thickness"] == 2.4
    assert read(desk, eid, 1) == [line]
    unchanged = imported(line, type="신규")
    changed = imported(line, type="신규", spec={**line["spec"], "thickness": 2})
    inherited, pending = place(desk, unchanged, changed)
    assert inherited["status"] == "대기" and inherited["analysis_source"]
    assert inherited["analysis_source"] == dict(kind="quote_revision", id=eid, revision=1,
                                                item=line["quote_item_id"], price=line["price_id"])
    assert pending["status"] == "분석" and not pending["analysis_source"]
    assert pending["spec"]["thickness"] == 2


def test_edit_order_keeps_selected_price_and_actual_spec(db, quote, desk):
    eid, _ = issue_tiers(db, quote)
    first, chosen, _ = read(desk, eid)
    placed, = place(desk, imported(chosen))
    edited = imported(chosen, id=placed["id"], quantity=600, type="수정", spec={**chosen["spec"], "thickness": 2})

    def update(line):
        version, = db.execute("SELECT version FROM sales_order WHERE id=1").fetchone()
        return desk.post("/order-models", json=dict(order=1, version=version, models=[line]))

    rejected = update({**edited, "price_id": first["price_id"]})
    assert rejected.status_code == 409, rejected.data
    assert orders(desk) == [placed]
    saved = update(edited)
    assert saved.status_code == 204, saved.data
    actual, = orders(desk)
    assert (actual["quantity"], actual["spec"]["thickness"]) == (600, 2)
    assert actual["price_line"] == chosen["price_line"]
    assert actual["price_id"] == chosen["price_id"]

def test_legacy_reverse_links_derived_without_mutating_document():
    from backend.estimates.service import display_prices
    prices = [{"id": 7}, {"id": 8}]
    rows = [{"price_id": 7, "order_model": 3}, {"price_id": 7, "order_model": 4}]
    assert display_prices(prices, rows) == [{"id": 7, "sources": [3, 4]}, {"id": 8}]
    assert prices == [{"id": 7}, {"id": 8}]


@pytest.mark.parametrize("combo", [False, True], ids=["merged_dimensions", "combo_individual_prices"])
def test_issued_dimensions_are_required_for_analysis_inheritance(db, quote, desk, combo):
    db.execute("DELETE FROM quote_item")
    for name in ("제어 신규", "전원 신규"):
        app.update_item(db, dict(action="create", quote=quote, name=name, thickness=1.6,
                                 array_cols=2, array_rows=1, kit_width=120, kit_height=80))
    if combo:
        app.save_combo(db, dict(action="create", quote=quote, items=[3, 4]))
        app.save_combo(db, dict(action="size", quote=quote, combo=1, kit_width=240, kit_height=160))
    eid = app.create_estimate(db, handoff_data(db, quote))
    rows = sheet_of(db, eid)["rows"]
    for line, price in zip(rows, ("10", "20")):
        line["cells"].update(pcs="200", price=price)
    if not combo:
        rows[1].setdefault("merged", []).extend(["array", "kit_size"])
        for key in ("array", "kit_size"):
            del rows[1]["cells"][key]
    save(db, rows, eid)
    estimate_action(db, "complete", eid)
    first, second = read(desk, eid)
    assert first["price_id"] != second["price_id"]
    assert [m["price_line"]["price"] for m in (first, second)] == [10, 20]
    width, height = (240, 160) if combo else (120, 80)
    for line in (first, second):
        spec = line["spec"]
        assert (spec["array_cols"], spec["array_rows"], spec["kit_width"], spec["kit_height"]) == (2, 1, width, height)
    spec = second["spec"]
    changed = [{**spec, "array_cols": 3}, {**spec, "kit_width": width + 10},
               {**spec, "kit_width": None, "kit_height": None},
               {**spec, "array_cols": None, "array_rows": None, "kit_width": None, "kit_height": None}]
    placed = place(desk, imported(first, type="신규"), imported(second, type="신규"),
                   *(imported(second, type="신규", spec=value) for value in changed))
    for actual, original in zip(placed[:2], (first, second)):
        assert actual["status"] == "대기"
        assert actual["analysis_source"] == dict(kind="quote_revision", id=eid, revision=1,
                                                  item=original["quote_item_id"], price=original["price_id"])
    assert [(m["status"], m["analysis_source"]) for m in placed[2:]] == [("분석", None)] * len(changed)


@pytest.mark.parametrize("count", [1, 2], ids=["R1", "R1_and_R2"])
def test_reverse_quote_inherits_orders_from_older_issued_specs(db, quote, desk, count):
    """제품 기본 사양이 R3으로 바뀌어도 이전 판의 분석 근거로 수주별 견적을 발행한다."""
    db.execute("DELETE FROM quote_item")
    app.update_item(db, dict(action="create", quote=quote, name="이전 판 보드", thickness=1.6,
                             array_cols=1, array_rows=1))
    eid = app.create_estimate(db, handoff_data(db, quote))
    sources = {}
    for revision, thickness in enumerate((1.6, 2.4, 3.2), 1):
        if revision > 1:
            estimate_action(db, "revise", eid)
        rows = sheet_of(db, eid)["rows"]
        rows[0]["cells"].update(pcs="100", price="100", thickness=str(thickness))
        save(db, rows, eid)
        if revision > 1:
            iid = rows[0]["quote_item"]
            decide(db, desk, eid, {iid: True})
            finish_review(db, desk, eid, iid)
            response = desk.post("/estimates", json=review_payload(db, eid))
            assert response.status_code == 201, response.data
            act(db, desk, eid, "confirm_prices", items=[iid])
        estimate_action(db, "complete", eid)
        line, = read(desk, eid, revision)
        assert line["spec"]["thickness"] == thickness
        if revision <= count:
            placed = place(desk, imported(line, type="신규"))
            current = placed[-1]
            assert current["status"] == "대기"
            assert current["analysis_source"] == dict(kind="quote_revision", id=eid, revision=revision,
                                                      item=line["quote_item_id"], price=line["price_id"])
            sources[current["id"]] = thickness

    pid = line["product_id"]

    def product():
        return db.execute("SELECT to_jsonb(p) FROM product p WHERE id=%s", (pid,)).fetchone()[0]

    original = orders(desk)
    master = product()
    assert master["thickness"] == 3.2
    response = desk.post("/estimates", json={"order_models": list(sources)})
    assert response.status_code == 201, response.data
    reverse, = db.execute("SELECT id FROM estimate WHERE id<>%s", (eid,)).fetchone()
    pending, = db.execute("SELECT reanalysis FROM quote WHERE id=%s", (reverse,)).fetchone()
    assert pending == []
    document = sheet_of(db, reverse)
    assert len({r["quote_item"] for r in document["rows"]}) == count
    for row in document["rows"]:
        row["cells"]["price"] = "200"
    save(db, document["rows"], reverse)
    estimate_action(db, "complete", reverse)
    published, = db.execute("SELECT sheet FROM quote_revision WHERE quote_id=%s AND revision=1", (reverse,)).fetchone()
    assert {r["order_model"]: r["spec"]["thickness"] for r in published["rows"]} == sources
    assert [p["sources"] for p in published["prices"]] == [[mid] for mid in sources]
    for row in published["rows"]:
        evidence, = db.execute("SELECT analysis_source FROM quote_item WHERE id=%s", (row["quote_item"],)).fetchone()
        assert evidence == dict(kind="order_model", id=row["order_model"])
    assert orders(desk) == original
    assert product() == master
