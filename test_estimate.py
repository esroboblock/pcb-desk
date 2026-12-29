import json
from concurrent.futures import ThreadPoolExecutor
from urllib.request import urlopen

import psycopg
import pytest
from psycopg.rows import dict_row, tuple_row

import app
import database
import identity
from backend.estimates import service, sheet
from test_order import model, order_from
from test_permissions import snapshot
from test_transactions import post, simultaneous


pytestmark = pytest.mark.module


@pytest.fixture
def request_items(db, quote):
    """요청 1에 ARRAY 없음, 2×3, 미입력 제품을 한 줄씩 둔다."""
    db.execute("DELETE FROM quote_item")
    base = {
        "quote": quote,
        "action": "create",
        "material": "FR-4",
        "layers": 4,
        "thickness": 2,
        "cu_inner": "1",
        "silk_top": "흰색",
        "silk_bottom": "x",
        "finish": "HASL",
        "width": 100,
        "height": 80,
        "drill_holes": 98765,
    }
    app.update_item(db, dict(base, name="단품", array_none=True))
    app.update_item(db, dict(base, name="배열", array_cols=2, array_rows=3, kit_width=170, kit_height=210))
    app.update_item(db, dict(base, name="미정"))
    return quote


def sheet_of(db, eid=1, table="estimate"):
    return db.execute(f"SELECT sheet FROM {table} WHERE id=%s", (eid,)).fetchone()[0]


def save(db, rows, eid=1, **head):
    version, document = db.execute("SELECT version,sheet FROM estimate WHERE id=%s", (eid,)).fetchone()
    data = {"estimate": eid, "version": version, "head": {**document["head"], **head}, "rows": rows}
    app.save_sheet(db, data)
    return sheet_of(db, eid)["rows"]


def row(merged=(), manual=(), **cells):
    extra = {key: cells.pop(key) for key in ("combo", "combo_id", "own", "product", "quote_item", "price_id", "fee", "memo", "format") if key in cells}
    return {"cells": {key: str(value) for key, value in cells.items()}, "merged": [*merged], "manual": [*manual], **extra}


def values(rows, *keys):
    return [tuple(line["cells"].get(key, "") for key in keys) for line in rows]


def change(db, action, eid=1, **data):
    version = db.execute("SELECT version FROM estimate WHERE id=%s", (eid,)).fetchone()[0]
    if action == "cancel":
        data.setdefault("reason", "중복")
    if action == "send":
        data.setdefault("revision", db.execute("SELECT max(revision) FROM quote_revision WHERE quote_id=%s", (eid,)).fetchone()[0])
    with db.transaction():
        app.change_status(db, {"estimate": eid, "version": version, "action": action, **data})


def finish_reanalysis(db, eid=1):
    """발행 이후를 다루는 테스트에서 판단·필수 분석·재인계·가격 확인을 실제로 마친다."""
    from backend.quote_requests.service import review_item

    def payload():
        version, = db.execute("SELECT review_version FROM quote WHERE id=%s", (eid,)).fetchone()
        return dict(quote=eid, version=version)

    def advance(action, **data):
        version, = db.execute("SELECT version FROM quote WHERE id=%s", (eid,)).fetchone()
        service.change_status(db, dict(estimate=eid, version=version, action=action, **data))

    pending, = db.execute("SELECT reanalysis FROM quote WHERE id=%s", (eid,)).fetchone()
    decisions = [dict(item=p["item"], required=p["mandatory"]) for p in pending if p["state"] == "판단"]
    if decisions:
        advance("decide", decisions=decisions)
    targets = [p["item"] for p in decisions if p["required"]]
    if targets:
        for iid in targets:
            review_item(db, dict(payload(), item=iid, decision="완료"))
        service.create(db, payload())
    prices = targets + [p["item"] for p in pending if p["state"] == "가격"]
    if prices:
        advance("confirm_prices", items=prices)


def status(db, eid=1):
    return db.execute(f"SELECT {app.ESTIMATE_STATUS} FROM estimate e {app.LATEST_REVISION} WHERE e.id=%s", (eid,)).fetchone()[0]


@pytest.mark.parametrize("kit_width,kit_height,pcs_cell,kit_cell", [
    (60, 45, "50*40", "60*45"),
    (None, None, "", "50*40"),
])
def test_quote_single_sizes_round_trip(db, quote, kit_width, kit_height, pcs_cell, kit_cell):
    db.execute("DELETE FROM quote_item")
    app.update_item(db, {"quote": quote, "action": "create", "name": "단품", "array_none": True,
                         "width": 50, "height": 40, "kit_width": kit_width, "kit_height": kit_height})
    eid = app.estimates.draft_from_items(db, quote, record=app.record)
    rows = sheet_of(db, eid)["rows"]
    shown = values(rows, "array", "pcs_size", "kit_size", "pcs", "kit", "price")
    rows[0]["cells"].update(kit="10", price="5")
    rows[0]["manual"] = ["kit"]
    save(db, rows, eid)
    finish_reanalysis(db, eid)
    change(db, "complete", eid)

    # 제품이 바뀌어도 견적서에 적힌 크기를 복원해야 한다.
    db.execute("UPDATE product SET width=70,height=55 WHERE id=%s", (rows[0]["product"],))
    result = app.estimate_models(db, eid)
    notice, = result["notices"]
    assert notice.endswith("가로 50 (지금 70), 세로 40 (지금 55)")
    line, = result["models"]
    order_from(db, eid, {**line, "product": line["product_id"], "initial": line["spec"], "due_date": None})
    assert db.execute("""SELECT spec->'width',spec->'height',spec->'kit_width',spec->'kit_height',quantity
                         FROM order_model""").fetchone() == (50, 40, kit_width, kit_height, 10)
    assert shown == [("무", pcs_cell, kit_cell, "", "", "")]


def test_estimate_copies_products(db, request_items):
    kits = db.execute("SELECT count(*) FROM kit").fetchone()
    eid = app.estimates.draft_from_items(db, request_items, record=app.record)
    document = sheet_of(db, eid)
    today = db.execute("SELECT to_char(now() AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD')").fetchone()[0]
    assert document["head"] == {
        "date": today,
        "company": "테스트 전자",
        "person": "담당자",
        "contact": "",
        "valid_days": "3",
        "valid_off": False,
        "notice": "",
    }
    rows = document["rows"]
    assert values(rows, "model", "array", "pcs_size", "kit_size", "pcs", "kit", "price", "amount") == [
        ("단품", "무", "", "100*80", "", "", "", ""),
        ("배열", "2*3", "100*80", "170*210", "", "", "", ""),
        ("미정", "", "100*80", "", "", "", "", ""),
    ]
    assert values(rows, "material", "layers", "thickness", "cu_inner", "cu_outer", "silk", "finish") == [
        ("FR-4", "4", "2.0", "1oz", "", "흰색/x", "HASL")
    ] * 3
    assert all(line["spec"]["drill_holes"] == 98765 and "98765" not in json.dumps(line["cells"]) for line in rows)
    # 만든 뒤 제품과 요청을 고쳐도 그대로다.
    db.execute("UPDATE product SET thickness=1, name='바뀜'")
    db.execute("UPDATE quote_item SET array_none=false, array_cols=9, array_rows=9")
    assert sheet_of(db, eid) == document
    with pytest.raises(app.Conflict):
        app.estimates.draft_from_items(db, request_items, record=app.record)
    assert db.execute("SELECT count(*) FROM kit").fetchone() == kits
    db.execute("DELETE FROM quote_item")
    with pytest.raises(app.Conflict), db.transaction():
        app.estimates.draft_from_items(db, request_items, record=app.record)
    assert db.execute("SELECT count(*) FROM estimate").fetchone() == (1,)


@pytest.mark.parametrize(
    "rows, kits, amounts",
    [
        # PCS가 있으면 PCS로, 없으면 KIT로 계산한다.
        ([row(array="2*3", pcs=201, price=1000)], ["34"], ["201000"]),
        ([row(array="무", kit=200, price="1,000", manual=["kit"])], ["200"], ["200000"]),
        ([row(array="2 × 3", pcs=12, kit=9, price=0, manual=["kit"])], ["9"], ["0"]),
        # 숫자가 아니거나 빈 값은 미입력이다.
        ([row(array="2*3", pcs=12)], ["2"], [""]),
        ([row(pcs=12, price=5)], [""], ["60"]),
        ([row(array="0*3", pcs="약 10", price=5)], [""], [""]),
        ([row(array="무", pcs=3, price="별도 협의")], ["3"], [""]),
        ([row(array="무", pcs="1,20", price=5)], [""], [""]),
        ([row(array="무", pcs="1,200 EA", price=5)], ["1200"], ["6000"]),
        # 자동인 칸에 보낸 값은 쓰지 않고 직접 적은 공급가액은 지킨다.
        ([row(array="무", pcs=3, kit=99, price=5, amount=1)], ["3"], ["15"]),
        ([row(pcs=201, price=1000, amount=190000, manual=["amount"])], [""], ["190000"]),
        # 별도 비용 행
        ([row(model="운송비", amount=50000, manual=["amount"], fee=True)], [""], ["50000"]),
        # 단가만 병합하면 KIT 수가 같을 때만 한 번 계산한다.
        (
            [row(array="무", pcs=10, price=7), row(["price", "amount"], array="2*1", pcs=20)],
            ["10", "10"],
            ["70", ""],
        ),
        ([row(array="무", pcs=10, price=7), row(["price", "amount"], array="무", pcs=20)], ["10", "20"], ["", ""]),
        # 공급가액만 병합하면 줄마다 계산한 값을 더한다.
        ([row(pcs=10, price=7), row(["amount"], pcs=20, price=1)], ["", ""], ["90", ""]),
        # KIT만 병합하면 필요한 수 가운데 큰 값을 쓴다.
        ([row(array="무", pcs=10), row(["kit"], array="2*1", pcs=50)], ["25", ""], ["", ""]),
    ],
)
def test_amounts(rows, kits, amounts):
    saved = sheet.read_rows(rows)
    assert values(saved, "kit", "amount") == list(zip(kits, amounts))


def combo_rows(**top):
    manual = top.pop("manual", ())
    shared = ["array", "kit_size", "kit"]
    return [
        row(model="제어", pcs=200, combo=1, own="2*1", manual=manual, **top),
        row(shared, model="통신", pcs=100, combo=1, own="1*1"),
    ]


def test_combo_shares_kit(db, request_items):
    app.estimates.draft_from_items(db, request_items, record=app.record)
    keys = ("array", "kit_size", "kit")
    assert values(save(db, combo_rows()), *keys) == [("2종조합", "", "100"), ("", "", "")]
    # KIT를 직접 적으면 그 값을, 지우면 계산한 값을 쓴다.
    saved = save(db, combo_rows(kit=120, kit_size="180*40", manual=["kit"]))
    assert values(saved, *keys)[0] == ("2종조합", "180*40", "120")
    assert values(save(db, combo_rows()), "kit")[0] == ("100",)
    # 단가를 병합하면 KIT 수에 한 번만 곱한다.
    rows = combo_rows(price=5000)
    rows[1]["merged"] += ["price", "amount"]
    assert values(save(db, rows), "price", "amount") == [("5000", "500000"), ("", "")]
    rows.append(row(model="센서", pcs=1, combo=1))
    with pytest.raises(ValueError):
        save(db, rows)
    rows[2]["merged"] = ["array", "kit_size", "kit"]
    # 조합에 셋째 품목을 추가했다. 공통 단가를 두 품목에만 적용할 수 없다.
    with pytest.raises(app.Invalid):
        save(db, rows)
    rows[2]["merged"] += ["price", "amount"]
    assert values(save(db, rows), "array", "kit")[0] == ("3종조합", "")


@pytest.mark.parametrize(
    "rows",
    [
        [row(["note"], model="첫 줄")],
        [row(model="가"), row(["model"])],
        [row(model="가", note="위"), row(["note"], note="덮인 칸의 값")],
        [row(price=1), row(["price"])],
        [row(model="가", combo=1)],
        [row(model="가", combo=1), row(model="나", combo=1)],
        combo_rows() + [row(["kit"], model="다")],
        [row(model="가")] + combo_rows() + [row(model="나")] + combo_rows(),
        [row(model="운송비", fee=True), row(["note"], model="가")],
        [row(model="운송비", pcs=1, fee=True)],
        [row(model="가", kit="", manual=["kit"])],
        [row(model="가", manual=["pcs"])],
        [row(model="가", product=2)],
        [row(model="가", product=99)],
        [row(model="가", format={"model": {"color": "#fff"}})],
        [row(model="가", format={"model": {"background": "red"}})],
        [row(unknown="가")],
        [{"cells": {"model": 1}}],
        [{"merged": []}],
        ["가"],
        "가",
    ],
)
def test_rejected_rows(db, request_items, rows):
    app.estimates.draft_from_items(db, request_items, record=app.record)
    before = db.execute("SELECT version,sheet FROM estimate").fetchall()
    with pytest.raises((ValueError, KeyError)):
        save(db, rows)
    assert db.execute("SELECT version,sheet FROM estimate").fetchall() == before


def test_sheet_limits(db, request_items):
    app.estimates.draft_from_items(db, request_items, record=app.record)
    line = row(model="가")
    assert len(save(db, [line] * 300)) == 300
    with pytest.raises(app.Invalid, match="300줄"):
        save(db, [line] * 301)
    assert values(save(db, [row(model="가" * 300)], notice="나" * 200), "model") == [("가" * 300,)]
    with pytest.raises(app.Invalid, match="300자"):
        save(db, [row(model="가" * 301)])
    for head in ({"notice": "나" * 201}, {"valid_days": "사흘"}, {"date": "2027-02-30"}, {"valid_off": 1}, {"person": None}):
        with pytest.raises((ValueError, TypeError)):
            save(db, [line], **head)
    # 빈 줄은 저장하지 않고 병합과 메모가 있는 줄은 남긴다.
    blank = row()
    kept = save(db, [blank, line, blank, blank, row(["note"]), row(memo="확인"), blank], date="", valid_off=True)
    assert len(kept) == 4
    assert kept[3]["memo"] == "확인"
    assert sheet_of(db)["head"]["valid_off"] is True


def test_concurrent_saves(db, request_items, web):
    app.estimates.draft_from_items(db, request_items, record=app.record)
    head = sheet_of(db)["head"]
    version, = db.execute("SELECT version FROM quote WHERE id=1").fetchone()
    changes = [{"estimate": 1, "version": version, "head": head, "rows": [row(model=name)]} for name in ("먼저", "나중")]
    assert simultaneous(web + "/estimate-sheet", *changes) == [204, 409]
    assert db.execute("SELECT version FROM estimate").fetchone() == (version + 1,)
    assert post(web + "/estimate-sheet", dict(changes[0], version=version + 1)) == 204
    assert post(web + "/estimate-sheet", dict(changes[0], version=version + 2, rows=[row(["note"])])) == 400
    # 키트 견적서용 저장으로는 바꿀 수 없다.
    assert post(web + "/prices", {"estimate": 1, "version": 3, "lines": [{}]}) == 409


def priced(**cells):
    return [row(model="단품", array="무", kit=200, price=1000, manual=["kit"], **cells)]


def test_complete_needs_every_value(db, request_items):
    app.estimates.draft_from_items(db, request_items, record=app.record)
    # 제품만 넣은 견적서에는 수량이 없다.
    with pytest.raises(app.Invalid, match="1번 줄 수량, 2번 줄 수량, 3번 줄 수량"):
        change(db, "complete")
    rows = [
        row(model="단품", array="무", kit=150, price=1000, manual=["kit"]),
        row(model="빈 수량", price=5),
        row(model="운송비", amount=50000, manual=["amount"], fee=True),
    ]
    for line, message in (
        (rows[1], "2번 줄 수량"),
        (row(model="0개", price=5, pcs=0), "2번 줄 수량"),
        (row(model="빈 단가", pcs=3, amount=7, manual=["amount"]), "2번 줄 단가"),
        (row(model="빈 비용", fee=True), "2번 줄 공급가액"),
    ):
        save(db, [rows[0], line, rows[2]])
        with pytest.raises(app.Invalid, match=message):
            finish_reanalysis(db)
            change(db, "complete")
    save(db, [])
    with pytest.raises(app.Invalid, match="품목"):
        change(db, "complete")
    assert status(db) == "작성 중"
    save(db, [rows[0], rows[2]])
    finish_reanalysis(db)
    change(db, "complete")
    assert status(db) == "발행 완료"


def test_revisions(db, request_items):
    eid = app.estimates.draft_from_items(db, request_items, record=app.record)
    assert status(db) == "견적 대기"
    save(db, priced(note="첫 번째"))
    assert status(db) == "작성 중"
    with pytest.raises(app.Conflict):
        change(db, "send")
    finish_reanalysis(db)
    change(db, "complete")
    first = sheet_of(db)
    for action in ("complete", "cancel", "resume", "discard"):
        with pytest.raises(app.Conflict):
            change(db, action)
    with pytest.raises(app.Conflict, match="완료 상태"):
        save(db, priced(note="완료 뒤"))
    # 새 리비전을 버리면 앞 리비전의 내용과 상태로 돌아간다.
    change(db, "revise")
    save(db, priced(note="버릴 내용"))
    assert status(db) == "작성 중"
    with pytest.raises(app.Conflict):
        change(db, "cancel")
    change(db, "discard")
    assert (status(db), sheet_of(db)) == ("발행 완료", first)
    change(db, "send")
    assert status(db) == "발송 완료"
    with pytest.raises(app.Conflict):
        change(db, "cancel")
    change(db, "revise")
    change(db, "discard")
    assert status(db) == "발송 완료"
    change(db, "revise")
    save(db, priced(note="두 번째"))
    finish_reanalysis(db)
    change(db, "complete")
    assert status(db) == "발행 완료"
    kept = db.execute("SELECT revision,sheet,sent IS NOT NULL FROM estimate_revision ORDER BY revision").fetchall()
    assert kept == [(1, first, True), (2, sheet_of(db), False)]
    assert values(kept[1][1]["rows"], "note") == [("두 번째",)]
    # 발행 전후와 관계없이 삭제할 수 없다.
    info = app.deletion_info(db, "estimates", eid)
    assert "삭제할 수 없습니다" in info["blocked"]
    assert app.delete_record(db, "estimates", eid, 3)[0] == 409
    assert app.create_estimate(db, {"copy": eid}) == 2
    assert status(db, 2) == "작성 중"
    source, = sheet_of(db)["rows"]
    copied, = sheet_of(db, 2)["rows"]
    for key in ("quote_item", "price_id"):
        assert source.pop(key) != copied.pop(key)
    assert source == copied
    # 저장하지 않은 복사본도 값이 모두 있으면 바로 발행할 수 있다.
    finish_reanalysis(db, 2)
    change(db, "complete", 2)
    assert app.delete_record(db, "estimates", 2, 1)[0] == 409
    assert app.delete_record(db, "estimates", 2, 2)[0] == 409
    with pytest.raises(ValueError):
        change(db, "unknown")


def test_cancel_and_resume(db, request_items, web):
    app.estimates.draft_from_items(db, request_items, record=app.record)

    def quote_status():
        with urlopen(web + "/data", timeout=5) as response:
            return json.load(response)[0]["status"]

    original = sheet_of(db)
    change(db, "cancel")
    assert (status(db), quote_status()) == ("취소", "취소")
    for action in ("cancel", "complete", "revise", "discard", "send"):
        with pytest.raises(app.Conflict):
            change(db, action)
    with pytest.raises(app.Conflict, match="취소 상태"):
        save(db, priced())
    with pytest.raises(app.Conflict):
        app.set_canceled(db, {"quote": request_items, "canceled": True, "reason": "중복"})
    change(db, "resume")
    assert (status(db), quote_status(), sheet_of(db)) == ("견적 대기", "견적 대기", original)
    save(db, priced())
    change(db, "cancel")
    change(db, "resume")
    assert status(db) == "작성 중"


def test_simultaneous_status_changes(db, request_items, web):
    app.estimates.draft_from_items(db, request_items, record=app.record)
    save(db, priced())

    finish_reanalysis(db)
    base, = db.execute("SELECT version FROM quote WHERE id=1").fetchone()

    def ask(action, version):
        return {"estimate": 1, "action": action, "version": base + version - 2, "revision": 1}

    url = web + "/estimate-status"
    assert simultaneous(url, ask("complete", 2), ask("complete", 2)) == [204, 409]
    assert simultaneous(url, ask("send", 3), ask("send", 3)) == [204, 409]
    assert post(url, ask("revise", 3)) == 409
    assert simultaneous(url, ask("revise", 4), ask("revise", 4)) == [204, 409]
    assert db.execute("SELECT revision FROM estimate_revision").fetchall() == [(1,)]
    # 다른 화면에서 저장한 내용을 확인하지 않고 완료하지 못한다.
    save(db, priced(note="나중"))
    assert post(url, ask("complete", 5)) == 409
    assert post(url, {"estimate": 1, "action": "complete"}) == 400
    assert post(url, {"estimate": 9, "action": "complete", "version": 1}) == 409


def unsending(revision=1, **data):
    """선택한 발신 기록 번호와 화면에서 확인한 발주를 보낸다."""
    return {"estimate": 1, "action": "unsend", "revision": revision, "send_id": revision, "orders": [], "reason": "잘못 누름", **data}


def undo(db, revision=1, reason="잘못 누름"):
    """지금 있는 것을 모두 본 화면에서 되돌린다."""
    sid, = db.execute("""SELECT id FROM quote_send s WHERE revision=%s
                         AND NOT EXISTS(SELECT 1 FROM quote_unsend u WHERE u.send_id=s.id)
                         ORDER BY id DESC LIMIT 1""", (revision,)).fetchone()
    orders = [oid for oid, in db.execute("SELECT DISTINCT order_id FROM order_model WHERE revision=%s", (revision,))]
    with db.transaction():
        app.change_status(db, unsending(revision, send_id=sid, orders=orders, reason=reason))


def undone(db):
    return db.execute("SELECT revision,reason FROM estimate_unsend ORDER BY id").fetchall()


def test_undo_send(db, request_items):
    """되돌리면 상태와 발주로 불러올 리비전이 남은 기록을 따른다. 내용, 리비전 번호, 완료 시각, 버전은 그대로다."""
    app.estimates.draft_from_items(db, request_items, record=app.record)
    save(db, priced(note="첫 번째"))
    finish_reanalysis(db)
    for action in ("complete", "send", "revise"):
        change(db, action)
    save(db, priced(note="두 번째"))
    finish_reanalysis(db)
    change(db, "complete")
    chosen = lambda: {line["revision"] for line in app.estimate_models(db, 1)["models"]}  # noqa: E731
    kept = lambda: (db.execute("SELECT id,number,sheet FROM estimate").fetchall(), db.execute("SELECT revision,sheet,specs,completed FROM estimate_revision ORDER BY 1").fetchall())  # noqa: E731
    before = kept()
    assert chosen() == {1}
    undo(db)
    assert (chosen(), status(db), kept(), undone(db)) == ({2}, "발행 완료", before, [(1, "잘못 누름")])
    # 다시 보내고 또 되돌려도 앞의 사유가 남는다.
    change(db, "send")
    db.execute("UPDATE quote_send SET sent='2026-01-02 09:00' WHERE revision=2")
    assert (chosen(), status(db)) == ({2}, "발송 완료")
    for wrong, error, why in (({"reason": " "}, app.Invalid, "되돌리는 사유를 적어"), ({"reason": "가" * 301}, app.Invalid, "300자"), ({"revision": 1}, app.Conflict, "먼저 바꿨습니다"),
                              ({"revision": 3}, app.Conflict, "발행본"), ({"send_id": 1}, app.Conflict, "먼저 바꿨습니다"),
                              ({"revision": "2"}, app.Conflict, ""), ({"revision": True}, app.Conflict, ""), ({"send_id": None}, ValueError, ""), ({"send_id": False}, ValueError, ""),
                              ({"send_id": -1}, app.Conflict, ""), ({"orders": None}, ValueError, ""), ({"orders": ["1"]}, ValueError, ""), ({"estimate": 9}, app.Conflict, "견적")):
        with pytest.raises(error, match=why or None):
            app.change_status(db, {**unsending(2), **wrong})
    assert undone(db) == [(1, "잘못 누름")] and status(db) == "발송 완료"
    undo(db, 2, " 다른 곳에 보냄 ")
    change(db, "send")
    undo(db, 2, "또 잘못 누름")
    assert undone(db) == [(1, "잘못 누름"), (2, "다른 곳에 보냄"), (2, "또 잘못 누름")] and status(db) == "발행 완료"
    assert db.execute("SELECT to_char(sent,'HH24:MI'),undone>sent FROM estimate_unsend WHERE id=2").fetchone() == ("09:00", True)
    # 모두 되돌려도 보냈던 견적서는 삭제하지 못한다.
    info = app.deletion_info(db, "estimates", 1)
    assert "삭제할 수 없습니다" in info["blocked"] and app.delete_record(db, "estimates", 1, info["count"])[0] == 409
    # 다른 리비전의 발신 기록은 그대로다.
    change(db, "send", revision=1)
    change(db, "send", revision=2)
    undo(db, 1)
    assert db.execute("SELECT revision FROM estimate_revision WHERE sent IS NOT NULL").fetchall() == [(2,)] and status(db) == "발송 완료"


def test_undo_the_seen_send(db, request_items):
    """다시 보낸 때가 처음과 같은 초여도, 처음 발신을 본 화면의 요청이 새 발신을 지우지 않는다."""
    app.estimates.draft_from_items(db, request_items, record=app.record)
    save(db, priced())
    finish_reanalysis(db)
    for action, part in (("complete", None), ("send", ".069445"), ("unsend", None), ("send", ".133753")):
        undo(db) if action == "unsend" else change(db, action)
        if part:
            db.execute("UPDATE quote_send SET sent=%s WHERE id=(SELECT max(id) FROM quote_send)", ("2026-01-02 09:00:10" + part,))
    before = snapshot(db)
    with pytest.raises(app.Conflict, match="먼저 바꿨습니다"):
        app.change_status(db, unsending())
    assert snapshot(db) == before and status(db) == "발송 완료"
    app.change_status(db, unsending(send_id=2))
    assert status(db) == "발행 완료" and len(undone(db)) == 2


@pytest.fixture
def sent_twice(db, request_items):
    """리비전 1과 2를 모두 보낸 견적서 1. 주어진 연결과 리비전으로 발주를 올리는 함수를 돌려준다."""
    app.estimates.draft_from_items(db, request_items, record=app.record)
    save(db, priced())
    finish_reanalysis(db)
    for action in ("complete", "send", "revise", "complete", "send"):
        change(db, action)
    line, *_ = app.estimate_models(db, 1)["models"]
    return lambda to, revision: order_from(to, 1, {**line, "revision": revision, "product": line["product_id"], "initial": line["spec"], "due_date": None})


def test_undo_with_new_orders(db, sent_twice, web):
    """화면에서 못 본 발주가 있으면 바꾸지 않고 지금의 발주를 모두 돌려준다. 다른 리비전의 발주와 그사이 없어진 발주는 막지 않는다."""
    sent_twice(db, 2)
    sent_twice(db, 1)
    sent_twice(db, 1)
    numbers = dict(db.execute("SELECT id,number FROM sales_order").fetchall())
    before = snapshot(db)
    for seen, added in (([], [3, 2]), ([2], [3]), ([1, 3], [2])):
        with pytest.raises(app.Conflict) as refused:
            app.change_status(db, unsending(orders=seen))
        assert str(refused.value) == f"이 리비전으로 올린 발주가 더 있어 되돌리지 않았습니다: {', '.join(numbers[oid] for oid in added)}. 발주 번호를 확인하고 다시 눌러 주세요."
        assert refused.value.more == {"orders": [{"id": oid, "number": numbers[oid]} for oid in (3, 2)]}
    assert snapshot(db) == before
    assert post(web + "/estimate-status", unsending(orders=[2])) == 409
    app.change_status(db, unsending(orders=[2, 3, 99]))
    assert undone(db) == [(1, "잘못 누름")]


@pytest.mark.parametrize("first", ["발주", "되돌리기"])
def test_undo_and_order_together(db, sent_twice, first):
    """발주를 올리는 중이면 끝나기를 기다렸다가 그 발주를 알리고, 되돌리는 중이면 발주가 기다렸다가 그대로 올라간다."""
    def undo_now(to):
        try:
            with to.transaction():
                app.change_status(to, unsending())
        except app.Conflict as error:
            return error.more["orders"]

    steps = [lambda to: sent_twice(to, 1), undo_now]
    if first == "되돌리기":
        steps.reverse()
    with database.connect() as ahead, database.connect() as behind, ThreadPoolExecutor(1) as pool:
        # 열린 트랜잭션이 있어야 뒤의 것이 앞의 커밋을 기다린다.
        ahead.execute("SELECT 1")
        steps[0](ahead)
        waiting = pool.submit(steps[1], behind)
        while not db.execute("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid)))", (ahead.info.backend_pid,)).fetchone()[0]:
            assert not waiting.done()
        ahead.commit()
        answer = waiting.result(timeout=10)
    (oid, number), = db.execute("SELECT id,number FROM sales_order").fetchall()
    assert answer == ([{"id": oid, "number": number}] if first == "발주" else oid)
    assert undone(db) == ([] if first == "발주" else [(1, "잘못 누름")])


def test_undo_with_others(db, request_items, web):
    """둘이 함께 되돌리면 하나만 되고 이력도 하나다. 새 리비전을 적던 다른 화면의 저장은 막지 않고, 올린 발주는 그대로다."""
    app.estimates.draft_from_items(db, request_items, record=app.record)
    save(db, priced())
    finish_reanalysis(db)
    for action in ("complete", "send"):
        change(db, action)
    line, *_ = app.estimate_models(db, 1)["models"]
    order_from(db, 1, {**line, "product": line["product_id"], "initial": line["spec"], "due_date": None})
    models = db.execute("SELECT * FROM order_model").fetchall()
    change(db, "revise")
    version, document = db.execute("SELECT version,sheet FROM estimate").fetchone()
    ask, sent = unsending(orders=[1]), db.execute("SELECT to_char(sent,'YYYY-MM-DD HH24:MI:SS') FROM estimate_revision").fetchone()[0]
    assert simultaneous(web + "/estimate-status", ask, ask) == [204, 409]
    assert undone(db) == [(1, "잘못 누름")] and db.execute("SELECT * FROM order_model").fetchall() == models
    assert db.execute("SELECT related_id::int FROM business_history WHERE action='unsend'").fetchall() == db.execute("SELECT id FROM estimate_unsend").fetchall()
    assert post(web + "/estimate-sheet", {"estimate": 1, "version": version, "head": document["head"], "rows": priced(note="적던 값")}) == 204
    assert post(web + "/estimate-status", {**ask, "reason": None}) == 400
    with urlopen(web + "/products", timeout=5) as response:
        line, = json.load(response)["unsends"]
    assert (line["revision"], line["sent"], line["reason"]) == (1, sent, "잘못 누름")


def test_revisions_keep_sheets(db, request_items, web):
    app.estimates.draft_from_items(db, request_items, record=app.record)
    ids = dict(db.execute("SELECT name,id FROM product"))
    rows = [
        row(model="단품", product=ids["단품"], array="무", kit=150, price=1000, manual=["kit"]),
        row(model="배열", pcs=201, price=1000, amount=190000, manual=["amount"], memo="내부 메모"),
        row(model="운송비", amount=50000, manual=["amount"], fee=True),
    ]
    save(db, rows)
    finish_reanalysis(db)
    for action in ("complete", "revise", "complete"):
        change(db, action)
    copied = sheet_of(db)
    change(db, "revise")
    save(db, [row(model="바뀐 견적")])
    assert values(copied["rows"], "amount") == [("150000",), ("190000",), ("50000",)]
    with urlopen(web + "/products", timeout=5) as response:
        catalog = json.load(response)
    assert [(line["revision"], line["sheet"] == copied) for line in catalog["revisions"]] == [(2, True), (1, True)]


def test_kit_estimate_status(db, kit_estimate):
    assert status(db, kit_estimate) == "견적 대기"
    version, = db.execute("SELECT version FROM quote WHERE id=%s", (kit_estimate,)).fetchone()
    db.execute("UPDATE estimate_item SET price=15")
    lines = [{"kit_id": kid, "quantity": n, "price": 15}
             for kid, n in db.execute("SELECT kit_id,quantity FROM estimate_item ORDER BY id")]
    app.save_prices(db, {"estimate": kit_estimate, "version": version, "lines": lines})
    assert status(db, kit_estimate) == "작성 중"
    with pytest.raises(ValueError):
        change(db, "complete", kit_estimate)
    with pytest.raises(app.Conflict):
        app.create_estimate(db, {"copy": kit_estimate})
    change(db, "cancel", kit_estimate)
    with pytest.raises(app.Conflict):
        app.save_prices(db, {"estimate": kit_estimate, "version": version + 1, "lines": lines})
    change(db, "resume", kit_estimate)
    order_from(db, kit_estimate, model("제어", product=1))
    assert status(db, kit_estimate) == "발행 완료"
    for action in ("cancel", "send", "revise"):
        with pytest.raises(app.Conflict):
            change(db, action, kit_estimate)


def test_service_without_request(db, request_items):
    """웹 요청 없이 만들기부터 삭제 거절까지 부른다. 이력 함수를 넘기지 않으면 이력을 남기지 않는다."""
    def change(action):
        version, = db.execute("SELECT version FROM estimate WHERE id=%s", (eid,)).fetchone()
        service.change_status(db, {"estimate": eid, "action": action, "version": version})

    eid = service.draft_from_items(db, request_items)
    current, = db.execute("SELECT version FROM quote WHERE id=%s", (eid,)).fetchone()
    lines = [row(model="가", pcs=2, price=50)]
    service.save_sheet(db, {"estimate": eid, "version": current, **sheet_of(db, eid), "rows": lines})
    mid, = db.execute("INSERT INTO mail(sender,title) VALUES ('합성','이을 메일') RETURNING id").fetchone()
    version = service.link_mail(db, {"estimate": eid, "action": "link", "mail": mid, "note": " 참고 "})
    finish_reanalysis(db, eid)
    for action in ("complete", "revise", "discard"):
        change(action)
    assert service.models(db, eid)["models"][0]["spec"]["name"] == "가"
    assert service.copy(db, eid) == eid + 1
    # 통합 조회와 삭제 확인은 호출자가 정한 cursor의 모양을 따르지 않는다.
    for factory in (tuple_row, dict_row):
        db.row_factory = factory
        found, info = service.catalog(db), service.deletion_info(db, eid)
        db.row_factory = tuple_row
        assert list(found) == ["estimates", "price_reviews", "estimate_map", "revisions", "sends", "unsends", "mails", "lines"]
        assert [(item["id"], item["status"]) for item in found["estimates"]] == [(eid + 1, "작성 중"), (eid, "발행 완료")]
        assert [(item["mid"], item["note"], item["version"]) for item in found["mails"] if item["mid"] == mid] == [(mid, "참고", version)]
        assert info["links"] == [] and info["count"] == 1 and "blocked" in info
    assert service.delete_estimate(db, eid, 1) == (409, info)
    assert service.delete_estimate(db, eid, info["count"]) == (409, info)
    assert service.delete_estimate(db, 99, 2) == (404, {}) and service.deletion_info(db, 99) is None
    assert not db.execute("SELECT * FROM business_history").fetchall()


@pytest.mark.parametrize("path", ["/", "/next/"])
def test_history_failure_undoes_everything(db, request_items, kit_estimate, path):
    """이력을 남기지 못하면 견적서의 변경도 모두 취소한다. 이력을 다시 남길 수 있으면 같은 요청이 그대로 저장된다."""
    draft = app.create_estimate(db, {"customer": 1})
    received, canceled, completed, revised = (app.create_estimate(db, {"copy": draft}) for _ in range(4))
    db.execute("INSERT INTO mail(sender,title) VALUES ('합성','참고')")
    app.estimates.link_mail(db, dict(estimate=draft, action="link", mail=2, note="기존"))
    lines = [row(model="가", pcs=1, price=100)]
    for eid in (draft, completed, revised):
        save(db, lines, eid)
    change(db, "cancel", canceled)
    for target in (draft, completed, revised):
        finish_reanalysis(db, target)
    for action, eid in (("complete", completed), ("complete", revised), ("revise", revised)):
        change(db, action, eid)
    order_from(db, draft, model("발주한 보드", product=1))
    mid, = db.execute("INSERT INTO mail(sender,title) VALUES ('합성','이을 메일') RETURNING id").fetchone()
    actor = identity.Actor("tester", "검사자", {"estimates"})
    desk = app.create_app(path, user_provider=lambda: actor).test_client()
    desk.environ_base["HTTP_X_QUOTE_IDENTITY"] = "unified-v1"

    def rows():
        kept = snapshot(db)
        kept.pop("sequences")  # 되돌려도 다음 번호는 건너뛴다.
        return kept

    def versions():
        return dict(db.execute("SELECT id,version FROM estimate"))

    def linked():
        return db.execute("SELECT xmin::text FROM quote_mail WHERE quote_id=%s AND mid=2", (draft,)).fetchone()[0]

    def delete(eid, count):
        return desk.delete(f"{path}records/estimates/{eid}", headers={"X-Item-Count": str(count)})

    def state(action, eid):
        return "estimate-status", lambda: {"estimate": eid, "version": versions()[eid], "action": action, "reason": "중복", "revision": 1}, action

    prices = [{"kit_id": kid, "quantity": 5, "price": 10}
              for kid, in db.execute("SELECT kit_id FROM estimate_item WHERE estimate_id=%s ORDER BY id", (kit_estimate,))]
    head = sheet_of(db, draft)["head"]
    changes = [
        ("estimates", lambda: {"customer": 1}, "create"),
        ("estimates", lambda: {"customer": 1}, "create"),
        ("estimates", lambda: {"copy": draft}, "copy"),
        ("estimates", lambda: {"order_models": [1]}, "create"),
        ("estimate-sheet", lambda: {"estimate": draft, "version": versions()[draft], "head": head, "rows": [row(model="나", pcs=2, price=3)]}, "sheet"),
        ("prices", lambda: {"estimate": kit_estimate, "version": versions()[kit_estimate], "lines": prices}, "prices"),
        ("estimate-mails", lambda: {"estimate": draft, "action": "link", "mail": mid, "note": "새로"}, "mail_link"),
        ("estimate-mails", lambda: {"estimate": draft, "action": "update", "mail": 2, "version": linked(), "note": "고침"}, "mail_note"),
        ("estimate-mails", lambda: {"estimate": draft, "action": "remove", "mail": 2, "version": linked()}, "mail_remove"),
        state("resume", canceled),
        state("cancel", received),
        state("send", completed),
        state("revise", completed),
        state("discard", revised),
        state("complete", draft),
    ]
    db.execute("CREATE FUNCTION reject_history() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION '합성'; END $$")
    db.execute("CREATE TRIGGER reject_history BEFORE INSERT ON business_history FOR EACH ROW EXECUTE FUNCTION reject_history()")
    before = rows()
    for resource, data, _ in changes:
        data = data()
        response = desk.post(path + resource, json=data)
        assert (response.status_code, response.json) == (500, {"message": "업무 이력을 저장하지 못했습니다."}), (resource, data)
        assert rows() == before, (resource, data)
    # 삭제는 이력을 쓰기 전에 거절한다.
    assert delete(canceled, 3).status_code == 409 and rows() == before
    db.execute("DROP TRIGGER reject_history ON business_history")
    for resource, data, action in changes:
        if action == "complete":
            finish_reanalysis(db, draft)
        data = data()
        response = desk.post(path + resource, json=data)
        assert response.status_code == (201 if resource == "estimates" else 204), (resource, data, response.json)
    assert delete(canceled, 3).status_code == 409
    expected = [action for *_, action in changes]
    expected.insert(expected.index("copy"), "analysis_inherit")
    assert [action for action, in db.execute("SELECT action FROM business_history ORDER BY id")] == expected


def test_products_in_sheets_are_kept(db, request_items):
    eid = app.estimates.draft_from_items(db, request_items, record=app.record)
    pid = db.execute("SELECT id FROM product WHERE name='단품'").fetchone()[0]
    db.execute("DELETE FROM quote_item")
    assert app.delete_record(db, "products", pid, 0)[1]["links"] == [{"kind": "estimates", "id": eid}]
    assert app.delete_record(db, "estimates", eid, 2)[0] == 409
    assert app.delete_record(db, "estimates", eid, 3)[0] == 409
    assert app.delete_record(db, "products", pid, 0)[0] == 409


def test_products_in_revisions_are_kept(db, request_items):
    eid = app.estimates.draft_from_items(db, request_items, record=app.record)
    pid = db.execute("SELECT id FROM product WHERE name='단품'").fetchone()[0]
    db.execute("DELETE FROM quote_item")
    save(db, [dict(line, product=pid) for line in priced()])
    finish_reanalysis(db)
    change(db, "complete")
    change(db, "revise")
    save(db, priced())
    assert app.delete_record(db, "products", pid, 0)[1]["links"] == [{"kind": "estimates", "id": eid}]


OLD_SPECS = {
    "material": "FR-4", "layers": 4, "thickness": 2, "cu_inner": "1", "cu_outer": "H", "psr_top": "파랑",
    "psr_bottom": "파랑", "silk_top": "흰색", "silk_bottom": "x", "finish": "HASL", "width": 100.0, "height": 80.5,
    "array_none": False, "array_cols": None, "array_rows": None,
}


def test_existing_estimates_become_sheets(empty_database, migrate):
    migrate("0004")
    with psycopg.connect(empty_database, autocommit=True) as db:
        db.execute("INSERT INTO customer(name) VALUES ('기존 고객')")
        db.execute("INSERT INTO mail(sender, sender_company_id) VALUES ('보낸 사람', 1)")
        db.execute("INSERT INTO quote(mid, customer_id, number) VALUES (1, 1, 'Q2612220001')")
        db.execute("INSERT INTO kit(customer_id, name, cols, rows) VALUES (1, '기존 키트', 1, 1)")
        for n in (1, 2):
            db.execute("""INSERT INTO estimate(quote_id, number, created, version)
                          VALUES (1, %s, '2026-12-22 15:00+00', 4)""", (f"E-261223000{n}",))
        kit_line = "(1, 10, 3, 'K-0001', '기존 키트', '1×1', '[{\"product\": 1, \"quantity\": 1}]')"
        db.execute(f"INSERT INTO estimate_item(estimate_id, kit_id, quantity, price, code, name, composition, parts) VALUES (2, {kit_line[1:]}")
        lines = (
            ("단품", 200, 1000, {"array_none": True, "kit_width": None, "kit_height": None}),
            ("배열", 201, 0, {"array_cols": 2, "array_rows": 3, "kit_width": 170, "kit_height": 210}),
            ("예전 형식", 5, None, {"thickness": 0.25, "psr_bottom": None, "cu_inner": None}),
            ("조합 가", 200, 5, {"array_cols": 2, "array_rows": 1, "combo": 7, "kit_width": 180, "kit_height": 40}),
            ("조합 나", 100, 6, {"array_none": True, "combo": 7, "kit_width": 180, "kit_height": 40}),
        )
        for pid, (name, quantity, price, specs) in enumerate(lines, 11):
            db.execute("""INSERT INTO estimate_item(estimate_id, quantity, price, code, name, parts, specs)
                          VALUES (1, %s, %s, 'P', %s, %s, %s)""",
                       (quantity, price, name, json.dumps([{"product": pid, "quantity": 1}]),
                        json.dumps({**OLD_SPECS, **specs})))
        db.execute("INSERT INTO sales_order(estimate_id, due_date) VALUES (1, '2027-01-20')")
        db.execute("""INSERT INTO sales_order_item(order_id, quantity, price, code, name, specs)
                      SELECT 1, quantity, coalesce(price, 9), code, name, specs FROM estimate_item WHERE estimate_id=1
                      ORDER BY id""")
        migrate("0005")
        # 수주한 뒤에 고쳐 저장한 견적서
        db.execute("INSERT INTO estimate(quote_id, number, version, sheet) SELECT 1, 'E-2612230003', 6, sheet FROM estimate WHERE id=1")
        db.execute("""INSERT INTO sales_order(estimate_id, due_date, sheet)
                      SELECT 3, '2027-02-01', jsonb_set(sheet, '{head,notice}', '"수주 때"') FROM estimate WHERE id=3""")
        db.execute("INSERT INTO estimate(quote_id, number, sheet) SELECT 1, 'E-2612230004', sheet FROM estimate WHERE id=1")
        migrate()
        assert [status(db, eid) for eid in (1, 2, 3, 4)] == ["발행 완료", "작성 중", "발행 완료", "작성 중"]
        assert db.execute("SELECT estimate_id, revision, sheet->'head'->>'notice' FROM estimate_revision ORDER BY 1, 2").fetchall() == [
            (1, 1, ""), (1, 2, ""), (3, 1, "수주 때"), (3, 2, "")]
        assert db.execute("SELECT count(*) FROM sales_order o JOIN estimate_revision r USING(estimate_id, revision) WHERE o.sheet=r.sheet").fetchone() == (2,)
        assert db.execute("SELECT count(*) FROM estimate e JOIN estimate_revision r ON r.estimate_id=e.id AND r.revision=2 WHERE e.sheet=r.sheet").fetchone() == (2,)
        document = sheet_of(db)
        assert document["head"] == {
            "date": "2026-12-23", "company": "기존 고객", "person": "보낸 사람", "contact": "",
            "valid_days": "3", "valid_off": False, "notice": "",
        }
        rows = document["rows"]
        assert values(rows, "model", "array", "pcs_size", "kit_size", "pcs", "kit", "price", "amount") == [
            ("단품", "무", "", "100*80.5", "", "200", "1000", "200000"),
            ("배열", "2*3", "100*80.5", "170*210", "201", "34", "0", "0"),
            ("예전 형식", "", "100*80.5", "", "5", "", "", ""),
            ("조합 가", "2종조합", "100*80.5", "180*40", "200", "100", "5", "1000"),
            ("조합 나", "", "100*80.5", "", "100", "", "6", "600"),
        ]
        assert values(rows, "thickness", "cu_inner", "cu_outer", "psr", "silk")[1:3] == [
            ("2.0", "1oz", "Hoz", "파랑", "흰색/x"),
            ("0.25", "", "Hoz", "파랑", "흰색/x"),
        ]
        assert [line["product"] for line in rows] == [11, 12, 13, 14, 15]
        # 옮긴 표는 지금 규칙으로 다시 계산해도 그대로다.
        assert sheet.read_rows(rows) == rows
        ordered = sheet_of(db, 1, "sales_order")["rows"]
        assert values(ordered, "amount") == [("200000",), ("0",), ("45",), ("1000",), ("600",)]
        assert sheet.read_rows(ordered) == ordered
        # 키트 견적서는 품목 그대로 남는다.
        assert sheet_of(db, 2) is None
        assert db.execute("SELECT estimate_id, kit_id, quantity, price FROM estimate_item").fetchall() == [(2, 1, 10, 3)]
        assert db.execute("SELECT count(*) FROM sales_order_item").fetchone() == (0,)
        assert db.execute("SELECT version FROM estimate ORDER BY id").fetchall() == [(4,), (4,), (6,), (1,)]


def test_item_details_survive_undo_and_issue(db, quote):
    db.execute("DELETE FROM quote_item")
    for thickness, via in [(1.6, "IVH"), (2, "Laser")]:
        app.update_item(db, dict(quote=quote, action="add", product=1, thickness=thickness, via=via))
    eid = app.estimates.draft_from_items(db, quote, record=app.record)
    rows = sheet_of(db, eid)["rows"]
    save(db, rows[1:], eid)
    db.execute("UPDATE product SET via='BVH',thickness=3 WHERE id=1")
    db.execute("DELETE FROM quote_item")
    for line in rows:
        line["spec"]["via"] = "위조"
        line["cells"].update(pcs="100", price="5000")
    save(db, rows, eid)
    finish_reanalysis(db, eid)
    change(db, "complete", eid)
    models = app.estimate_models(db, eid)["models"]
    assert [(m["spec"]["thickness"], m["spec"]["via"]) for m in models] == [(1.6, "IVH"), (2, "Laser")]
