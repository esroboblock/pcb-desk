"""견적의뢰의 권한, 품목별 분석 근거, 제품 반영과 동시 저장."""
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import app
from backend.quote_requests import service
from conftest import finish_analysis, seen
from database import connect
from test_estimate import change, save, sheet_of
from test_order import model, new_order
from test_quote_requests import client, mails
from test_transactions import post, simultaneous

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def repeat_items(db, quote):
    db.execute("UPDATE quote_item SET type='반복'")


def items(db, quote=1):
    return {line["id"]: line for line in service.list_items(db) if line["quote_id"] == quote}


def handoff(db, quote=1):
    return {"quote": quote, "version": next(iter(items(db, quote).values()))["review_version"]}


def review(db, item, decision, update=False):
    data = dict(handoff(db), item=item, decision=decision, update_product=update)
    if decision == "승계":
        data["source"] = items(db)[item]["available_source"]
    response = client("quotes").post("/quote-review", json=data)
    assert response.status_code == 204, response.data


def issue(db):
    response = client("quotes").post("/estimates", json=handoff(db))
    assert response.status_code == 201, response.data
    return db.execute("SELECT id FROM estimate WHERE quote_id=1").fetchone()[0]


def test_unreviewed_and_permissions(db, quote):
    app.update_item(db, dict(action="create", quote=quote, name="미분석 보드"))
    desk = client("quotes")
    review(db, 1, "불필요")
    review(db, 2, "불필요")
    payload = handoff(db)
    data = dict(payload, item=3, decision="완료", update_product=False)
    for path, body in (("/quote-review", data), ("/estimates", payload)):
        assert client("estimates", "products").post(path, json=body).status_code == 403
    refused = desk.post("/estimates", json=payload)
    assert refused.status_code == 409 and "미분석 보드" in refused.json["message"]
    for decision in ("불필요", "승계"):
        assert desk.post("/quote-review", json=dict(data, decision=decision)).status_code in (400, 409)
    assert items(db)[3]["analysis_result"] == "미검토"
    assert not db.execute("SELECT id FROM estimate").fetchall()
    review(db, 3, "분석")
    assert desk.post("/estimates", json=handoff(db)).status_code == 409
    review(db, 3, "완료")
    issue(db)
    assert all(line["confirmed_at"] for line in items(db).values())
    assert desk.post("/estimates", json=handoff(db)).status_code == 409


@pytest.mark.parametrize("kind", ["반복", "수정"])
@pytest.mark.parametrize("decision,update", [("불필요", False), ("완료", False), ("완료", True)])
def test_product_defaults_only_at_handoff(db, quote, kind, decision, update):
    other = app.create_quote(db, mails(db, 1)[0], 1)
    app.update_item(db, dict(action="add", quote=other, product=1))
    app.update_item(db, dict(action="update", quote=quote, item=1, seen=seen(db, item=1),
                             type=kind, thickness=2, array_cols=1, array_rows=1))
    assert not items(db)[1]["update_product"]
    if decision == "완료":
        review(db, 1, "분석")
    review(db, 1, decision, update)
    review(db, 2, "불필요")
    assert seen(db, product=1)["thickness"] is None
    eid = issue(db)
    assert sheet_of(db, eid)["rows"][0]["cells"]["thickness"] == "2.0"
    assert seen(db, product=1)["thickness"] == (2 if update else None)
    assert items(db, other)[3]["thickness"] is None
    later = app.create_quote(db, mails(db, 1)[0], 1)
    app.update_item(db, dict(action="add", quote=later, product=1))
    assert items(db, later)[4]["thickness"] == (2 if update else None)


def test_same_product_does_not_confirm_another_spec(db, quote):
    app.update_item(db, dict(action="add", quote=quote, product=1, thickness=2, type="신규"))
    review(db, 1, "완료")
    review(db, 2, "불필요")
    assert items(db)[3]["available_source"] is None
    assert client("quotes").post("/estimates", json=handoff(db)).status_code == 409
    review(db, 3, "완료")
    issue(db)
    assert seen(db, product=1)["thickness"] == 2


def test_stale_review_and_double_handoff(db, quote, web):
    old = handoff(db)
    review(db, 1, "불필요")
    desk = client("quotes")
    assert desk.post("/quote-review", json=dict(old, item=2, decision="불필요", update_product=False)).status_code == 409
    review(db, 2, "불필요")
    payload = handoff(db)
    assert desk.post("/estimates", json=old).status_code == 409
    assert simultaneous(web + "/estimates", payload, payload) == [201, 409]
    assert db.execute("SELECT count(*) FROM estimate WHERE quote_id=1").fetchone() == (1,)
    assert db.execute("SELECT target_kind FROM business_history WHERE action='handoff'").fetchall() == [("quote",)]


def test_handoff_failure_rolls_back(db, quote):
    app.update_item(db, dict(action="create", quote=quote, name="신규 보드", thickness=1.6))
    app.update_item(db, dict(action="update", quote=quote, item=3, seen=seen(db, item=3),
                             type="신규", thickness=2, array_cols=1, array_rows=1))
    for item in (1, 2):
        review(db, item, "불필요")
    review(db, 3, "완료")
    payload = handoff(db)
    before = items(db)
    history = db.execute("SELECT id FROM business_history ORDER BY id").fetchall()
    db.execute("CREATE FUNCTION reject_handoff() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION '합성'; END $$")
    db.execute("""CREATE TRIGGER reject_handoff BEFORE INSERT ON business_history
                  FOR EACH ROW WHEN (NEW.action='handoff') EXECUTE FUNCTION reject_handoff()""")
    assert client("quotes").post("/estimates", json=payload).status_code == 500
    assert items(db) == before
    assert seen(db, product=4)["thickness"] == 1.6
    assert not db.execute("SELECT id FROM estimate").fetchall()
    assert db.execute("SELECT id FROM business_history ORDER BY id").fetchall() == history
    db.execute("DROP TRIGGER reject_handoff ON business_history")
    issue(db)
    assert seen(db, product=4)["thickness"] == 2


@pytest.mark.parametrize("thickness", [None, 1.6])
def test_order_evidence_survives_master_change(db, quote, thickness):
    app.create_order(db, new_order(model("제어", product=1, type="신규", array_cols=1, array_rows=1)))
    finish_analysis(db)
    db.execute("UPDATE product SET thickness=2 WHERE id=1")
    app.update_item(db, dict(action="update", quote=quote, item=1, type="신규",
                             array_cols=1, array_rows=1, seen=seen(db, item=1)))
    if thickness:
        app.update_item(db, dict(action="update", quote=quote, item=1, type="신규", thickness=thickness,
                                 array_cols=1, array_rows=1, seen=seen(db, item=1)))
        assert items(db)[1]["available_source"] is None
        payload = dict(handoff(db), item=1, decision="승계", update_product=False, source={"kind": "order_model", "id": 1})
        assert client("quotes").post("/quote-review", json=payload).status_code == 409
        return
    assert items(db)[1]["available_source"] == {"kind": "order_model", "id": 1}
    review(db, 1, "승계")
    review(db, 2, "불필요")
    issue(db)
    assert items(db)[1]["analysis_source"] == {"kind": "order_model", "id": 1}
    assert seen(db, product=1)["thickness"] == 2


@pytest.mark.parametrize("thickness,expected", [(1.6, ""), (2, "분석")])
def test_issued_analysis_follows_order(db, quote, thickness, expected):
    app.update_item(db, dict(action="create", quote=quote, name="신규 보드", thickness=1.6, array_cols=1, array_rows=1))
    review(db, 1, "불필요")
    review(db, 2, "불필요")
    review(db, 3, "완료")
    eid = issue(db)
    rows = sheet_of(db, eid)["rows"]
    for row in rows:
        row["cells"].update(pcs="10", price="100")
    save(db, rows, eid)
    change(db, "complete", eid)
    line = next(m for m in app.estimate_models(db, eid)["models"] if m["product_id"] == 4)
    app.create_order(db, new_order(dict(model("신규 보드", product=4, type="신규", estimate=eid, revision=1,
                                              thickness=thickness, array_cols=1, array_rows=1),
                                        quote_item_id=line["quote_item_id"], price_id=line["price_id"])))
    assert db.execute("SELECT analysis FROM order_model").fetchone() == (expected,)


def test_edit_resets_review_and_master_choice(db, quote):
    review(db, 1, "완료", True)
    review(db, 2, "불필요")
    old = handoff(db)
    app.update_item(db, dict(quote=quote, item=1, action="update", type="수정", thickness=2,
                             seen=seen(db, item=1), array_cols=1, array_rows=1))
    line = items(db)[1]
    assert line["analysis_result"] == "미검토" and not line["update_product"]
    desk = client("quotes")
    assert desk.post("/estimates", json=old).status_code == 409
    assert desk.post("/estimates", json=handoff(db)).status_code == 409
    assert desk.post("/quote-review", json=dict(handoff(db), item=1, decision="불필요", update_product=True)).status_code == 409
    review(db, 1, "불필요")
    issue(db)
    assert seen(db, product=1)["thickness"] is None


def test_copy_does_not_supply_missing_evidence(db, quote):
    review(db, 1, "불필요")
    review(db, 2, "불필요")
    eid = issue(db)
    app.create_estimate(db, {"copy": eid})
    other = app.create_quote(db, mails(db, 1)[0], 1)
    app.update_item(db, dict(action="add", quote=other, product=1, type="신규"))
    line, = items(db, other).values()
    assert line["available_source"] is None
    assert line["analysis_result"] == "미검토"
    assert client("quotes").post("/estimates", json=handoff(db, other)).status_code == 409


def test_conflicting_master_choices_are_atomic(db, quote):
    app.update_item(db, dict(action="add", quote=quote, product=1, thickness=2, type="수정"))
    review(db, 1, "완료", True)
    review(db, 2, "불필요")
    review(db, 3, "완료", True)
    assert client("quotes").post("/estimates", json=handoff(db)).status_code == 409
    assert not db.execute("SELECT id FROM estimate").fetchall()
    assert not any(item["confirmed_at"] for item in items(db).values())
    review(db, 1, "완료")
    issue(db)
    assert seen(db, product=1)["thickness"] == 2


def test_empty_request_and_mismatched_customer(db, quote):
    desk = client("quotes")
    other = app.create_quote(db, mails(db, 1)[0], 1)
    version, = db.execute("SELECT review_version FROM quote WHERE id=%s", (other,)).fetchone()
    assert desk.post("/estimates", json={"quote": other, "version": version}).status_code == 400
    db.execute("UPDATE quote_item SET product_id=2 WHERE id=1")
    review(db, 1, "완료", True)
    review(db, 2, "불필요")
    assert desk.post("/estimates", json=handoff(db)).status_code == 409
    assert not db.execute("SELECT id FROM estimate").fetchall()


def test_handoff_draft_cannot_be_deleted(db, quote):
    from backend.estimates import service as estimates

    review(db, 1, "완료")
    review(db, 2, "불필요")
    eid = issue(db)
    info = estimates.deletion_info(db, eid)
    assert estimates.delete_estimate(db, eid, info["count"])[0] == 409
    assert db.execute("SELECT id FROM estimate WHERE quote_id=1").fetchall() == [(eid,)]
    assert client("quotes").post("/estimates", json=handoff(db)).status_code == 409


@pytest.mark.parametrize("inherited", [False, True])
def test_saved_new_model_rechecks_changed_spec(db, quote, inherited):
    from test_order import save as save_order

    if inherited:
        review(db, 1, "완료")
        review(db, 2, "불필요")
        issue(db)
    order = app.create_order(db, new_order(model("제어", product=1, type="신규")))
    if not inherited:
        finish_analysis(db)

    def state():
        return db.execute("SELECT analysis FROM order_model WHERE id=1").fetchone()[0]

    expected = "" if inherited else "완료"
    assert state() == expected
    save_order(db, order, model("제어", product=1, type="신규", id=1, quantity=20))
    assert state() == expected
    save_order(db, order, model("제어", product=1, type="신규", id=1, quantity=20, thickness=2))
    assert state() == "분석"


def completed_source(db, quote):
    order = app.create_order(db, new_order(model("제어", product=1, type="신규", thickness=1.6,
                                                array_cols=1, array_rows=1)))
    finish_analysis(db)
    app.update_item(db, dict(action="update", quote=quote, item=1, type="신규", thickness=1.6,
                             array_cols=1, array_rows=1, seen=seen(db, item=1)))
    return order


def reviewed_order(db, quote):
    order = completed_source(db, quote)
    review(db, 1, "승계")
    review(db, 2, "불필요")
    return order, handoff(db)


def wait_for_lock(db, blocker, pending, query):
    limit = time.monotonic() + 20
    while not db.execute("""SELECT EXISTS(SELECT 1 FROM pg_stat_activity
                            WHERE %s=ANY(pg_blocking_pids(pid)) AND wait_event_type='Lock'
                              AND query ILIKE %s)""", (blocker.info.backend_pid, query)).fetchone()[0]:
        assert not pending.done() and time.monotonic() < limit
        time.sleep(.01)


def test_handoff_rechecks_order_after_product_lock(db, quote, web):
    """제품 잠금을 기다리는 동안 승계 근거가 달라지면 의뢰 전체를 거절한다."""
    from test_order import save as save_order

    order, payload = reviewed_order(db, quote)
    with ThreadPoolExecutor(1) as pool:
        with connect() as writer:
            with writer.transaction():
                save_order(writer, order, model("제어", product=1, id=1, type="신규", thickness=2,
                                               array_cols=1, array_rows=1))
                pending = pool.submit(post, web + "/estimates", payload)
                wait_for_lock(db, writer, pending, "%FROM product%FOR UPDATE%")
        assert pending.result(20) == 409
    assert db.execute("SELECT spec->'thickness',analysis FROM order_model").fetchone() == (2, "분석")
    assert not any(line["confirmed_at"] for line in items(db).values())
    assert not db.execute("SELECT id FROM estimate").fetchall()
    assert not db.execute("SELECT id FROM business_history WHERE action='handoff'").fetchall()


def test_order_evidence_is_locked_until_handoff_commits(db, quote):
    """제품을 건드리지 않는 원본 모델 변경도 의뢰 커밋 뒤에야 진행된다."""
    _, payload = reviewed_order(db, quote)

    def edit_source():
        with connect() as editor:
            editor.execute("UPDATE order_model SET analysis='분석' WHERE id=1")

    with ThreadPoolExecutor(1) as pool:
        with connect() as issuer, issuer.transaction():
            eid = app.create_estimate(issuer, payload)
            pending = pool.submit(edit_source)
            wait_for_lock(db, issuer, pending, "UPDATE order_model%")
        pending.result(20)
    assert db.execute("SELECT analysis FROM order_model WHERE id=1").fetchone() == ("분석",)
    assert items(db)[1]["confirmed_at"]
    assert sheet_of(db, eid)["rows"][0]["cells"]["thickness"] == "1.6"


def test_replaced_source_before_first_review(db, quote):
    """검토자가 본 발주를 다른 발주로 바꿔 저장하지 않는다. 새 근거를 직접 고른 뒤에만 의뢰한다."""
    from test_order import save as save_order

    order = completed_source(db, quote)
    review(db, 2, "불필요")
    desk = client("quotes")
    original = items(db)[1]["available_source"]
    assert original == {"kind": "order_model", "id": 1}
    payload = dict(handoff(db), item=1, decision="승계", update_product=False, source=original)
    history = db.execute("SELECT id FROM business_history WHERE action='item_review' ORDER BY id").fetchall()
    save_order(db, order, model("제어", product=1, id=1, type="신규", thickness=2, array_cols=1, array_rows=1))
    app.create_order(db, new_order(model("제어", product=1, type="신규", thickness=1.6, array_cols=1, array_rows=1)))
    finish_analysis(db, 2)
    replacement = items(db)[1]["available_source"]
    assert replacement == {"kind": "order_model", "id": 2}
    assert desk.post("/quote-review", json=payload).status_code == 409
    assert desk.post("/estimates", json=handoff(db)).status_code == 409
    assert db.execute("SELECT id FROM business_history WHERE action='item_review' ORDER BY id").fetchall() == history
    assert not db.execute("SELECT id FROM estimate").fetchall()
    assert items(db)[1]["analysis_source"] is None
    assert desk.post("/quote-review", json=dict(payload, source=replacement)).status_code == 204
    issue(db)
    assert items(db)[1]["analysis_source"] == replacement


def test_invalid_review_source(db, quote):
    completed_source(db, quote)
    desk = client("quotes")
    payload = dict(handoff(db), item=1, decision="승계", update_product=False)
    assert desk.post("/quote-review", json=payload).status_code == 409
    for source in ({"kind": "unknown", "id": 1}, {"kind": "order_model", "id": True},
                   {"kind": "order_model", "id": 0}, {"kind": "order_model", "id": "1"}):
        assert desk.post("/quote-review", json=dict(payload, source=source)).status_code == 409
    for source in ({"kind": "quote_item", "id": 1}, {"kind": "order_model", "id": 99}):
        assert desk.post("/quote-review", json=dict(payload, source=source)).status_code == 409
    assert items(db)[1]["analysis_source"] is None
    assert not db.execute("SELECT id FROM business_history WHERE action='item_review'").fetchall()


def review_two_new_specs(db, quote):
    app.update_item(db, dict(action="update", quote=quote, item=1, seen=seen(db, item=1),
                             type="신규", thickness=1.6, array_cols=1, array_rows=1))
    app.update_item(db, dict(action="add", quote=quote, product=1, type="신규", thickness=2,
                             array_cols=1, array_rows=1))
    review(db, 1, "완료")
    review(db, 2, "불필요")
    review(db, 3, "완료")


@pytest.mark.parametrize("chosen,thickness", [(1, 1.6), (3, 2)])
def test_choose_one_default_and_keep_both_confirmed_specs(db, quote, chosen, thickness):
    review_two_new_specs(db, quote)
    before = items(db)
    assert seen(db, product=1)["thickness"] is None
    response = client("quotes").post("/estimates", json=dict(handoff(db), default_items=[chosen]))
    assert response.status_code == 201, response.data
    assert seen(db, product=1)["thickness"] == thickness
    after = items(db)
    assert [iid for iid, item in after.items() if item["update_product"]] == [chosen]
    for iid, value in ((1, 1.6), (3, 2)):
        options = before[iid]["default_options"]
        assert options and all(isinstance(option, str) and option for option in options)
        assert any("두께" in option for option in options)
        assert after[iid]["thickness"] == value
        assert after[iid]["confirmed_at"] and after[iid]["analysis_result"] == "완료"
        assert after[iid]["analysis_source"] == dict(kind="quote_item", id=iid)
    assert not before[2].get("default_options")
    assert {r["quote_item"]: r["spec"]["thickness"] for r in sheet_of(db, quote)["rows"]} == {1: 1.6, 2: None, 3: 2}


@pytest.mark.parametrize("selection", [None, [], [1, 1], [1, 3], [2], [3, 2], [999]])
def test_default_selection_is_exact_and_atomic(db, quote, selection):
    review_two_new_specs(db, quote)
    payload = handoff(db)
    if selection is not None:
        payload["default_items"] = selection
    before = items(db)
    history = db.execute("SELECT id FROM business_history ORDER BY id").fetchall()
    response = client("quotes").post("/estimates", json=payload)
    assert response.status_code == 409, response.data
    assert items(db) == before
    assert seen(db, product=1)["thickness"] is None
    assert not db.execute("SELECT id FROM estimate").fetchall()
    assert db.execute("SELECT id FROM business_history ORDER BY id").fetchall() == history


def test_default_selection_requires_current_review_version(db, quote):
    review_two_new_specs(db, quote)
    payload = dict(handoff(db), default_items=[1])
    review(db, 2, "완료")
    before = items(db)
    assert client("quotes").post("/estimates", json=payload).status_code == 409
    assert items(db) == before
    assert seen(db, product=1)["thickness"] is None
    assert not db.execute("SELECT id FROM estimate").fetchall()


@pytest.mark.parametrize("extra_array", [False, True])
def test_single_default_spec_ignores_array_differences(db, quote, extra_array):
    app.update_item(db, dict(action="update", quote=quote, item=1, seen=seen(db, item=1),
                             type="신규", thickness=1.6, array_cols=1, array_rows=1))
    if extra_array:
        app.update_item(db, dict(action="add", quote=quote, product=1, type="신규", thickness=1.6,
                                 array_cols=2, array_rows=1))
        review(db, 3, "완료")
    review(db, 1, "완료")
    review(db, 2, "불필요")
    assert all(not item.get("default_options") for item in items(db).values())
    issue(db)
    assert seen(db, product=1)["thickness"] == 1.6
    assert sorted(line["array_cols"] for line in items(db).values() if line["product_id"] == 1) == (
        [1, 2] if extra_array else [1])


def test_choose_one_default_per_product_in_same_handoff(db, quote):
    review_two_new_specs(db, quote)
    app.update_item(db, dict(action="update", quote=quote, item=2, seen=seen(db, item=2),
                             type="신규", thickness=1.2, array_cols=1, array_rows=1))
    app.update_item(db, dict(action="add", quote=quote, product=3, type="신규", thickness=1.8,
                             array_cols=1, array_rows=1))
    for iid in (2, 4):
        review(db, iid, "완료")
    before = items(db)
    desk = client("quotes")
    request = handoff(db)
    for wrong in ([1], [4], [1, 3]):
        rejected = desk.post("/estimates", json=dict(request, default_items=wrong))
        assert rejected.status_code == 409, rejected.data
        assert items(db) == before
        assert db.execute("SELECT thickness FROM product WHERE customer_id=1").fetchall() == [(None,), (None,)]
    response = desk.post("/estimates", json=dict(request, default_items=[4, 1]))
    assert response.status_code == 201, response.data
    assert db.execute("SELECT id,thickness FROM product WHERE customer_id=1 ORDER BY id").fetchall() == [(1, 1.6), (3, 1.8)]
    assert {iid for iid, item in items(db).items() if item["update_product"]} == {1, 4}


@pytest.mark.parametrize("invalid", [1, "1", [True], ["1"], [None]])
def test_default_selection_rejects_malformed_ids(db, quote, invalid):
    review_two_new_specs(db, quote)
    before = items(db)
    data = dict(handoff(db), default_items=invalid)
    response = client("quotes").post("/estimates", json=data)
    assert response.status_code in (400, 409), response.data
    assert items(db) == before
    assert seen(db, product=1)["thickness"] is None


def test_concurrent_default_choices_commit_once(db, quote, web):
    review_two_new_specs(db, quote)
    request = handoff(db)
    assert simultaneous(web + "/estimates", *(dict(request, default_items=[iid]) for iid in (1, 3))) == [201, 409]
    selected, = [item for item in items(db).values() if item["update_product"]]
    assert seen(db, product=1)["thickness"] == selected["thickness"]
    assert db.execute("SELECT count(*) FROM business_history WHERE action='handoff'").fetchone() == (1,)


def test_detail_only_default_choice_preserves_item_specs(db, quote):
    db.execute("DELETE FROM quote_item")
    for drill in (0.2, 0.3):
        app.update_item(db, dict(action="add", quote=quote, product=1, type="신규", thickness=1.6, min_drill=drill))
    ids = list(items(db))
    for iid in ids:
        review(db, iid, "완료")
    assert [item["default_options"] for item in items(db).values()] == [["최소드릴 0.2"], ["최소드릴 0.3"]]
    response = client("quotes").post("/estimates", json=dict(handoff(db), default_items=[ids[1]]))
    assert response.status_code == 201
    assert seen(db, product=1)["min_drill"] == 0.3
    assert [row["spec"]["min_drill"] for row in sheet_of(db, quote)["rows"]] == [0.2, 0.3]
