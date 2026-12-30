"""견적요청 서비스와 HTTP 경로. 접수, 품목, 조합, 메모, 상태, 삭제의 규칙과 되돌리기."""
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from psycopg.rows import dict_row, tuple_row

import app
import identity
from backend.common.documents import Conflict
from conftest import seen
from database import connect
from backend.quote_requests import service
from test_permissions import snapshot
from test_transactions import post, simultaneous

pytestmark = pytest.mark.module


def client(*areas, path="/"):
    actor = identity.Actor("tester", "검사자", set(areas))
    desk = app.create_app(path, user_provider=lambda: actor).test_client()
    desk.environ_base["HTTP_X_QUOTE_IDENTITY"] = "unified-v1"
    return desk


def mails(db, count):
    return [row[0] for row in db.execute(
        "INSERT INTO mail(sender,title) SELECT '합성','요청' || n FROM generate_series(1,%s) n RETURNING id", (count,))]


def test_service_without_request(db, quote):
    """웹 요청 없이 접수부터 삭제까지 부른다. 이력 함수를 넘기지 않으면 이력을 남기지 않는다."""
    mid, = mails(db, 1)
    qid = service.receive(db, mid, 1)
    assert service.receive(db, mid, 2) == qid
    assert service.register(db, {"id": mid, "customer": "테스트 전자"}) is None
    service.update_item(db, {"quote": qid, "action": "create", "name": "새 제품", "layers": 2})
    service.update_item(db, {"quote": qid, "action": "add", "product": 1})
    service.update_item(db, {"quote": qid, "action": "add", "product": 3, "type": "수정"})
    # 목록은 호출자가 정한 cursor의 모양을 따르지 않는다.
    db.row_factory = dict_row
    items = [item for item in service.list_items(db) if item["quote_id"] == qid]
    db.row_factory = tuple_row
    assert [item["type"] for item in items] == ["신규", "반복", "수정"]
    assert [(item["array_cols"], item["array_rows"]) for item in items] == [(None, None), (1, 1), (1, 1)]
    first, second, third = (item["id"] for item in items)
    # 조합한 품목은 가장 먼저 추가한 품목의 자리에 붙는다.
    service.save_combo(db, {"quote": qid, "action": "create", "items": [first, third]})
    assert [item["id"] for item in service.list_items(db) if item["quote_id"] == qid] == [first, third, second]
    # 하나만 남은 조합은 풀린다.
    service.update_item(db, {"quote": qid, "action": "remove", "item": third})
    assert not db.execute("SELECT * FROM quote_combo").fetchall()
    service.save_memo(db, {"quote": qid, "memo": " 첫 줄\r\n둘째 줄 ", "before": ""})
    assert db.execute("SELECT memo FROM quote WHERE id=%s", (qid,)).fetchone() == ("첫 줄\n둘째 줄",)
    service.set_canceled(db, {"quote": qid, "canceled": True, "reason": "중복"})
    for change in (lambda: service.update_item(db, {"quote": qid, "action": "add", "product": 3}),
                   lambda: service.save_combo(db, {"quote": qid, "action": "create", "items": [first, second]}),
                   lambda: service.save_memo(db, {"quote": qid, "memo": "", "before": "첫 줄\n둘째 줄"})):
        with pytest.raises(Conflict, match="취소한 견적요청"):
            change()
    info = service.deletion_info(db, qid)
    assert info["count"] == 2 and info["blocked"]
    assert service.delete_quote(db, qid, 1) == service.delete_quote(db, qid, 2) == (409, info)
    assert not db.execute("SELECT * FROM business_history").fetchall()


@pytest.mark.parametrize("path", ["/", "/next/"])
def test_receiving_mail(db, quote, path):
    desk, url = client("quotes", path=path), path + "quotes"
    fresh, ordered, sent, other = mails(db, 4)
    db.execute("INSERT INTO sales_order(customer_id) VALUES (1)")
    db.execute("INSERT INTO order_mail(order_id,mid) VALUES (1,%s)", (ordered,))
    db.execute("UPDATE mailbox_entry SET sent=true WHERE mid=%s", (sent,))
    # 번호를 새로 만들어도, 이미 접수한 메일이어도 주소 없이 204다.
    for _ in range(2):
        response = desk.post(url, json={"id": fresh, "customer": "테스트 전자"})
        assert response.status_code == 204 and "Location" not in response.headers and not response.data
    assert db.execute("SELECT count(*) FROM quote WHERE mid=%s", (fresh,)).fetchone() == (1,)
    before = snapshot(db)
    response = desk.post(url, json={"id": ordered, "customer": "테스트 전자"})
    assert response.status_code == 409 and "이미 수주에 이어진 메일" in response.json["message"]
    for data in ({"id": sent, "customer": "테스트 전자"}, {"id": 999, "customer": "테스트 전자"},
                 {"id": ordered, "customer": "없는 고객사"}, {"id": ordered}, {"customer": "테스트 전자"},
                 *({"id": other, "customer": wrong} for wrong in (1.0, 1.5, True, False, None, {"id": 1}, [], [1]))):
        assert desk.post(url, json=data).status_code == 400
    assert snapshot(db) == before


def test_simultaneous_receipts(db, quote, web):
    """함께 접수해도 번호가 겹치지 않고, 같은 메일은 한 번만 접수한다."""
    first, *others = mails(db, 5)
    payloads = [{"id": mid, "customer": "테스트 전자"} for mid in (first, first, *others)]
    assert simultaneous(web + "/quotes", *payloads) == [204] * 6
    numbers = [number for number, in db.execute("SELECT number FROM quote ORDER BY number")]
    assert len(numbers) == len(set(numbers)) == 6
    assert [number[-4:] for number in numbers] == [f"{n:04}" for n in range(1, 7)]
    assert db.execute("SELECT count(*) FROM business_history WHERE action='receive'").fetchone() == (5,)


def test_different_receipts(db, quote, web):
    """같은 메일을 서로 다른 고객사로 함께 접수하면 하나만 성공이고, 다른 쪽에는 먼저 접수한 견적을 알린다. 같은 내용을 다시 보낸 것은 성공이다."""
    mid, = mails(db, 1)
    assert simultaneous(web + "/quotes", *({"id": mid, "customer": customer} for customer in (1, 2))) == [204, 409]
    (number, winner, name), = db.execute("SELECT number,customer_id,name FROM quote JOIN customer c ON c.id=customer_id WHERE mid=%s", (mid,)).fetchall()
    before, desk = snapshot(db), client("quotes")
    answer = desk.post("/quotes", json={"id": mid, "customer": 3 - winner})
    assert answer.status_code == 409 and number in answer.json["message"] and name in answer.json["message"]
    assert post(web + "/quotes", {"id": mid, "customer": winner}) == 204 and snapshot(db) == before
    assert db.execute("SELECT count(*) FROM business_history WHERE action='receive'").fetchone() == (1,)


@pytest.mark.parametrize("path", ["/", "/next/"])
def test_different_people(db, quote, path):
    """고객사가 같아도 담당자가 다르면 거절한다. 고르지 않은 것과 보낸 사람을 저장하려던 것도 견준다. 거절하면 담당자도 저장하지 않는다."""
    desk = client("quotes", path=path)
    kim, lee = (db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,%s,%s) RETURNING id", (name, name + "@example.test")).fetchone()[0] for name in ("kim", "lee"))
    register = lambda mid, **data: desk.post(path + "quotes", json={"id": mid, "customer": 1, **data}).status_code  # noqa: E731
    choices = {"없음": {}, "김": {"contact_id": kim}, "이": {"contact_id": lee}, "보낸 사람": {"contact": True}}
    for first in choices:
        mid, = mails(db, 1)
        db.execute("UPDATE mail SET sender_address=%s WHERE id=%s", (f"New{mid}@Example.test", mid))
        assert register(mid, **choices[first]) == 204
        before = snapshot(db)
        assert {name: register(mid, **data) for name, data in choices.items()} == {name: 204 if name == first else 409 for name in choices}
        assert snapshot(db) == before
    # 보낸 사람이 이미 저장된 담당자면 고른 것과 같고, 주소가 없는 메일에서는 고르지 않은 것과 같다.
    known, blank = mails(db, 2)
    db.execute("UPDATE mail SET sender_address=' KIM@example.test ' WHERE id=%s", (known,))
    assert [register(known, contact_id=kim), register(known, contact=True), register(known)] == [204, 204, 409]
    assert [register(blank, contact=True), register(blank, contact=True), register(blank)] == [204, 204, 204]


@pytest.mark.parametrize("path", ["/", "/next/"])
def test_cancel_reason(db, quote, path):
    """사유를 적어야 취소되고 재개하면 지운다. 이미 취소한 요청은 다시 취소할 수 없어 먼저 적은 사유가 남는다."""
    desk = client("quotes", path=path)

    def change(canceled, **data):
        response = desk.post(path + "quote-status", json={"quote": quote, "canceled": canceled, **data})
        return response.status_code, (response.get_json(silent=True) or {}).get("message", "")

    def saved():
        row, = desk.get(path + "messages/staff").json
        return row["status"], row["cancel_reason"]

    before = snapshot(db)
    # 창이 생기기 전에 열어 둔 화면은 사유 없이 보낸다.
    for data in ({}, {"reason": ""}, {"reason": " \r\n\t"}):
        assert change(True, **data) == (400, "취소 사유를 적어 주세요.")
    assert change(True, reason="가" * 301) == (400, "취소 사유는 300자까지 적을 수 있습니다.")
    for reason in (None, 3, ["중복"], "\0"):
        assert change(True, reason=reason)[0] == 400
    assert snapshot(db) == before and saved() == ("분석 중", "")
    first = "첫 줄\n<b>둘째</b> & 줄"
    assert change(True, reason=f" {first.replace(chr(10), chr(13) + chr(10))} ") == (204, "")
    assert saved() == ("취소", first)
    before = snapshot(db)
    for data in ({"reason": "나중 사유"}, {"reason": ""}, {}):
        assert change(True, **data) == (409, "이미 취소한 견적요청입니다. 새로고침해 확인해 주세요.")
    assert snapshot(db) == before
    # 이미 재개한 요청을 또 재개하면 전처럼 아무 일도 없다.
    for _ in range(2):
        assert change(False, reason="쓰지 않는 값") == (204, "") and saved() == ("분석 중", "")
    assert change(True, reason="가" * 300) == (204, "") and saved() == ("취소", "가" * 300)
    # 이력에는 취소와 재개만 남고 사유는 남지 않는다.
    history = db.execute("SELECT to_jsonb(h)::text FROM business_history h ORDER BY id").fetchall()
    assert [action for action, in db.execute("SELECT action FROM business_history ORDER BY id")] == ["cancel", "resume", "cancel"]
    assert not any("둘째" in row or "가가" in row for row, in history)


def test_simultaneous_cancels(db, quote, web):
    """두 화면에서 함께 취소하면 먼저 저장한 쪽의 사유만 남고 다른 쪽은 거절한다."""
    with ThreadPoolExecutor(1) as pool:
        with connect() as first:
            service.set_canceled(first, {"quote": quote, "canceled": True, "reason": "먼저"})
            late = pool.submit(post, web + "/quote-status", {"quote": quote, "canceled": True, "reason": "나중"})
            limit = time.monotonic() + 20
            while not db.execute("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid)))", (first.info.backend_pid,)).fetchone()[0]:
                assert not late.done() and time.monotonic() < limit
                time.sleep(.01)
        assert late.result(20) == 409
    assert db.execute("SELECT canceled,cancel_reason FROM quote").fetchone() == (True, "먼저")
    assert post(web + "/quote-status", {"quote": quote, "canceled": False}) == 204
    assert simultaneous(web + "/quote-status", *({"quote": quote, "canceled": True, "reason": f"사유 {n}"} for n in range(4))) == [204, 409, 409, 409]
    assert db.execute("SELECT action FROM business_history ORDER BY id").fetchall() == [("resume",), ("cancel",)]


@pytest.mark.parametrize("path", ["/", "/next/"])
def test_history_failure_undoes_everything(db, quote, path):
    mid, = mails(db, 1)
    app.update_item(db, {"quote": quote, "action": "create", "name": "셋째"})
    pid, = db.execute("INSERT INTO product(customer_id,code,name) VALUES (1,'ADD','추가할 제품') RETURNING id").fetchone()
    app.save_combo(db, {"quote": quote, "action": "create", "items": [1, 2]})
    db.execute("CREATE FUNCTION reject_history() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION '합성'; END $$")
    db.execute("CREATE TRIGGER reject_history BEFORE INSERT ON business_history FOR EACH ROW EXECUTE FUNCTION reject_history()")
    desk = client("quotes", "products", path=path)
    changes = [("quotes", dict(id=mid, customer="테스트 전자")),
               ("quote-items", dict(quote=quote, action="add", product=pid)),
               ("quote-items", dict(quote=quote, action="create", name="새 제품")),
               ("quote-items", dict(quote=quote, action="update", item=1, name="제어 변경", seen=seen(db, item=1))),
               ("quote-items", dict(quote=quote, action="update", item=1, type="수정", seen=seen(db, item=1))),
               ("quote-items", dict(quote=quote, action="remove", item=1)),
               ("quote-combos", dict(quote=quote, action="size", combo=1, kit_width=50, kit_height=40)),
               ("quote-combos", dict(quote=quote, action="release", combo=1)),
               ("quote-memo", dict(quote=quote, memo="메모", before="")),
               ("quote-status", dict(quote=quote, canceled=True, reason="중복"))]
    def rows():
        kept = snapshot(db)
        kept.pop("sequences")  # 되돌려도 다음 번호는 건너뛴다.
        return kept

    before = rows()
    for resource, data in changes:
        response = desk.post(path + resource, json=data)
        assert (response.status_code, response.json) == (500, {"message": "업무 이력을 저장하지 못했습니다."}), (resource, data)
        assert rows() == before
    response = desk.delete(f"{path}records/quotes/{quote}", headers={"X-Item-Count": "3"})
    assert response.status_code == 409 and rows() == before
    db.execute("DROP TRIGGER reject_history ON business_history")
    for resource, data in changes[-2:]:
        assert desk.post(path + resource, json=data).status_code == 204
    assert desk.delete(f"{path}records/quotes/{quote}", headers={"X-Item-Count": "3"}).status_code == 409
    assert db.execute("SELECT action FROM business_history ORDER BY id").fetchall() == [("memo",), ("cancel",)]


def test_edit_item_without_product_permission(db, quote):
    """제품 권한 없이 품목의 사양을 고쳐도 제품과 제품 이력은 그대로다."""
    desk = client("quotes")
    item = dict(quote=quote, action="update", item=1, name="제어", array_cols=2, array_rows=3)
    assert desk.post("/quote-items", json=dict(item, type="수정", seen=seen(db, item=1))).status_code == 204
    item["seen"] = seen(db, item=1)
    assert db.execute("SELECT type,array_cols,array_rows FROM quote_item WHERE id=1").fetchone() == ("수정", 2, 3)
    assert desk.post("/quote-items", json=dict(item, name="제어 변경", type="반복", layers=4)).status_code == 204
    assert seen(db, item=1)["layers"] == 4
    assert db.execute("SELECT name,layers FROM product WHERE id=1").fetchone() == ("제어", None)
    history = db.execute("SELECT target_kind,action FROM business_history ORDER BY id").fetchall()
    assert history == [("quote", "item_edit"), ("quote", "item_edit")]


def test_memo_takes_only_its_document(db, quote):
    db.execute("INSERT INTO sales_order(customer_id) VALUES (1)")
    desk, before = client("quotes", "orders", "estimates"), snapshot(db)
    for targets in ({"order": 1}, {"quote": quote, "order": 1}, {"quote": quote, "estimate": 1}, {}):
        response = desk.post("/quote-memo", json=dict(targets, memo="메모", before=""))
        assert (response.status_code, response.json) == (400, {"message": "저장 경로와 대상 문서가 일치하지 않습니다."})
    assert snapshot(db) == before
    assert desk.post("/quote-memo", json=dict(quote=quote, memo="메모", before="")).status_code == 204
    assert desk.post("/quote-memo", json=dict(quote=quote, memo="다른 메모", before="")).status_code == 409


def test_mail_links_tell_their_version(db, quote):
    """저장 응답을 함께 쓰는 수주와 견적서의 메일 연결은 새 버전을 헤더로 알린다."""
    mid, = mails(db, 1)
    db.execute("INSERT INTO sales_order(customer_id) VALUES (1)")
    eid = app.create_estimate(db, {"customer": 1})
    desk = client("orders", "estimates")
    for key, target in (("order", 1), ("estimate", eid)):
        def version():
            return db.execute(f"SELECT xmin::text FROM {'quote' if key == 'estimate' else key}_mail WHERE mid=%s", (mid,)).fetchone()[0]

        def change(**data):
            return desk.post(f"/{key}-mails", json={key: target, "mail": mid, **data})

        linked = change(action="link", note="참고")
        assert linked.status_code == 204 and linked.headers["Mail-Version"] == version()
        changed = change(action="update", note="고침", version=version())
        assert changed.headers["Mail-Version"] == version() != linked.headers["Mail-Version"]
        assert "Mail-Version" not in change(action="remove", version=version()).headers
        assert "Mail-Version" not in desk.post(f"/{key}-memo", json={}).headers


def test_item_specs_are_independent(db, quote):
    first, second = [service.receive(db, mid, 1) for mid in mails(db, 2)]
    db.execute("UPDATE product SET thickness=1.6,via='IVH' WHERE id=1")
    add = dict(action="add", product=1)
    for qid in (first, second):
        service.update_item(db, dict(add, quote=qid))
    a, b = service.list_items(db)[-2:]
    assert a["thickness"] == b["thickness"] == 1.6
    db.execute("UPDATE product SET thickness=2.4,via='BVH' WHERE id=1")
    desk = client("quotes")

    def save(**data):
        return desk.post("/quote-items", json=dict(quote=first, **data))

    edit = dict(action="update", item=a["id"], array_cols=1, array_rows=1, seen=a)
    assert save(**edit, thickness=2, via="Laser").status_code == 204
    late = save(**edit, thickness=3)
    assert late.status_code == 409 and "두께: 2" in late.json["message"]
    assert service.list_items(db)[-1] == b
    assert db.execute("SELECT thickness,via FROM product WHERE id=1").fetchone() == (2.4, "BVH")
    assert save(**add, thickness=1.6, via="IVH").status_code == 204
    assert save(**add, thickness=1.6, via="IVH").status_code == 409
    assert save(**dict(edit, seen=service.list_items(db)[-3]), thickness=1.6, via="IVH").status_code == 409
    eid = app.estimates.draft_from_items(db, first, record=app.record)
    assert save(**add).status_code == 409
    service.update_item(db, dict(add, quote=second))
    assert service.list_items(db)[-1]["thickness"] == 2.4
    rows = db.execute("SELECT sheet FROM estimate WHERE id=%s", (eid,)).fetchone()[0]["rows"]
    assert [row["cells"]["thickness"] for row in rows] == ["2.0", "1.6"]
    assert [row["spec"]["via"] for row in rows] == ["Laser", "IVH"]


def test_same_spec_is_added_once(db, quote, web):
    qid = service.receive(db, mails(db, 1)[0], 1)
    data = dict(quote=qid, action="add", product=1, thickness=1.6)
    assert simultaneous(web + "/quote-items", data, data) == [204, 409]
    assert db.execute("SELECT count(*) FROM quote_item WHERE quote_id=%s", (qid,)).fetchone() == (1,)


@pytest.mark.parametrize("kind", ["신규", "반복", "수정"])
@pytest.mark.parametrize("selected", [True, False])
def test_defaults_only_on_analysis_confirmation(db, quote, kind, selected):
    service.update_item(db, dict(quote=quote, action="update", item=1, type=kind,
                                 seen=seen(db, item=1), thickness=2, via="IVH", name="현장명"))
    def master():
        return db.execute("SELECT name, thickness, via FROM product WHERE id=1").fetchone()

    assert master() == ("제어", None, None)
    spec = seen(db, item=1)
    with db.transaction():
        service.apply_analysis_defaults(db, 1, kind, spec, selected=selected)
    expected = ("제어", 2, "IVH") if kind == "신규" or selected else ("제어", None, None)
    assert master() == expected
    assert seen(db, item=1) == spec


def test_cannot_issue_unreviewed_items(db, quote):
    version, = db.execute("SELECT review_version FROM quote WHERE id=1").fetchone()
    response = client("quotes", "estimates").post("/estimates", json={"quote": quote, "version": version})
    assert response.status_code == 409 and "제어" in response.json["message"]
    assert not db.execute("SELECT 1 FROM estimate").fetchone()
