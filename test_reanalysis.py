"""영업 사양 변경부터 재분석 인계와 가격 확인까지 HTTP로 검증한다."""
import pytest

import app
from conftest import finish_analysis, handoff_data, seen
from test_estimate import change, row, sheet_of, status
from test_order import model, new_order
from test_quote_requests import client

pytestmark = pytest.mark.integration


@pytest.fixture
def desk():
    return client("estimates", "products")


def version(db, eid):
    return db.execute("SELECT version FROM estimate WHERE id=%s", (eid,)).fetchone()[0]


def payload(db, eid, rows):
    return dict(estimate=eid, version=version(db, eid), head=sheet_of(db, eid)["head"], rows=rows, return_rows=True)


def catalog(desk, eid):
    return next(e for e in desk.get("/products").json["estimates"] if e["id"] == eid)["reanalysis"]


def store(db, desk, eid, rows):
    response = desk.post("/estimate-sheet", json=payload(db, eid, rows))
    assert response.status_code == 200, response.data
    result = response.json
    assert result["reanalysis"] == catalog(desk, eid)
    assert result["prices"] == sheet_of(db, eid).get("prices", [])
    return result["reanalysis"]


def act(db, desk, eid, action, expected=204, **args):
    response = desk.post("/estimate-status", json=dict(estimate=eid, version=version(db, eid), action=action, **args))
    assert response.status_code == expected, response.data


def decide(db, desk, eid, choices, expected=204):
    decisions = [dict(item=i, required=required) for i, required in choices.items()]
    act(db, desk, eid, "decide", expected, decisions=decisions)


def states(entries):
    return {entry["item"]: entry["state"] for entry in entries}


def draft(db, quote):
    db.execute("UPDATE quote_item SET type='반복',array_cols=2,array_rows=1")
    eid = app.create_estimate(db, handoff_data(db, quote))
    rows = sheet_of(db, eid)["rows"]
    for line in rows:
        line["cells"].update(pcs="100", price="10")
    return eid, rows


def test_decide_once_and_keep_product(db, quote, desk):
    eid, rows = draft(db, quote)
    rows[0]["cells"]["note"] = "납기 협의"
    assert store(db, desk, eid, rows) == []
    original = db.execute("SELECT thickness FROM product WHERE id=1").fetchone()
    rows[0]["cells"].update(thickness="2", array="3*1", kit_size="140*90")
    pending, = store(db, desk, eid, rows)
    assert (pending["item"], pending["state"], pending["mandatory"]) == (1, "판단", False)
    assert pending["before"]
    act(db, desk, eid, "complete", 409)
    decide(db, desk, eid, {1: False})
    assert not catalog(desk, eid)
    assert db.execute("SELECT thickness FROM product WHERE id=1").fetchone() == original
    assert db.execute("""SELECT actor_id,occurred_at IS NOT NULL FROM business_history
                         WHERE action='analysis_skip' AND related_id=1""").fetchall() == [("tester", True)]
    assert db.execute("""SELECT spec->'thickness',array_cols,kit_width,kit_height FROM quote_item
                         WHERE id=1""").fetchone() == (2, 3, 140, 90)
    act(db, desk, eid, "complete")


def test_review_only_changed_item_and_confirm_price(db, quote, desk):
    eid, rows = draft(db, quote)
    rows[0]["cells"]["thickness"] = "2"
    assert states(store(db, desk, eid, rows)) == {1: "판단"}
    decide(db, desk, eid, {1: True})
    assert states(catalog(desk, eid)) == {1: "분석"}
    act(db, desk, eid, "complete", 409)
    analyst = client("quotes")
    data = dict(quote=quote, version=seen(db, item=1)["review_version"], item=1, action="update",
                seen=seen(db, item=1), type="수정",
                thickness=2.2, array_cols=2, array_rows=1)
    assert analyst.post("/quote-items", json=data).status_code == 204
    finish_review(db, analyst, quote, 1)
    response = analyst.post("/estimates", json=review_payload(db, quote))
    assert response.status_code == 201, response.data
    assert status(db, eid) == "견적 대기"
    assert states(catalog(desk, eid)) == {1: "가격"}
    assert sheet_of(db, eid)["rows"][0]["cells"]["price"] == "10"
    assert float(sheet_of(db, eid)["rows"][0]["cells"]["thickness"]) == 2.2
    act(db, desk, eid, "complete", 409)
    act(db, desk, eid, "confirm_prices", items=[1])
    act(db, desk, eid, "complete")


@pytest.mark.parametrize("path", ["direct", "copy", "order"])
def test_mandatory_first_analysis(db, quote, desk, path):
    if path == "order":
        app.create_order(db, new_order(model("미분석")))
        finish_analysis(db)
        eid = app.create_estimate(db, {"order_models": [1]})
        rows = sheet_of(db, eid)["rows"]
        rows.append(row(model="추가 신규", pcs=10, price=10))
        rows[0]["cells"]["price"] = "10"
    else:
        eid = app.create_estimate(db, {"customer": 1})
        rows = [row(model="미분석", pcs=100, price=10)]
        if path == "copy":
            store(db, desk, eid, rows)
            eid = app.create_estimate(db, {"copy": eid})
            rows = sheet_of(db, eid)["rows"]
    entry, = store(db, desk, eid, rows)
    assert entry["mandatory"] and entry["state"] == "판단"
    decide(db, desk, eid, {entry["item"]: False}, 409)
    act(db, desk, eid, "complete", 409)


def test_combo_members_before_and_after_are_one_batch(db, quote, desk):
    app.update_item(db, dict(action="create", quote=quote, name="추가 제품"))
    app.save_combo(db, dict(action="create", quote=quote, items=[1, 2]))
    app.save_combo(db, dict(action="size", quote=quote, combo=1, kit_width=120, kit_height=80))
    eid, rows = draft(db, quote)
    first, second, third = rows
    second.pop("combo_id")
    second.pop("combo")
    second.pop("merged")
    second["cells"]["array"] = second.pop("own")
    third.update(combo=first["combo"], own=third["cells"].pop("array"), merged=["array", "kit_size", "kit"])
    third["cells"].pop("kit", None)
    third["cells"].pop("kit_size", None)
    pending = store(db, desk, eid, [first, third, second])
    assert states(pending) == {1: "판단", 2: "판단", 3: "판단"}
    decide(db, desk, eid, {1: True, 2: False, 999: False}, 409)
    assert catalog(desk, eid) == pending
    decide(db, desk, eid, {1: True, 2: False, 3: True})
    assert states(catalog(desk, eid)) == {1: "분석", 3: "분석"}


def test_revision_discard_cancels_analysis(db, quote, desk):
    eid, rows = draft(db, quote)
    assert not store(db, desk, eid, rows)
    change(db, "complete", eid)
    original = sheet_of(db, eid)

    def evidence():
        return db.execute("SELECT spec,analysis_result,confirmed_at FROM quote_item ORDER BY id").fetchall()

    before = evidence()
    change(db, "revise", eid)
    rows[0]["cells"]["thickness"] = "2"
    store(db, desk, eid, rows)
    decide(db, desk, eid, {1: True})
    act(db, desk, eid, "discard")
    assert evidence() == before
    assert not catalog(desk, eid)
    assert sheet_of(db, eid) == original
    assert db.execute("SELECT sheet FROM quote_revision WHERE quote_id=%s", (eid,)).fetchall() == [(original,)]


@pytest.mark.parametrize("winner", ["quotes", "estimates"])
def test_stale_item_edit_explains_conflict(db, quote, desk, winner):
    eid, rows = draft(db, quote)
    rows[0]["cells"]["thickness"] = "2"
    store(db, desk, eid, rows)
    rows = sheet_of(db, eid)["rows"]
    rows[0]["cells"]["thickness"] = "2.4"
    sales = payload(db, eid, rows)
    decide(db, desk, eid, {1: True})
    current = seen(db, item=1)
    edit = dict(quote=quote, version=current["review_version"], item=1, action="update",
                seen=current, type="수정", thickness=2.2, array_cols=2, array_rows=1)
    analyst = client("quotes")
    if winner == "quotes":
        assert analyst.post("/quote-items", json=edit).status_code == 204
        last = desk.post("/estimate-sheet", json=sales)
        expected = 2.2
    else:
        finish_review(db, analyst, quote, 1)
        assert analyst.post("/estimates", json=review_payload(db, quote)).status_code == 201
        act(db, desk, eid, "confirm_prices", items=[1])
        store(db, desk, eid, rows)
        last = analyst.post("/quote-items", json=edit)
        expected = 2.4
    assert last.status_code == 409 and last.json["message"]
    assert db.execute("SELECT spec->'thickness' FROM quote_item WHERE id=1").fetchone() == (expected,)


def test_failed_mandatory_skip_rolls_back_prior_decision(db, quote, desk):
    eid, rows = draft(db, quote)
    rows[0]["cells"]["thickness"] = "2"
    rows.append(row(model="미분석 추가", pcs=50, price=15))
    pending = store(db, desk, eid, rows)
    assert states(pending) == {1: "판단", 3: "판단"}
    original = version(db, eid)
    decide(db, desk, eid, {1: True, 3: False}, 409)
    assert version(db, eid) == original
    assert catalog(desk, eid) == pending
    assert not db.execute("SELECT id FROM business_history WHERE action='analysis_request'").fetchall()
    decide(db, desk, eid, {1: False, 3: True})
    assert states(catalog(desk, eid)) == {3: "분석"}


def review_payload(db, eid):
    return dict(quote=eid, version=db.execute("SELECT review_version FROM quote WHERE id=%s", (eid,)).fetchone()[0])


def finish_review(db, analyst, eid, item):
    review = dict(review_payload(db, eid), item=item, decision="완료", update_product=False)
    response = analyst.post("/quote-review", json=review)
    assert response.status_code == 204, response.data


def test_direct_unregistered_handback_is_atomic(db, quote, desk):
    eid = app.create_estimate(db, {"customer": 1})
    rows = [row(model=name, pcs=100, price=15) for name in ("제어 신규", "전원 신규")]
    pending = store(db, desk, eid, rows)
    assert len(pending) == 2 and all(entry["mandatory"] for entry in pending)
    first, second = [line["quote_item"] for line in sheet_of(db, eid)["rows"]]
    decide(db, desk, eid, {first: True, second: True})
    analyst = client("quotes", "products")
    finish_review(db, analyst, eid, first)
    before = sheet_of(db, eid)
    request = review_payload(db, eid)
    rejected = analyst.post("/estimates", json=request)
    assert rejected.status_code == 409, rejected.data
    assert sheet_of(db, eid) == before
    assert review_payload(db, eid) == request
    assert db.execute("SELECT product_id,confirmed_at FROM quote_item WHERE quote_id=%s", (eid,)).fetchall() == [(None, None)] * 2
    assert not db.execute("SELECT id FROM product WHERE name IN ('제어 신규','전원 신규')").fetchall()
    finish_review(db, analyst, eid, second)
    response = analyst.post("/estimates", json=review_payload(db, eid))
    assert response.status_code == 201, response.data
    assert states(catalog(desk, eid)) == {first: "가격", second: "가격"}
    linked = db.execute("""SELECT i.product_id,p.name FROM quote_item i JOIN product p ON p.id=i.product_id
                           WHERE i.quote_id=%s AND i.confirmed_at IS NOT NULL ORDER BY i.id""", (eid,)).fetchall()
    assert [(line["product"], line["cells"]["model"]) for line in sheet_of(db, eid)["rows"]] == linked
    assert len(linked) == 2
    act(db, desk, eid, "confirm_prices", 409, items=[first])
    act(db, desk, eid, "confirm_prices", items=[first, second])
    act(db, desk, eid, "complete")


def test_reviewed_spec_in_merged_cell_survives_handback(db, quote, desk):
    eid, rows = draft(db, quote)
    rows[0]["cells"]["thickness"] = "2"
    rows[1]["merged"] = ["thickness"]
    rows[1]["cells"].pop("thickness", None)
    assert states(store(db, desk, eid, rows)) == {1: "판단", 2: "판단"}
    decide(db, desk, eid, {1: False, 2: True})
    analyst = client("quotes")
    edit = dict(review_payload(db, eid), item=2, action="update", seen=seen(db, item=2),
                type="수정", thickness=2.2, array_cols=2, array_rows=1)
    response = analyst.post("/quote-items", json=edit)
    assert response.status_code == 204, response.data
    finish_review(db, analyst, eid, 2)
    response = analyst.post("/estimates", json=review_payload(db, eid))
    assert response.status_code == 201, response.data
    assert db.execute("""SELECT spec->'thickness',analysis_result,confirmed_at IS NOT NULL
                         FROM quote_item WHERE id=2""").fetchone() == (2.2, "완료", True)
    assert float(sheet_of(db, eid)["rows"][1]["cells"]["thickness"]) == 2.2


def test_unregistered_type_cannot_skip_first_analysis(db, quote, desk):
    eid = app.create_estimate(db, {"customer": 1})
    request = [row(model="처음 제작", pcs=50, price=30, type="반복")]
    pending, = store(db, desk, eid, request)
    assert pending["mandatory"]


def test_clear_spec_and_keep_quantity_only_edit_out_of_review(db, quote, desk):
    db.execute("""UPDATE quote_item SET spec=spec||'{"thickness":1.6}' WHERE id=1""")
    eid, rows = draft(db, quote)
    rows[0]["cells"].pop("thickness")
    assert states(store(db, desk, eid, rows)) == {1: "판단"}
    assert sheet_of(db, eid)["rows"][0]["spec"]["thickness"] is None
    decide(db, desk, eid, {1: False})
    rows = sheet_of(db, eid)["rows"]
    rows[0]["cells"]["pcs"] = "45"
    assert store(db, desk, eid, rows) == []


def test_common_price_handback_and_roles(db, quote, desk):
    app.save_combo(db, dict(action="create", quote=quote, items=[1, 2]))
    app.save_combo(db, dict(action="size", quote=quote, combo=1, kit_width=120, kit_height=80))
    eid, rows = draft(db, quote)
    rows[0]["cells"].update(kit_size="150*90", pcs="200", price="5000")
    rows[1]["cells"].update(pcs="200")
    rows[1]["cells"].pop("price")
    rows[1]["merged"].extend(["price", "amount"])
    assert states(store(db, desk, eid, rows)) == {1: "판단", 2: "판단"}
    old_prices = sheet_of(db, eid)["prices"]
    assert len(old_prices) == 1 and old_prices[0]["amount"] == 500000
    analyst = client("quotes")
    decide(db, analyst, eid, {1: True, 2: False}, 403)
    decide(db, desk, eid, {1: True, 2: False})
    assert desk.post("/quote-review", json=dict(review_payload(db, eid), item=1, decision="완료")).status_code == 403
    edit = dict(review_payload(db, eid), item=1, action="update", seen=seen(db, item=1),
                type="수정", thickness=2.2, array_cols=2, array_rows=1)
    assert analyst.post("/quote-items", json=edit).status_code == 204
    finish_review(db, analyst, eid, 1)
    assert analyst.post("/estimates", json=review_payload(db, eid)).status_code == 201
    assert sheet_of(db, eid)["prices"] == old_prices
    act(db, analyst, eid, "confirm_prices", 403, items=[1])
    act(db, desk, eid, "confirm_prices", items=[1])
    act(db, desk, eid, "complete")


def test_old_revision_needs_first_review_even_if_only_price_changes(db, quote, desk):
    eid, rows = draft(db, quote)
    rows[0]["cells"]["type"] = "신규"
    store(db, desk, eid, rows)
    decide(db, desk, eid, {1: False})
    act(db, desk, eid, "complete")
    db.execute("UPDATE quote_item SET initial_done=false,analysis_result='기존' WHERE id=1")
    act(db, desk, eid, "revise")
    rows = sheet_of(db, eid)["rows"]
    rows[0]["cells"]["price"] = "42"
    item, = store(db, desk, eid, rows)
    assert item["item"] == 1 and item["mandatory"]
    act(db, desk, eid, "complete", 409)
    act(db, desk, eid, "discard")
    assert not catalog(desk, eid)


def test_edit_after_first_review_still_needs_price_check(db, quote, desk):
    eid = app.create_estimate(db, {"customer": 1})
    pending, = store(db, desk, eid, [row(model="신규", type="신규", pcs=100, price=15)])
    iid = pending["item"]
    decide(db, desk, eid, {iid: True})
    analyst = client("quotes", "products")
    finish_review(db, analyst, eid, iid)
    assert analyst.post("/estimates", json=review_payload(db, eid)).status_code == 201
    rows = sheet_of(db, eid)["rows"]
    rows[0]["cells"]["thickness"] = "1.8"
    again, = store(db, desk, eid, rows)
    assert not again["mandatory"]
    decide(db, desk, eid, {iid: False})
    act(db, desk, eid, "complete", 409)
    act(db, desk, eid, "confirm_prices", items=[iid])
    act(db, desk, eid, "complete")


def test_only_analyst_can_resume_canceled_reanalysis(db, quote):
    sales = client("estimates")
    analyst = client("quotes")
    eid, rows = draft(db, quote)
    rows[0]["cells"]["thickness"] = "2"
    store(db, sales, eid, rows)
    decide(db, sales, eid, {1: True})
    canceled = analyst.post("/quote-status", json=dict(quote=quote, canceled=True, reason="도면 변경"))
    assert canceled.status_code == 204, canceled.data

    def snapshot():
        return db.execute("SELECT stage,canceled,cancel_reason,version,reanalysis FROM quote WHERE id=%s",
                          (eid,)).fetchone()

    before = snapshot()
    assert before[:3] == ("분석 중", True, "도면 변경")
    assert states(before[4]) == {1: "분석"}
    act(db, sales, eid, "resume", 409)
    assert snapshot() == before
    resumed = analyst.post("/quote-status", json=dict(quote=quote, canceled=False))
    assert resumed.status_code == 204, resumed.data
    after = snapshot()
    assert after[:3] == ("분석 중", False, "")
    assert after[4] == before[4]


def test_sales_can_resume_own_stage(db, quote):
    sales = client("estimates")
    eid, rows = draft(db, quote)
    store(db, sales, eid, rows)
    act(db, sales, eid, "cancel", reason="도면 변경")
    assert status(db, eid) == "취소"
    act(db, sales, eid, "resume")
    assert status(db, eid) == "작성 중"
    assert db.execute("SELECT cancel_reason FROM quote WHERE id=%s", (eid,)).fetchone() == ("",)


@pytest.mark.parametrize("qty,price", [(1, 2**53 - 1), (2**26, 2**27)])
def test_unsafe_total_is_text_only_on_the_wire(db, quote, desk, qty, price):
    """브라우저로 보낼 때만 큰 금액을 문자열로 보낸다. 발행 자료에는 숫자로 남긴다."""
    eid, rows = draft(db, quote)
    rows[0]["cells"].update(thickness="2", pcs="100000001", price="100000001")
    rows[1]["cells"].update(pcs=str(qty), price=str(price))
    amounts = [10_000_000_200_000_001, qty * price]
    expected = [str(amounts[0]), str(amounts[1]) if amounts[1] >= 2**53 else amounts[1]]

    def check_api(prices):
        assert [p["amount"] for p in prices] == expected
        assert [(p["quantity"], p["price"]) for p in prices] == [(100_000_001, 100_000_001), (qty, price)]

    def reload_quote():
        entry = next(e for e in desk.get("/products").json["estimates"] if e["id"] == eid)
        check_api(entry["sheet"]["prices"])
        assert [p["amount"] for p in sheet_of(db, eid)["prices"]] == amounts
        assert db.execute("SELECT amount FROM quote_price WHERE quote_id=%s ORDER BY position", (eid,)).fetchall() == [
            (value,) for value in amounts]

    response = desk.post("/estimate-sheet", json=payload(db, eid, rows))
    assert response.status_code == 200, response.data
    check_api(response.json["prices"])
    reload_quote()
    decide(db, desk, eid, {1: True})
    analyst = client("quotes")
    finish_review(db, analyst, eid, 1)
    assert analyst.post("/estimates", json=review_payload(db, eid)).status_code == 201
    reload_quote()
    act(db, desk, eid, "confirm_prices", items=[1])
    act(db, desk, eid, "complete")
    issued, = db.execute("SELECT sheet FROM quote_revision WHERE quote_id=%s AND revision=1", (eid,)).fetchone()
    assert [p["amount"] for p in issued["prices"]] == amounts
    revision = next(r for r in desk.get("/products").json["revisions"] if r["estimate_id"] == eid)
    check_api(revision["sheet"]["prices"])


@pytest.mark.parametrize("chosen", [0, 1])
def test_handoff_selects_one_default_without_merging_new_specs(db, quote, desk, chosen):
    db.execute("DELETE FROM quote_item")
    db.execute("""INSERT INTO quote_item(quote_id,product_id,type,array_cols,array_rows)
                  VALUES (%s,1,'신규',2,1),(%s,1,'신규',3,1)""", (quote, quote))
    eid = app.create_estimate(db, handoff_data(db, quote))
    rows = sheet_of(db, eid)["rows"]
    thicknesses = (1.6, 2.0)
    for line, thickness in zip(rows, thicknesses, strict=True):
        line["cells"].update(thickness=str(thickness), pcs="100", price="20")
    pending = store(db, desk, eid, rows)
    items = [line["quote_item"] for line in sheet_of(db, eid)["rows"]]
    assert states(pending) == dict.fromkeys(items, "판단")
    decide(db, desk, eid, dict.fromkeys(items, True))
    analyst = client("quotes", "products")
    for item in items:
        finish_review(db, analyst, eid, item)
    request = review_payload(db, eid)
    before = sheet_of(db, eid)
    original = db.execute("SELECT thickness FROM product WHERE id=1").fetchone()
    for selection in ({}, {"default_items": items}, {"default_items": [max(items) + 100]}):
        rejected = analyst.post("/estimates", json=request | selection)
        assert rejected.status_code in (400, 409), rejected.data
        assert sheet_of(db, eid) == before
        assert review_payload(db, eid) == request
        assert db.execute("SELECT thickness FROM product WHERE id=1").fetchone() == original

    response = analyst.post("/estimates", json=dict(request, default_items=[items[chosen]]))
    assert response.status_code == 201, response.data
    assert db.execute("SELECT thickness FROM product WHERE id=1").fetchone() == (thicknesses[chosen],)
    assert states(catalog(desk, eid)) == dict.fromkeys(items, "가격")
    act(db, desk, eid, "confirm_prices", items=items)
    act(db, desk, eid, "complete")
    issued, = db.execute("SELECT sheet FROM quote_revision WHERE quote_id=%s", (eid,)).fetchone()
    assert [(line["product"], float(line["cells"]["thickness"])) for line in issued["rows"]] == [(1, 1.6), (1, 2)]
    assert db.execute("""SELECT product_id,spec->'thickness',initial_done FROM quote_item
                         WHERE quote_id=%s ORDER BY id""", (eid,)).fetchall() == [(1, 1.6, True), (1, 2, True)]
