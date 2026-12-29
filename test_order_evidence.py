"""과거 발행본의 분석 근거는 실제 발주와 일치하는 품목·가격에만 쓸 수 있다."""
from copy import deepcopy

import pytest
from psycopg.types.json import Jsonb

import app
from conftest import handoff_data
from test_estimate import change, save, sheet_of
from test_order_prices import imported, place, read
from test_quote_requests import client
from test_reanalysis import act, decide, finish_review, review_payload

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("invalid", ["제품", "사양", "근거 없음", "가격", "품목", "발행본"])
def test_reverse_quote_rejects_inconsistent_issued_proof(db, quote, invalid):
    desk = client("orders", "estimates", "products", "quotes")
    db.execute("DELETE FROM quote_item")
    app.update_item(db, dict(action="create", quote=quote, name="분석 기준판", thickness=1.6, array_cols=1, array_rows=1))
    eid = app.create_estimate(db, handoff_data(db, quote))
    line, = sheet_of(db, eid)["rows"]
    tiers = [line, deepcopy(line)]
    for tier, quantity in zip(tiers, (100, 500), strict=True):
        tier["cells"].update(pcs=str(quantity), price="200")
    save(db, tiers, eid)
    change(db, "complete", eid)
    selected, other = read(desk, eid)
    order, = place(desk, imported(selected, type="신규"))
    iid, pid = selected["quote_item_id"], selected["price_id"]
    proof = dict(kind="quote_revision", id=eid, revision=1, item=iid, price=pid)
    assert order["analysis_source"] == proof and order["status"] == "대기"

    # R1과 같은 사양을 갖는 현재 완료 품목이나 완료 수주 모델에서 승계할 수 없게 한다.
    change(db, "revise", eid)
    revised = sheet_of(db, eid)["rows"]
    for tier in revised:
        tier["cells"]["thickness"] = "2.4"
    save(db, revised, eid)
    decide(db, desk, eid, {iid: True})
    finish_review(db, desk, eid, iid)
    assert desk.post("/estimates", json=review_payload(db, eid)).status_code == 201
    act(db, desk, eid, "confirm_prices", items=[iid])
    change(db, "complete", eid)
    assert db.execute("SELECT spec->'thickness',analysis_result FROM quote_item").fetchone() == (2.4, "완료")
    assert db.execute("SELECT analysis FROM order_model").fetchone() == ("",)

    # 과거 자료에서 연결 번호가 남아 있어도 근거 하나가 맞지 않으면 분석 필요다.
    if invalid == "제품":
        db.execute("UPDATE order_model SET product_id=1")
        assert selected["product_id"] != 1
    elif invalid == "사양":
        db.execute("""UPDATE order_model SET spec=spec||'{"thickness":1.9}'""")
    elif invalid == "근거 없음":
        db.execute("UPDATE quote_revision SET sheet=sheet-'analysis' WHERE quote_id=%s AND revision=1", (eid,))
    else:
        if invalid == "가격":
            assert other["price_id"] != pid
            proof["price"] = other["price_id"]
        elif invalid == "품목":
            proof["item"] = iid + 100
        else:
            proof["revision"] = 2
        db.execute("UPDATE order_model SET analysis_source=%s", (Jsonb(proof),))

    response = desk.post("/estimates", json={"order_models": [order["id"]]})
    assert response.status_code == 201, response.data
    reverse, pending = db.execute("SELECT id,reanalysis FROM quote WHERE id<>%s", (eid,)).fetchone()
    entry, = pending
    assert entry["mandatory"] and entry["state"] == "판단"
    decide(db, desk, reverse, {entry["item"]: False}, 409)
    assert db.execute("""SELECT initial_done,analysis_source FROM quote_item WHERE quote_id=%s""",
                      (reverse,)).fetchone() == (False, None)
