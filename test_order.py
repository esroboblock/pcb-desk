"""발주 모델의 등록, 저장, 상태와 이전 수주를 옮기는 마이그레이션."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

import psycopg
import pytest
from alembic import command
from alembic.config import Config

import app
from conftest import handoff_data
import identity
from conftest import finish_analysis, seen
from database import connect
from test_transactions import post, simultaneous


pytestmark = pytest.mark.integration


def model(name, product=None, quantity=10, type=None, due_date=None, changed=False, id=None, estimate=None, revision=None, **spec):
    return {"id": id, "product": product, "type": type or ("반복" if product else "신규"), "quantity": quantity,
            "due_date": due_date, "changed": changed, "estimate": estimate, "revision": revision, "spec": {"name": name, **spec}}


def new_order(*models, customer=1, memo="", mails=()):
    return {"customer": customer, "memo": memo, "mails": [{"mail": mid, "note": ""} for mid in mails], "models": list(models)}


def order_from(db, estimate, *models):
    """견적서에서 불러온 발주."""
    with db.transaction():
        return app.create_order(db, new_order(*({**line, "estimate": estimate} for line in models)))


def models_of(db, order=1):
    return db.execute("SELECT id,product_id,type,quantity,status FROM order_model WHERE order_id=%s ORDER BY id", (order,)).fetchall()


def specs(db, *keys, table="order_model"):
    columns = ",".join(f"spec->'{key}'" if table == "order_model" else key for key in keys)
    return db.execute(f"SELECT {columns} FROM {table} ORDER BY id").fetchall()


def save(db, order, *models):
    version = db.execute("SELECT version FROM sales_order WHERE id=%s", (order,)).fetchone()[0]
    with db.transaction():
        app.save_models(db, app.lock_current_order(db, order, version), list(models))


def change(db, mid, status, reason=""):
    version = db.execute("SELECT version FROM sales_order JOIN order_model m ON order_id=sales_order.id WHERE m.id=%s", (mid,)).fetchone()[0]
    app.change_model(db, {"model": mid, "status": status, "version": version, "reason": reason})


@pytest.fixture
def mails(db, quote):
    """메일 1은 견적요청으로 등록했고 2와 3은 아직 등록하지 않았다."""
    db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','발주서'), ('다른 사람','추가 발주')")


def test_create(db, mails, web):
    # 같은 메일로 동시에 올려도 발주와 제품은 하나다. 견적요청으로도 등록할 수 없다.
    first = new_order(model("새 보드", layers=4, thickness=1.6, cu_outer="1oz", array_cols=2, array_rows=3, kit_width=100, kit_height=80),
                      model("제어", product=1, due_date="2027-01-20"), memo=" 급함 ", mails=[2])
    assert simultaneous(web + "/orders", first, first) == [201, 409]
    (order, number, memo), = db.execute("SELECT id,number,memo FROM sales_order").fetchall()
    assert number.startswith("SO-") and number.endswith("0001") and memo == "급함"
    pid = db.execute("SELECT max(id) FROM product").fetchone()[0]
    assert [line[1:] for line in models_of(db, order)] == [(pid, "신규", 10, "대기"), (1, "반복", 10, "대기")]
    assert specs(db, "name", "layers", "cu_outer", "array_none", "array_cols", "kit_width")[0] == ("새 보드", 4, "1", False, 2, 100)
    assert db.execute("SELECT name,layers,thickness,cu_outer,customer_id FROM product WHERE id=%s", (pid,)).fetchone() == ("새 보드", 4, 1.6, "1", 1)
    assert post(web + "/quotes", {"id": 2, "customer": "테스트 전자"}) == 409
    # 메일 없이도, 견적요청으로 등록한 메일로도 올린다.
    assert post(web + "/orders", new_order(model("가"))) == 201
    assert post(web + "/orders", new_order(model("나"), mails=[1])) == 201
    rows = {row["id"]: row for row in app.PostgresMailbox(db, "staff").messages()}
    assert [(rows[i]["ordered"], bool(rows[i]["qid"])) for i in (1, 2, 3)] == [(True, True), (True, False), (False, False)]


def test_refused_orders_leave_nothing(db, mails, web):
    def refused(code, *models, **changes):
        assert post(web + "/orders", {**new_order(*models), **changes}) == code

    refused(400)
    refused(400, model(" "))
    refused(400, model("가", quantity=None))
    refused(400, model("가", quantity=0))
    refused(400, model("가", quantity=1.5))
    refused(400, model("가", type="기타"))
    refused(400, model("가", due_date="2027-02-30"))
    refused(400, model("새 제품"), model("나", layers="4~6"))
    refused(400, model("가", id=1))
    refused(400, model("가"), memo="가" * 5001)
    refused(400, model("가"), customer="1")
    refused(409, model("가"), customer=99)
    refused(409, model("가", product=2))  # 다른 고객사의 제품
    refused(409, model("가"), mails=[{"mail": 99, "note": ""}])
    refused(400, model("가"), mails=[{"mail": 2, "note": "가" * 301}])
    for table in ("sales_order", "order_model", "order_mail", "order_counter"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM product").fetchone() == (3,)
    with pytest.raises(app.Invalid, match="‘가 보드’ 수량을"):
        app.create_order(db, new_order(model("가 보드", quantity=None)))


def test_specs_are_copied(db, quote):
    db.execute("UPDATE product SET thickness=1.6,layers=4,cu_inner='1' WHERE id=1")
    with db.transaction():
        app.create_order(db, new_order(model("제어", product=1, thickness=1.6, layers=4, cu_inner="1")))
    # 사양 편집은 발주별로 저장하고 제품과 앞선 발주는 그대로 둔다.
    with db.transaction():
        app.create_order(db, new_order(
            {**model("제어 B", product=1, thickness=2, layers=2, cu_inner="1", array_none=True, type="수정", changed=True, note="무전해"),
             "initial": {"name": "제어", "thickness": 1.6, "layers": 4, "cu_inner": "1"}},
            model("전원", product=3, thickness=3.2)))
    assert specs(db, "name", "thickness", "cu_inner", "array_none") == [
        ("제어", 1.6, "1", False), ("제어 B", 2, None, True), ("전원", 3.2, None, False)]
    assert specs(db, "name", "thickness", "layers", "cu_inner", "note", table="product") == [
        ("제어", 1.6, 4, "1", None), ("타사 제품", None, None, None, None), ("전원", None, None, None, None)]


def test_silk_method_is_ignored(db, quote, web):
    """SILK 방식을 없애기 전에 열어 둔 화면이 그 값을 보내와도 저장하고, 값은 남기지 않는다."""
    assert post(web + "/orders", new_order(model("제어", product=1, silk_method="잉크젯", silk_top="흰색"))) == 201
    assert post(web + "/quote-items", {"quote": quote, "action": "create", "name": "새 보드", "silk_method": "노광"}) == 204
    assert post(web + "/product-specs", {"product": 3, "layers": 2, "silk_method": ["틀린 값"], "seen": seen(db, product=3)}) == 204
    assert db.execute("SELECT spec->>'silk_top',spec ? 'silk_method' FROM order_model").fetchall() == [("흰색", False)]
    with urlopen(web + "/products", timeout=5) as response:
        assert not any("silk_method" in product for product in json.load(response)["products"])


def test_save_models(db, quote, web):
    with db.transaction():
        order = app.create_order(db, new_order(model("제어", product=1), model("전원", product=3), model("새 보드")))
    first, second, third = (line[0] for line in models_of(db, order))
    change(db, first, "투입")
    # 대기인 줄만 바꾼다. 빠진 줄은 지우고 번호가 없는 줄은 더한다.
    save(db, order, model("새 보드", product=4, id=third, quantity=20, due_date="2027-01-05"), model("제어", product=1, quantity=5))
    assert models_of(db, order) == [(first, 1, "반복", 10, "투입"), (third, 4, "반복", 20, "대기"), (third + 1, 1, "반복", 5, "대기")]
    number, version = db.execute("SELECT number,version FROM sales_order").fetchone()
    assert number.endswith("0001")
    assert db.execute("SELECT count(*) FROM product").fetchone() == (4,)
    data = {"order": order, "version": version, "models": [model("전원", product=3)]}
    assert simultaneous(web + "/order-models", data, data) == [204, 409]
    kept = models_of(db, order)
    # 투입한 줄이나 다른 발주의 줄은 고칠 수 없다.
    with pytest.raises(ValueError):
        save(db, order, model("제어", product=1, id=first))
    with pytest.raises(ValueError):
        save(db, order, model("전원", product=3, id=kept[1][0]), model("전원", product=3, id=kept[1][0]))
    with pytest.raises(app.Conflict, match="삭제한 제품"):
        save(db, order, model("없는 제품", product=99))
    assert models_of(db, order) == kept
    save(db, order)
    change(db, first, "대기")
    with pytest.raises(app.Invalid, match="하나 이상"):
        save(db, order)
    assert models_of(db, order) == [(first, 1, "반복", 10, "대기")]
    with pytest.raises(app.Conflict, match="삭제한 수주"):
        app.lock_order(db, 99)


def test_status(db, quote, web):
    with db.transaction():
        order = app.create_order(db, new_order(model("제어", product=1), model("전원", product=3)))
    first, second = (line[0] for line in models_of(db, order))

    def ask(status, version, **data):
        return {"model": first, "status": status, "version": version, "reason": "", **data}

    url = web + "/order-status"
    assert simultaneous(url, ask("투입", 2), ask("투입", 2)) == [204, 409]
    for wrong in (ask("투입", 3), ask("취소", 3, reason="고객 요청"), ask("대기", 2), ask("대기", 3, model=99)):
        assert post(url, wrong) == 409
    for wrong in (ask("등록", 3), ask("대기", 3, model="1")):
        assert post(url, wrong) == 400
    assert app.deletion_info(db, "orders", order)["blocked"]
    change(db, first, "대기")
    with pytest.raises(app.Invalid):
        change(db, first, "취소", "  ")
    with pytest.raises(app.Invalid):
        change(db, first, "취소", "가" * 301)
    change(db, first, "취소", " 고객이 거둠 ")
    assert db.execute("SELECT status,cancel_reason FROM order_model ORDER BY id").fetchall() == [("취소", "고객이 거둠"), ("대기", "")]
    change(db, first, "대기")
    assert db.execute("SELECT status,cancel_reason FROM order_model ORDER BY id").fetchall() == [("대기", ""), ("대기", "")]
    db.execute("UPDATE order_model SET quantity=NULL WHERE id=%s", (second,))
    with pytest.raises(app.Invalid, match="수량"):
        change(db, second, "투입")


def analysis(db, mid, done=False, type=None, **spec):
    """제품 분석 화면이 보내는 값. 화면이 읽은 사양과 구분을 함께 보낸다."""
    read, kind = db.execute("SELECT spec,type FROM order_model WHERE id=%s", (mid,)).fetchone()
    return {"model": mid, "seen": {"spec": read, "type": kind}, "spec": {**read, **spec}, "type": type or kind, "done": done}


def analyses(db):
    return [row[0] for row in db.execute("SELECT analysis FROM order_model ORDER BY id")]


def shown(web):
    """화면이 받는 모델의 상태."""
    with urlopen(web + "/products", timeout=5) as response:
        return [model["status"] for model in json.load(response)["order_models"]]


def refusal(client, path, data):
    answer = client.post(path, json=data)
    return answer.status_code, answer.json["message"]


def test_new_models_wait_for_analysis(db, registered_products, web):
    """발주에 올린 신규 모델은 분석을 마쳐야 대기가 된다. 그 전에는 투입, 사양서, 견적서를 서버가 막는다."""
    from test_permissions import client, new_sheet  # 그 파일이 이 파일을 부른다.

    lines = [model("새 보드"), model("제어", product=1), model("전원", product=3, type="수정")]
    assert post(web + "/orders", new_order(*lines)) == 201
    assert shown(web) == ["분석", "대기", "대기"] and analyses(db) == ["분석", "", ""]
    assert db.execute("SELECT DISTINCT status FROM order_model").fetchall() == [("대기",)]
    app.create_estimate(db, {"customer": 1})
    user = client("orders", "specifications", "estimates")
    refused = [("/order-status", {"model": 1, "status": "투입", "version": 2}, "제품 분석이 끝나지 않은 모델입니다. 제품 분석을 마친 뒤 투입해 주세요."),
               ("/specs", new_sheet(db, 1), "‘제품명 없음’ 모델은 제품 분석이 끝나지 않았습니다.\n줄을 빼고 저장하거나, 뺀 뒤 다시 불러와 주세요."),
               ("/estimates", {"order_models": [1]}, "제품 분석이 끝나지 않은 모델은 견적서에 넣을 수 없습니다: 새 보드")]
    for path, data, message in refused:
        assert refusal(user, path, data) == (409, message)
    row = user.get("/estimate-rows/1/orders/1")
    assert (row.status_code, row.json["message"]) == (409, refused[2][2])
    assert db.execute("SELECT count(*),(SELECT count(*) FROM spec_sheet) FROM estimate").fetchone() == (1, 0)
    # 취소했다가 재개하면 다시 분석이다. 마치면 대기로 돌아오고 셋 다 된다.
    change(db, 1, "취소", "중복")
    assert shown(web)[0] == "취소" and post(web + "/order-analysis", analysis(db, 1, True)) == 409
    change(db, 1, "대기")
    assert shown(web)[0] == "분석" and post(web + "/order-analysis", analysis(db, 1, True)) == 204
    assert shown(web) == ["대기"] * 3 and analyses(db) == ["완료", "", ""]
    change(db, 1, "취소", "중복")
    change(db, 1, "대기")
    assert shown(web)[0] == "대기" and user.get("/estimate-rows/1/orders/1").status_code == 200
    assert user.post("/estimates", json=refused[2][1]).status_code == 201
    assert user.post("/specs", json=refused[1][1]).status_code == 201
    assert user.post("/specs", json=dict(action="issue", sheet=1, version=1)).status_code == 204 and shown(web)[0] == "투입"


def test_analyzed_products_are_not_taken_again(db, quote):
    """견적요청에서 분석해 견적서까지 만든 제품과 다른 발주에서 분석을 마친 제품은 신규로 올려도 바로 대기다."""
    def add(*products):
        with db.transaction():
            order = app.create_order(db, new_order(*(model("보드", product=pid, type="신규") for pid in products)))
        return [row[0] for row in db.execute("SELECT analysis FROM order_model WHERE order_id=%s ORDER BY id", (order,))]

    # 견적서를 만들기 전이면 아직 분석하지 않은 것이다. 같은 제품을 두 줄로 적으면 둘 다 분석한다.
    assert add(1, 3, 3) == ["분석", "분석", "분석"]
    estimate = app.create_estimate(db, handoff_data(db, quote))
    assert add(1, 3) == ["", ""]
    app.change_status(db, {"estimate": estimate, "version": 2, "action": "cancel", "reason": "중복"})
    # 의뢰 이후 취소해도 실제 분석을 마친 품목의 근거는 남는다.
    assert add(1) == [""]
    app.change_status(db, {"estimate": estimate, "version": 3, "action": "resume"})
    assert add(1) == [""]
    finish_analysis(db, 2)
    change(db, 2, "취소", "중복")
    assert add(3) == [""]
    assert db.execute("SELECT analysis FROM order_model WHERE id=3").fetchone() == ("분석",)


def test_analyzed_when_the_estimate_was_made(db, quote):
    """옛 제품 번호는 보존하되 복사나 새 발주에서 완료 근거로 쓰지 않는다."""
    first = app.estimates.draft_from_items(db, quote)
    db.execute("UPDATE estimate SET analyzed=ARRAY[1]")
    app.copy_estimate(db, first)
    app.create_estimate(db, {"customer": 1})
    assert db.execute("SELECT analyzed FROM estimate ORDER BY id").fetchall() == [([1],), ([],), ([],)]
    app.create_order(db, new_order(*(model("보드", product=pid, type="신규") for pid in (1, 3))))
    assert db.execute("SELECT analysis FROM order_model ORDER BY id").fetchall() == [("분석",), ("분석",)]


def test_analysis_follows_the_type(db, quote, web):
    """신규 분석이 남으면 구분만 바꿔도 계속 분석한다. 이전 수주의 대기 상태도 유지한다."""
    with db.transaction():
        order = app.create_order(db, new_order(model("새 보드"), model("제어", product=1), model("전원", product=3, type="신규")))
    db.execute("UPDATE order_model SET analysis='' WHERE id=3")  # 0022 전에 올라간 신규

    def lines(first, second, third="신규", quantity=10):
        return (model("새 보드", product=4, id=1, type=first, quantity=quantity), model("제어", product=1, id=2, type=second),
                model("전원", product=3, id=3, type=third, quantity=quantity))

    save(db, order, *lines("신규", "반복", quantity=20))
    assert analyses(db) == ["분석", "", ""]
    save(db, order, *lines("반복", "신규"))
    assert analyses(db) == ["분석", "분석", ""] and shown(web) == ["분석", "분석", "대기"]
    save(db, order, *lines("신규", "수정", "반복"))
    assert analyses(db) == ["분석", "분석", ""]
    # 전에 올라간 신규도 구분을 바꿨다가 신규로 되돌리면 그때 정한다.
    save(db, order, *lines("신규", "수정", "신규"))
    assert analyses(db) == ["분석", "분석", "분석"]
    # 분석을 마친 것은 구분을 바꿔도 남아 다시 분석하지 않는다.
    finish_analysis(db, 1)
    for kind in ("수정", "신규"):
        save(db, order, *lines(kind, "수정"))
        assert analyses(db)[0] == "완료"


def test_analyze(db, quote, web):
    """분석 완료 시 신규의 기본 사양을 갱신하고, 바뀐 것이 있을 때만 수주의 버전을 올린다."""
    with db.transaction():
        app.create_order(db, new_order(model("새 보드", quantity=30, due_date="2027-01-20", layers=2), model("다른 보드")))
    url, version = web + "/order-analysis", lambda: db.execute("SELECT version FROM sales_order").fetchone()[0]
    assert post(url, analysis(db, 1)) == 204 and version() == 2
    db.execute("UPDATE product SET note='제품에서 적음' WHERE id=4")
    assert post(url, analysis(db, 1, layers=4, thickness=1.6, cu_outer="1 oz", array_cols=2, array_rows=3)) == 204
    assert version() == 3 and analyses(db) == ["분석", "분석"]
    assert specs(db, "layers", "thickness", "cu_outer", "note", "array_cols")[0] == (4, 1.6, "1", None, 2)
    assert db.execute("SELECT layers,thickness,cu_outer,note FROM product WHERE id=4").fetchone() == (2, None, None, "제품에서 적음")
    assert db.execute("SELECT quantity,due_date::text,status FROM order_model WHERE id=1").fetchone() == (30, "2027-01-20", "대기")
    # 먼저 열어 둔 수주 화면은 옛 사양으로 덮어쓰지 못한다.
    assert post(web + "/order-models", {"order": 1, "version": 2, "models": [model("새 보드", product=4, id=1)]}) == 409
    for wrong in ({"layers": "4~6"}, {"name": " "}, {"width": 10}, {"array_none": True, "kit_width": 60, "kit_height": 45}, {"array_cols": 0}):
        assert post(url, analysis(db, 1, **wrong)) == 400, wrong
    good = analysis(db, 1)
    for wrong in ({"model": "1"}, {"type": "기타"}, {"type": None}, {"done": 1}, {"done": None}, {"seen": None}, {"seen": {}}, {"spec": None}):
        assert post(url, {**good, **wrong}) == 400, wrong
    assert post(url, {**good, "model": 9}) == 409 and version() == 3
    # 구분 변경만으로 분석을 마칠 수 없다. 신규의 완료 사양은 제품에 반영하고 메모는 유지한다.
    assert post(url, analysis(db, 2, type="반복")) == 204
    assert post(url, analysis(db, 1, True, finish="HASL")) == 204
    assert analyses(db) == ["완료", "분석"] and shown(web) == ["대기", "분석"] and version() == 5
    assert db.execute("SELECT layers,thickness,cu_outer,note FROM product WHERE id=4").fetchone() == (4, 1.6, "1", "제품에서 적음")
    assert post(url, analysis(db, 2, True)) == 204
    assert analyses(db) == ["완료", "완료"] and version() == 6
    for mid in (1, 2):
        assert post(url, analysis(db, mid, layers=6)) == 409
    assert specs(db, "layers", "finish")[0] == (4, "HASL")


@pytest.mark.parametrize("kind", ["반복", "수정"])
@pytest.mark.parametrize("update", [False, True])
def test_analysis_updates_defaults_only_when_selected(db, quote, web, kind, update):
    db.execute("UPDATE product SET layers=2,thickness=1.6,note='제품 메모' WHERE id=1")
    line = dict(model("제어", 1, type=kind, layers=4), analysis_required=True)
    assert post(web + "/orders", new_order(line)) == 201
    url = web + "/order-analysis"
    assert post(url, analysis(db, 1, layers=6, note="발주 메모")) == 204
    assert db.execute("SELECT layers,thickness,note FROM product WHERE id=1").fetchone() == (2, 1.6, "제품 메모")
    data = analysis(db, 1, True, thickness=2)
    if update:
        data["update_product"] = True
    assert post(url, data) == 204
    assert specs(db, "layers", "thickness", "note") == [(6, 2, "발주 메모")]
    expected = (6, 2) if update else (2, 1.6)
    assert db.execute("SELECT layers,thickness,note FROM product WHERE id=1").fetchone() == (*expected, "제품 메모")


def test_pending_first_analysis_cannot_be_skipped_by_switching_type(db, quote):
    with db.transaction():
        oid = app.create_order(db, new_order(dict(model("최초 분석"), analysis_required=True)))
    edited = dict(model("최초 분석", 4, id=1, type="반복"), analysis_required=False)
    save(db, oid, edited)
    assert analyses(db) == ["분석"]
    with pytest.raises(app.Conflict, match="분석"):
        change(db, 1, "투입")


def test_analyze_together(db, quote, web):
    """한 발주의 다른 모델은 함께 분석하고, 같은 모델은 먼저 저장한 사람의 것만 남는다."""
    with db.transaction():
        app.create_order(db, new_order(model("가"), model("나"), model("다")))
    url = web + "/order-analysis"
    assert simultaneous(url, analysis(db, 1, layers=4), analysis(db, 2, layers=6)) == [204, 204]
    assert sorted(simultaneous(url, analysis(db, 1, layers=8), analysis(db, 1, layers=10))) == [204, 409]
    assert simultaneous(url, analysis(db, 1, True), analysis(db, 1, True)) == [204, 409]
    # 분석하는 사이 수주 화면에서 수량만 고친 것은 그대로 저장하고, 사양이나 구분을 고쳤으면 다시 확인한다.
    second, third = analysis(db, 2, thickness=1.6), analysis(db, 3, thickness=1.6)
    first = {"id": 1, "product": 4, "type": "신규", "quantity": 10, "due_date": None, "spec": analysis(db, 1)["spec"]}
    line = {**first, "id": 2, "product": 5, "quantity": 99, "spec": second["seen"]["spec"]}
    last = {**first, "id": 3, "product": 6, "spec": {**third["seen"]["spec"], "note": "급함"}}
    save(db, 1, first, line, last)
    answers = [post(url, data) for data in (second, third)]
    assert answers == [204, 409] and specs(db, "thickness", "note")[1:] == [(1.6, None), (None, "급함")]
    assert db.execute("SELECT quantity FROM order_model WHERE id=2").fetchone() == (99,)
    third = analysis(db, 3)
    save(db, 1, first, {**line, "spec": analysis(db, 2)["spec"]}, {**last, "type": "수정"})
    save(db, 1, first, {**line, "spec": analysis(db, 2)["spec"]}, {**last, "type": "신규"})
    assert post(url, {**third, "seen": {**third["seen"], "type": "반복"}}) == 409
    save(db, 1, first, {**line, "spec": analysis(db, 2)["spec"]})
    assert post(url, third) == 409 and models_of(db)[-1][0] == 2


def test_model_removed_before_the_lock(db, quote):
    """수주 화면에서 모델을 빼는 저장을 기다린 분석은 저장하지 않고 삭제한 모델이라고 알린다."""
    from test_permissions import client  # 그 파일이 이 파일을 부른다.

    with db.transaction():
        app.create_order(db, new_order(model("가"), model("나")))
    data, user = analysis(db, 1, True, layers=4), client("quotes", "products")
    with ThreadPoolExecutor(1) as pool, connect() as first:
        app.save_models(first, app.lock_current_order(first, 1, 2), [model("나", product=5, id=2, type="신규")])
        waiting = pool.submit(refusal, user, "/order-analysis", data)
        end = time.monotonic() + 10
        while not db.execute("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid)))", (first.info.backend_pid,)).fetchone()[0]:
            assert time.monotonic() < end, "분석이 수주를 기다리지 않았습니다."
            time.sleep(.01)
        first.commit()
        assert waiting.result(10) == (409, "다른 화면에서 삭제한 모델입니다. 새로고침해 확인해 주세요.")
    assert db.execute("SELECT layers FROM product WHERE id=4").fetchone() == (None,) and analyses(db) == ["분석"]


@pytest.mark.parametrize("ahead", ["발주 등록", "발주 저장", "분석"])
@pytest.mark.parametrize("behind", ["저장", "완료"])
def test_order_and_estimate_together(db, registered_products, ahead, behind):
    """발주와 그 견적서의 저장, 완료가 겹쳐도 서로를 기다리다 실패하지 않는다. 앞의 것이 제품을 기다리는 동안 뒤의 것이 들어온다."""
    from test_estimate import change as step, finish_reanalysis, priced, save as save_sheet  # 그 파일이 이 파일을 부른다.
    from test_permissions import client

    # 발주의 모델을 넣어 완료한 견적서를 개정하고 있다.
    with db.transaction():
        app.create_order(db, new_order(model("제어", product=1, type="신규")))
    finish_analysis(db)
    app.create_estimate(db, {"customer": 1})
    save_sheet(db, [{**priced()[0], "product": 1, "order_model": 1}])
    finish_reanalysis(db)
    for action in ("complete", "revise"):
        step(db, action)
    issued = {**brought(app.estimate_models(db, 1)["models"][0]), "estimate": 1, "revision": 1}
    db.execute("UPDATE order_model SET analysis='분석' WHERE id=1")
    kept = model("제어", product=1, id=1, type="신규")
    (version, sheet), (order,) = (db.execute(f"SELECT {columns} FROM {table} WHERE id=1").fetchone() for columns, table in (("version,sheet", "quote"), ("version", "sales_order")))
    requests = {"발주 등록": ("/orders", new_order(issued)), "발주 저장": ("/order-models", {"order": 1, "version": order, "models": [kept, issued]}),
                "분석": ("/order-analysis", analysis(db, 1, True)),
                "저장": ("/estimate-sheet", {"estimate": 1, "version": version, "head": sheet["head"], "rows": sheet["rows"]}),
                "완료": ("/estimate-status", {"estimate": 1, "version": version, "action": "complete"})}
    user = lambda: client("orders", "quotes", "products", "estimates")  # noqa: E731
    waiting, answers = "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'", []
    with ThreadPoolExecutor(2) as pool, connect() as first:
        first.execute("SELECT 1 FROM product WHERE id=1 FOR UPDATE")
        for count, name in enumerate((ahead, behind), 1):
            path, data = requests[name]
            answers.append(pool.submit(user().post, path, json=data))
            end = time.monotonic() + 10
            while db.execute(waiting).fetchone()[0] < count:
                assert not answers[-1].done() and time.monotonic() < end, "기다리지 않았습니다."
                time.sleep(.01)
        first.commit()
        done = [answer.result(10) for answer in answers]
    assert [(answer.status_code, answer.get_data(as_text=True)) for answer in done if answer.status_code >= 300] == []


def test_analysis_permission_and_history(db, quote):
    """분석은 견적요청 권한으로 하고, 제품의 값을 바꾸면 제품 권한도 있어야 한다."""
    from test_permissions import client, snapshot  # 그 파일이 이 파일을 부른다.

    with db.transaction():
        app.create_order(db, new_order(model("가", layers=4), model("나"), model("다")))
    before = snapshot(db)
    for user, data in ((client("orders", "products"), analysis(db, 1, True)), (client("quotes"), analysis(db, 1, True, layers=6))):
        assert user.post("/order-analysis", json=data).status_code == 403
    assert snapshot(db) == before
    # 사양을 그대로 두거나 이 발주에만 있는 ARRAY를 고치는 것은 견적요청 권한만으로 된다.
    for data in (analysis(db, 1), analysis(db, 1, True), analysis(db, 2, array_cols=2, array_rows=2)):
        assert client("quotes").post("/order-analysis", json=data).status_code == 204
    both = client("quotes", "products")
    assert both.post("/order-analysis", json=analysis(db, 2, True, note="무전해")).status_code == 204
    assert both.post("/order-analysis", json=analysis(db, 3, type="수정")).status_code == 204
    assert db.execute("SELECT area,target_kind,target_id,action,related_id FROM business_history ORDER BY id").fetchall() == [
        ("orders", "sales_order", "1", "model_analyze", 1), ("orders", "sales_order", "1", "model_edit", 2),
        ("orders", "sales_order", "1", "model_edit", 2), ("orders", "sales_order", "1", "model_analyze", 2), ("orders", "sales_order", "1", "model_edit", 3)]


def test_memo_mails_and_deletion(db, mails, web):
    with db.transaction():
        order = app.create_order(db, new_order(model("가"), mails=[3, 2]))
    assert post(web + "/order-memo", {"order": order, "memo": "납품은 본사\r\n", "before": ""}) == 204
    assert post(web + "/order-memo", {"order": order, "memo": "예전 화면", "before": ""}) == 409
    assert db.execute("SELECT memo FROM sales_order").fetchone() == ("납품은 본사",)
    app.link_mail(db, {"order": order, "mail": 1, "action": "link", "note": " 도면 "})
    # 메모를 고쳐도 이은 차례는 그대로다.
    app.link_mail(db, {**current_link(db, order, 3), "action": "update", "note": "발주서"})
    assert db.execute("SELECT mid,note FROM order_mail ORDER BY linked").fetchall() == [(3, "발주서"), (2, ""), (1, "도면")]
    app.link_mail(db, {**current_link(db, order, 1), "action": "remove"})
    # 이어진 메일은 지울 수 없고 수주를 지우면 메일과 제품은 남아 다시 올릴 수 있다.
    assert app.delete_record(db, "mail", 2, 0) == (409, {"links": [{"kind": "orders", "id": order}], "count": 0})
    assert {"kind": "orders", "id": order} in app.deletion_info(db, "customers", 1)["links"]
    assert app.deletion_info(db, "products", 4)["links"] == [{"kind": "orders", "id": order}]
    assert app.delete_record(db, "orders", order, 1) == (200, {})
    assert post(web + "/orders", new_order(model("가", product=4), mails=[2])) == 201


def current_link(db, order, mid):
    version = db.execute("SELECT xmin::text FROM order_mail WHERE order_id=%s AND mid=%s", (order, mid)).fetchone()[0]
    return {"order": order, "mail": mid, "version": version}


def test_mail_links(db, mails, web):
    """견적서와 같은 규칙이다. 예전 화면은 뺐거나 다시 이은 메일의 메모를 덮어쓰거나 연결을 빼지 못한다."""
    with db.transaction():
        order = app.create_order(db, new_order(model("가"), mails=[2]))
    url, link, old = web + "/order-mails", {"order": order, "mail": 2}, current_link(db, order, 2)
    assert json.load(urlopen(web + "/products"))["order_mails"][0]["version"] == old["version"]
    assert post(url, {**link, "action": "link", "note": "중복"}) == 409
    assert post(url, {**link, "action": "update", "note": "버전 없음"}) == 409
    assert simultaneous(url, *[{**old, "action": "update", "note": " 발주서 "}] * 2) == [204, 409]
    assert db.execute("SELECT mid,note FROM order_mail").fetchall() == [(2, "발주서")]
    assert post(url, {**old, "action": "remove"}) == 409
    now = current_link(db, order, 2)
    assert post(url, {**now, "action": "remove"}) == 204
    for late in ({"action": "remove"}, {"action": "update", "note": "늦은 메모"}):
        assert post(url, {**now, **late}) == 409
    assert db.execute("SELECT * FROM order_mail").fetchall() == []
    assert post(url, {**link, "action": "link", "note": "발주서"}) == 204
    for late in ({"action": "remove"}, {"action": "update", "note": "늦은 메모"}):
        assert post(url, {**now, **late}) == 409
    db.execute("DELETE FROM mail WHERE id=3")
    assert post(url, {"order": order, "action": "link", "mail": 3}) == 409
    assert post(url, {**now, "order": 99, "action": "update", "note": "가"}) == 409
    now = current_link(db, order, 2)
    for wrong in ({}, {"action": "add"}, {"action": "update"}, {"action": "link", "note": None}, {"action": "link", "note": "가" * 301}):
        assert post(url, {**now, **wrong}) == 400
    assert db.execute("SELECT mid,note FROM order_mail").fetchall() == [(2, "발주서")]


@pytest.mark.parametrize("path", ["/", "/next/"])
def test_history_failure_undoes_everything(db, mails, path):
    """이력을 남기지 못하면 수주의 변경도 모두 취소한다. 이력을 다시 남길 수 있으면 같은 요청이 그대로 저장된다."""
    from test_permissions import snapshot  # 그 파일이 이 파일을 부른다.

    with db.transaction():
        app.create_order(db, new_order(model("가"), model("나", product=1), model("다", product=3), mails=[2]))
        app.create_order(db, new_order(model("라")))
    change(db, 3, "투입")
    finish_analysis(db, 1)
    actor = identity.Actor("tester", "검사자", {"orders", "products", "quotes"})
    desk = app.create_app(path, user_provider=lambda: actor).test_client()
    desk.environ_base["HTTP_X_QUOTE_IDENTITY"] = "unified-v1"

    def rows():
        kept = snapshot(db)
        kept.pop("sequences")  # 되돌려도 다음 번호는 건너뛴다.
        return kept

    def version(order):
        return db.execute("SELECT version FROM sales_order WHERE id=%s", (order,)).fetchone()[0]

    def state(order, mid, status, action, reason=""):
        return "order-status", lambda: {"model": mid, "status": status, "version": version(order), "reason": reason}, [action]

    def delete():
        return desk.delete(f"{path}records/orders/2", headers={"X-Item-Count": "1"})

    def analyze():
        spec, = db.execute("SELECT spec FROM order_model WHERE id=4").fetchone()
        return {"model": 4, "seen": {"spec": spec, "type": "신규"}, "spec": {**spec, "layers": 4}, "type": "신규", "done": True}

    kept = [model("가 고침", product=4, id=1, layers=6), model("새 모델", copy=True)]
    changes = [
        ("orders", lambda: new_order(model("마"), model("바", product=1), memo="메모", mails=[3]),
         ["create", "mail_link", "model_add", "model_add"]),
        ("order-models", lambda: {"order": 1, "version": version(1), "models": kept}, ["model_remove", "model_edit", "model_add"]),
        state(1, 1, "투입", "model_release"),
        state(1, 3, "대기", "model_resume"),
        ("order-analysis", analyze, ["model_edit", "model_analyze"]),
        state(2, 4, "취소", "model_cancel", "중복"),
        ("order-memo", lambda: {"order": 1, "memo": "고친 메모", "before": ""}, ["memo"]),
        ("order-mails", lambda: {"order": 1, "action": "link", "mail": 1, "note": "새로"}, ["mail_link"]),
        ("order-mails", lambda: {**current_link(db, 1, 2), "action": "update", "note": "고침"}, ["mail_note"]),
        ("order-mails", lambda: {**current_link(db, 1, 2), "action": "remove"}, ["mail_remove"]),
    ]
    db.execute("CREATE FUNCTION reject_history() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION '합성'; END $$")
    db.execute("CREATE TRIGGER reject_history BEFORE INSERT ON business_history FOR EACH ROW EXECUTE FUNCTION reject_history()")
    before = rows()
    for resource, data, _ in changes:
        data = data()
        response = desk.post(path + resource, json=data)
        assert (response.status_code, response.json) == (500, {"message": "업무 이력을 저장하지 못했습니다."}), (resource, data)
        assert rows() == before, (resource, data)
    assert delete().status_code == 500 and rows() == before
    db.execute("DROP TRIGGER reject_history ON business_history")
    for resource, data, _ in changes:
        data = data()
        response = desk.post(path + resource, json=data)
        assert response.status_code == (201 if resource == "orders" else 204), (resource, data, response.json)
    assert delete().status_code == 200
    saved = [action for action, in db.execute("SELECT action FROM business_history WHERE target_kind='sales_order' ORDER BY id")]
    assert saved == [action for *_, actions in changes for action in actions] + ["delete"]


SPEC = {"material": "FR-4", "layers": "4", "thickness": "1.6T", "cu_inner": "1oz", "cu_outer": "1/3oz", "psr": "GREEN", "silk": "흰색/검정"}
ROWS = [
    {"cells": {"model": "가", "type": "수정", "array": "2*3", "pcs_size": "100*80", "kit_size": "210*250", "pcs": "1,200", "price": "5", **SPEC}, "product": 1},
    {"cells": {"model": "나", "array": "무", "kit_size": "50 x 40", "layers": "4~6", "note": "급함", "price": "5"}, "merged": ["pcs"]},
    {"cells": {"model": "다", "array": "2종조합", "kit_size": "300*200", "kit": "10", "price": "5", "pcs": "없음"}, "combo": 1, "own": "1*2"},
    {"cells": {"model": "라", "price": "5", "pcs": "20"}, "combo": 1, "own": "이상함", "merged": ["array", "kit_size", "kit"]},
    {"cells": {"model": "마", "array": "무", "kit_size": "30*20", "kit": "15", "price": "5"}, "manual": ["kit"]},
    {"cells": {"model": "바", "array": "2*2", "kit": "8", "price": "5"}, "manual": ["kit"]},
    {"cells": {"model": "필름", "amount": "7"}, "fee": True},
]


NO_SPECS = "완료할 때의 세부 사양이 저장되지 않은 이전 견적서라 견적서에 없는 사양은 지금 제품의 값을 넣었습니다. 확인해 주세요."


@pytest.fixture
def sheet_estimate(db, quote):
    """고객사 1의 완료한 견적서. 제품 1은 견적서와 이름이 다르고 '라'는 같은 이름의 제품이 하나, '다'는 둘이다."""
    db.execute("UPDATE product SET psr_top='GREEN',min_drill=0.3,finish='HASL',note='원래 메모',width=10,height=10 WHERE id=1")
    db.execute("""INSERT INTO product(customer_id,code,name,finish) VALUES
                  (1,'P-4','라','OSP'), (2,'P-5','나','다른 고객사'), (1,'P-6','다',NULL), (1,'P-7','다',NULL)""")
    document = json.dumps({"head": {}, "rows": ROWS})
    db.execute("UPDATE quote SET stage='발행 완료',sheet=%s,drafting=false,version=3,estimate_created=now() WHERE id=1", (document,))
    db.execute("INSERT INTO estimate_revision(estimate_id,revision,sheet) VALUES (1,1,%s), (1,2,%s)", (document, document))
    return 1


def test_models_from_estimate(db, sheet_estimate, web):
    read = app.estimate_models(db, sheet_estimate)
    models = read["models"]
    assert [(m["product_id"], m["type"], m["quantity"], m["estimate_id"], m["revision"]) for m in models] == [
        (1, "수정", 1200, 1, 2), (None, "신규", 1200, 1, 2), (None, "신규", None, 1, 2), (4, "반복", 20, 1, 2),
        (None, "신규", 15, 1, 2), (None, "신규", None, 1, 2)]
    assert read["notices"] == [
        "2번 줄의 층수를 읽지 못해 비웠습니다: 4~6", "3번 줄의 수량을 읽지 못해 비웠습니다: 없음",
        "4번 줄의 ARRAY를 읽지 못해 비웠습니다: 이상함", "6번 줄의 수량을 읽지 못해 비웠습니다: KIT 8", "3~4번 줄은 조합이라 낱개 모델로 넣고 KIT 크기를 비웠습니다.", NO_SPECS]
    # 적힌 값만 덮어쓰고 견적서에 없는 세부 사양과 빈칸은 제품에서 가져온다.
    assert models[0]["spec"] == {
        **dict.fromkeys(("min_line", "min_gap", "vcut", "via", "drill_holes")), "name": "가", "note": "원래 메모",
        "material": "FR-4", "layers": 4, "thickness": 1.6, "cu_inner": "1", "cu_outer": "1/3", "psr_top": "GREEN", "psr_bottom": None,
        "silk_top": "흰색", "silk_bottom": "검정", "finish": "HASL", "width": 100, "height": 80, "min_drill": 0.3,
        "array_none": False, "array_cols": 2, "array_rows": 3, "kit_width": 210, "kit_height": 250}
    assert [(m["spec"]["name"], m["spec"]["width"], m["spec"]["array_none"], m["spec"]["array_cols"], m["spec"]["kit_width"]) for m in models[1:]] == [
        ("나", 50, True, None, None), ("다", None, False, 1, None), ("라", None, False, None, None),
        ("마", 30, True, None, None), ("바", None, False, 2, None)]
    with urlopen(web + "/estimate-models/1", timeout=5) as response:
        assert json.load(response) == json.loads(json.dumps(read))
    # 고친 수량으로 올려도 견적서와 제품은 그대로다. 같은 견적서로 여러 번 올릴 수 있다.
    before = db.execute("SELECT sheet,version FROM estimate").fetchall(), db.execute("SELECT * FROM product WHERE id<5 ORDER BY id").fetchall()
    lines = [{**m, "product": m["product_id"], "estimate": 1, "quantity": 7, "due_date": None, "changed": False} for m in models]
    for _ in range(2):
        with db.transaction():
            app.create_order(db, new_order(*lines))
    assert (db.execute("SELECT sheet,version FROM estimate").fetchall(), db.execute("SELECT * FROM product WHERE id<5 ORDER BY id").fetchall()) == before
    assert db.execute("SELECT DISTINCT estimate_id,revision,quantity FROM order_model").fetchall() == [(1, 2, 7)]
    assert [link["kind"] for link in app.deletion_info(db, "estimates", 1)["links"]] == ["orders", "orders"]


def brought(model):
    return {**model, "product": model["product_id"], "estimate": model["estimate_id"], "initial": model["spec"], "due_date": None}


def test_quoted_specs(db, registered_products):
    """완료한 뒤에 제품을 고쳐도 견적할 때의 사양이 들어가고 무엇이 바뀌었는지 알린다. 제품은 옛 값으로 돌아가지 않는다."""
    db.execute("UPDATE product SET min_drill=0.3,vcut='1',layers=4,thickness=1.6,note='견적 메모' WHERE id=1")
    rows = [{"product": 1, "cells": {"model": "제어", "layers": "6", "pcs": "5", "price": "1", "amount": "1"}},
            {"cells": {"model": "전원", "pcs": "5", "price": "1", "amount": "1"}}, {"cells": {"model": "센서", "pcs": "5", "price": "1", "amount": "1"}}]
    app.create_estimate(db, {"customer": 1})
    db.execute("UPDATE estimate SET sheet=jsonb_set(sheet,'{rows}',%s)", (json.dumps(rows),))
    with db.transaction():
        app.change_status(db, {"estimate": 1, "version": 1, "action": "complete"})
    assert app.estimate_models(db, 1)["notices"] == []
    db.execute("UPDATE product SET min_drill=0.15,vcut=NULL,layers=8,thickness=2 WHERE id=1")
    db.execute("INSERT INTO product(customer_id,code,name) VALUES (1,'P-9','센서')")
    read = app.estimate_models(db, 1)
    first = read["models"][0]
    assert [first["spec"][key] for key in ("min_drill", "vcut", "layers", "thickness", "note")] == [0.3, "1", 6, 1.6, "견적 메모"]
    assert read["notices"] == [
        "1번 줄 제어: 견적한 뒤에 제품이 바뀌어 견적할 때의 값을 넣었습니다. 층수 6 (지금 8), 두께 1.6 (지금 2), 최소드릴 0.3 (지금 0.15), Vcut 1 (지금 없음)",
        "3번 줄 센서: 견적을 완료할 때 이어진 제품이 없어 견적서에 없는 사양은 지금 제품의 값을 넣었습니다. 확인해 주세요."]
    # 견적을 그대로 올려도 발주에서 표면처리를 고쳐도 제품 기본값은 유지한다.
    product = lambda: db.execute("SELECT min_drill,vcut,layers,thickness,finish FROM product WHERE id=1").fetchone()  # noqa: E731
    with db.transaction():
        app.create_order(db, new_order(*map(brought, read["models"])))
    assert product() == (0.15, None, 8, 2, None) and specs(db, "min_drill")[0] == (0.3,)
    with db.transaction():
        app.create_order(db, new_order({**brought(first), "spec": {**first["spec"], "finish": "OSP"}}))
    assert product() == (0.15, None, 8, 2, None)
    assert specs(db, "finish")[-1] == ("OSP",)


@pytest.mark.parametrize("earlier", ["완료", "삭제"])
def test_complete_while_deleting_the_product(db, registered_products, earlier):
    """이름으로 이은 제품은 완료할 때 잠근다. 완료가 먼저면 제품을 지울 수 없고, 삭제가 먼저면 없는 번호로 완료하지 않는다."""
    from test_permissions import client  # 그 파일이 이 파일을 부른다.

    pid, = db.execute("INSERT INTO product(customer_id,code,name,min_drill) VALUES (1,'P-9','이름 보드',0.3) RETURNING id").fetchone()
    app.create_estimate(db, {"customer": 1})
    line = {"cells": {"model": "이름 보드", "pcs": "5", "price": "1", "amount": "1"}}
    db.execute("UPDATE estimate SET sheet=jsonb_set(sheet,'{rows}',%s)", (json.dumps([line]),))
    data = {"estimate": 1, "version": 1, "action": "complete"}

    def delete(connection):
        with connection.transaction():
            return app.delete_record(connection, "products", pid, 0)[0]

    def delete_later():
        with connect() as other:
            return delete(other)

    with ThreadPoolExecutor(1) as pool, connect() as first:
        first.execute("SELECT 1")
        if earlier == "완료":
            app.change_status(first, data)
            waiting = pool.submit(delete_later)
        else:
            assert delete(first) == 200
            waiting = pool.submit(refusal, client("estimates"), "/estimate-status", data)
        end = time.monotonic() + 10
        while not db.execute("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid)))", (first.info.backend_pid,)).fetchone()[0]:
            assert not waiting.done() and time.monotonic() < end, "나중 요청이 제품을 기다리지 않았습니다."
            time.sleep(.01)
        first.commit()
        answer = waiting.result(10)
    kept = lambda: db.execute("SELECT sheet->'rows'->0->'product',specs FROM estimate_revision").fetchall()  # noqa: E731
    if earlier == "완료":
        assert answer == 409 and db.execute("SELECT count(*) FROM product WHERE id=%s", (pid,)).fetchone() == (1,)
        (linked, specs), = kept()
        assert linked == pid and specs[str(pid)]["min_drill"] == 0.3
        return
    assert answer == (409, "그사이 견적서에 이어진 제품이 삭제되었습니다. 새로고침해 확인한 뒤 다시 완료해 주세요.") and kept() == []
    assert db.execute("SELECT drafting,version,sheet->'rows'->0->'product' FROM estimate").fetchone() == (True, 1, None)
    # 다시 완료하면 제품 없이 완료된다.
    assert client("estimates").post("/estimate-status", json=data).status_code == 204 and kept() == [(None, {})]


@pytest.mark.parametrize("change", ["이름 변경", "같은 이름", "다시 만듦"])
def test_product_linked_by_name(db, registered_products, change):
    """이름으로 이은 제품은 완료할 때 줄에 적어 둔다. 뒤에 제품이 어떻게 바뀌어도 견적할 때의 사양이 들어가고 다음 리비전도 이어받는다."""
    from test_estimate import finish_reanalysis

    def act(action):
        with db.transaction():
            app.change_status(db, {"estimate": 1, "version": db.execute("SELECT version FROM estimate").fetchone()[0], "action": action})

    db.execute("UPDATE product SET min_drill=0.3 WHERE id=1")
    line = {"cells": {"model": "제어", "pcs": "5", "price": "1", "amount": "1"}}
    app.create_estimate(db, {"customer": 1})
    db.execute("UPDATE estimate SET sheet=jsonb_set(sheet,'{rows}',%s)", (json.dumps([line, {"cells": {"model": "없는 것", "pcs": "1", "price": "1", "amount": "1"}}]),))
    act("complete")
    rows = lambda table: [row.get("product") for row in db.execute(f"SELECT sheet->'rows' FROM {table}").fetchone()[0]]  # noqa: E731
    assert rows("estimate_revision") == rows("estimate") == [1, None]
    act("revise")
    # 견적서에 이어진 제품은 지울 수 없다. 전에 지운 제품은 줄의 번호로만 남아 있다.
    assert app.delete_record(db, "products", 1, 0)[0] == 409
    if change == "이름 변경":
        db.execute("UPDATE product SET name='새 이름',min_drill=0.15 WHERE id=1")
    else:
        db.execute("INSERT INTO product(customer_id,code,name,min_drill) VALUES (1,'P-9','제어',0.15)")
    if change == "다시 만듦":
        db.execute("UPDATE quote_item SET product_id=NULL WHERE product_id=1")
        db.execute("DELETE FROM product WHERE id=1")
    found = db.execute("SELECT id FROM product WHERE code=%s", ("P-9" if change == "다시 만듦" else "CTRL",)).fetchone()[0]
    first = app.estimate_models(db, 1)["models"][0]
    assert (first["product_id"], first["spec"]["name"], first["spec"]["min_drill"]) == (found, "제어", 0.3)
    if change != "다시 만듦":
        finish_reanalysis(db)
        act("complete")
        assert app.estimate_models(db, 1, 2)["models"][0]["product_id"] == 1


def test_chosen_revision(db, registered_products, web):
    """정하지 않으면 마지막으로 보낸 리비전, 보낸 것이 없으면 마지막으로 완료한 리비전이다. 작성 중이어도 불러온다."""
    from test_estimate import finish_reanalysis, row, save as save_estimate

    def change(action, pcs=None):
        if pcs:
            rows = sheet_of(db, 1)["rows"] or [row(model="가", price=1)]
            rows[0]["cells"]["pcs"] = str(pcs)
            save_estimate(db, rows)
            finish_reanalysis(db)
        with db.transaction():
            app.change_status(db, {"estimate": 1, "version": db.execute("SELECT version FROM estimate").fetchone()[0], "action": action, "revision": 2})

    def read(query=""):
        with urlopen(f"{web}/estimate-models/1{query}", timeout=5) as response:
            return [(m["revision"], m["quantity"]) for m in json.load(response)["models"]]

    def refused(query=""):
        with pytest.raises(HTTPError) as error:
            read(query)
        return error.value.code

    app.create_estimate(db, {"customer": 1})
    assert refused() == 409
    change("complete", 50)
    change("revise")
    assert read() == [(1, 50)]
    change("complete", 100)
    assert read() == [(2, 100)]
    change("send")
    change("revise")
    change("complete", 777)
    change("revise")
    rows = sheet_of(db, 1)["rows"]
    rows[0]["cells"]["pcs"] = "9"
    save_estimate(db, rows)
    assert read() == [(2, 100)] and read("?revision=3") == [(3, 777)] and read("?revision=1") == [(1, 50)]
    assert [refused("?revision=" + n) for n in ("4", "0", "a", "9999999999", "")] == [409, 400, 400, 400, 400]
    line, = app.estimate_models(db, 1, 3)["models"]
    with db.transaction():
        app.create_order(db, new_order(brought(line)))
    assert db.execute("SELECT estimate_id,revision,quantity FROM order_model").fetchall() == [(1, 3, 777)]


def test_only_finished_estimates_of_the_customer(db, sheet_estimate, web):
    app.create_estimate(db, {"customer": 2})
    for eid, code in ((2, 409), (9, 404)):
        with pytest.raises(HTTPError) as error:
            urlopen(f"{web}/estimate-models/{eid}", timeout=5)
        assert error.value.code == code
    db.execute("UPDATE estimate SET canceled=true,drafting=true WHERE id=1")
    with pytest.raises(app.Conflict):
        app.estimate_models(db, 1)
    assert post(web + "/orders", new_order(model("가", estimate=2))) == 409
    assert post(web + "/orders", new_order(model("가", estimate=9))) == 409
    assert post(web + "/orders", new_order(model("가", estimate=1, revision=5))) == 409
    assert post(web + "/orders", new_order(model("가", revision=1))) == 400
    assert post(web + "/orders", new_order(model("가", estimate="1"))) == 400
    assert db.execute("SELECT count(*) FROM sales_order").fetchone() == (0,)


def test_models_from_kit_estimate(db, kit_estimate):
    models = app.estimate_models(db, kit_estimate)["models"]
    assert [(m["product_id"], m["type"], m["quantity"], m["spec"]["name"], m["spec"]["note"], m["revision"]) for m in models] == [
        (1, "반복", 120, "제어", "1×1 · CTRL × 1", None), (3, "반복", 30, "전원", "1×1 · PWR × 1", None)]


@pytest.fixture
def ordered(db, mails):
    """고객사 1의 발주 1(모델 1, 2)과 2(모델 3), 고객사 2의 발주 3(모델 4). 메일 2는 직원이 보낸 메일이다."""
    db.execute("UPDATE mailbox_entry SET sent=true WHERE mid=2")
    first = model("가", 1, 1200, layers=4, thickness=1.6, cu_outer="1", psr_top="GREEN", width=100, height=80, array_cols=2, array_rows=3,
                  kit_width=210, kit_height=250, min_drill=0.3)
    for order in (new_order(first, model("나", quantity=15, note="급함", width=50, height=40, array_none=True), mails=[2, 3]),
                  new_order(model("다", quantity=7)), new_order(model("라"), customer=2)):
        with db.transaction():
            app.create_order(db, order)
    finish_analysis(db)


def quote_models(db, *ids):
    with db.transaction():
        return app.create_estimate(db, {"order_models": list(ids)})


def sheet_of(db, eid):
    return db.execute("SELECT sheet FROM estimate WHERE id=%s", (eid,)).fetchone()[0]


def test_estimate_from_orders(db, ordered, web):
    eid = quote_models(db, 3, 1, 2)
    document = sheet_of(db, eid)
    assert len({r["quote_item"] for r in document["rows"]}) == 3
    assert [r["price_id"] for r in document["rows"]] == [p["id"] for p in document["prices"]]
    assert [{k: v for k, v in row.items() if k not in ("quote_item", "price_id", "spec")} for row in document["rows"]] == [
        {"cells": {"model": "가", "type": "반복", "layers": "4", "thickness": "1.6", "cu_outer": "1oz", "psr": "GREEN", "array": "2*3",
                   "pcs_size": "100*80", "kit_size": "210*250", "pcs": "1200", "kit": "200"}, "product": 1, "order_model": 1},
        {"cells": {"model": "나", "type": "신규", "array": "무", "kit_size": "50*40", "kit": "15", "note": "급함"},
         "product": 4, "order_model": 2, "manual": ["kit"]},
        {"cells": {"model": "다", "type": "신규", "pcs": "7"}, "product": 5, "order_model": 3}]
    # 담당자는 받은 메일 가운데 먼저 이은 메일의 보낸 사람이다. 메일은 모두 잇는다.
    assert (document["head"]["company"], document["head"]["person"]) == ("테스트 전자", "다른 사람")
    assert db.execute("SELECT quote_id,customer_id,number LIKE 'E-%%' FROM estimate").fetchone() == (None, 1, None)
    assert db.execute("SELECT mid,note FROM estimate_mail ORDER BY mid").fetchall() == [(2, ""), (3, "")]
    # 다시 불러오면 같은 사양과 수량이 된다.
    db.execute("UPDATE estimate SET drafting=false")
    db.execute("INSERT INTO estimate_revision(estimate_id,revision,sheet) SELECT id,1,sheet FROM estimate")
    read = app.estimate_models(db, eid)
    assert [(m["product_id"], m["quantity"], m["spec"]["width"], m["spec"]["array_none"], m["spec"]["kit_width"]) for m in read["models"]] == [
        (1, 1200, 100, False, 210), (4, 15, 50, True, None), (5, 7, None, False, None)]
    assert "1번 줄 가" in read["notices"][0] and read["notices"][1:] == [NO_SPECS]
    # 새 견적으로 복사하면 수주와 잇지 않는다. 메일이 없는 발주도 견적서를 만들 수 있다.
    with db.transaction():
        copied = app.create_estimate(db, {"copy": eid})
    assert [row.keys() & {"order_model", "product"} for row in sheet_of(db, copied)["rows"]] == [{"product"}] * 3
    assert sheet_of(db, quote_models(db, 4))["head"]["person"] == ""
    assert post(web + "/estimates", {"order_models": [1]}) == 201


def test_estimate_from_orders_refused(db, ordered, web):
    assert post(web + "/estimates", {"order_models": [1, 4]}) == 400
    with pytest.raises(app.Invalid, match="테스트 전자, 다른 고객"):
        quote_models(db, 1, 4)
    change(db, 2, "취소", "중복")
    with pytest.raises(app.Conflict, match="넣을 수 없습니다: 나"):
        quote_models(db, 2)
    assert post(web + "/estimates", {"order_models": [1, 9]}) == 409
    for wrong in ([], [1, 1], ["1"], 1, None):
        assert post(web + "/estimates", {"order_models": wrong}) == 400
    assert db.execute("SELECT count(*) FROM estimate").fetchone() == (0,)


def test_order_model_row(db, ordered, web):
    app.estimates.draft_from_items(db, 1)
    with urlopen(web + "/estimate-rows/1/orders/2", timeout=5) as response:
        assert json.load(response) == app.order_model_row(db, 1, 2)
    assert app.order_model_row(db, 1, 2)["order_model"] == 2
    change(db, 2, "취소", "중복")
    for mid in (2, 4, 9):
        with pytest.raises(HTTPError) as error:
            urlopen(f"{web}/estimate-rows/1/orders/{mid}", timeout=5)
        assert error.value.code == 404


def test_estimate_keeps_only_real_links(db, ordered):
    eid = quote_models(db, 1, 2, 3)
    document = sheet_of(db, eid)

    def keep(rows):
        app.save_sheet(db, {"estimate": eid, "version": db.execute("SELECT version FROM estimate WHERE id=%s", (eid,)).fetchone()[0], **document, "rows": rows})
        return [row.get("order_model") for row in sheet_of(db, eid)["rows"]]

    # 삭제한 모델과 다른 고객사의 모델은 잇지 않고 적은 내용만 남긴다.
    with db.transaction():
        app.delete_record(db, "orders", 2, 1)
    first, second, third = document["rows"]
    assert keep([first, {**second, "order_model": 4}, third]) == [1, None, None]
    assert keep([second]) == [2]
    with pytest.raises(ValueError):
        keep([{**second, "order_model": "2"}])
    with pytest.raises(ValueError):
        keep([{"cells": {"model": "필름", "amount": "7"}, "fee": True, "order_model": 1}])
    assert sheet_of(db, eid)["rows"][0]["cells"]["kit"] == "15"


@pytest.fixture
def before_models(empty_database, migrate):
    """0014의 수주. 1은 표, 2는 별도 비용만 있는 표, 3은 취소한 키트, 4는 메일로 받은 빈 수주다."""
    migrate("0014")
    with psycopg.connect(empty_database, autocommit=True) as db:
        db.execute("INSERT INTO customer(name) VALUES ('가 전자'), ('나 전자')")
        db.execute("INSERT INTO mail(title) VALUES ('견적 요청'), ('발주')")
        db.execute("INSERT INTO quote(mid,customer_id,number) VALUES (1,2,'Q1')")
        db.execute("""INSERT INTO product(customer_id,code,name,psr_top,min_drill,finish,note,width,height) VALUES
                      (2,'P-1','가 옛 이름','GREEN',0.3,'HASL','원래 메모',10,10), (2,'P-2','라',NULL,NULL,'OSP',NULL,NULL,NULL),
                      (1,'P-3','나',NULL,NULL,'다른 고객사',NULL,NULL,NULL)""")
        sheets = [json.dumps({"head": {}, "rows": rows}) for rows in (ROWS, ROWS[-1:])]
        db.execute("INSERT INTO estimate(quote_id,customer_id,number,sheet) VALUES (1,NULL,'E1',%s), (NULL,1,'E2',%s), (1,NULL,'E3',NULL)", sheets)
        db.execute("INSERT INTO estimate_revision(estimate_id,revision,sheet) VALUES (1,2,%s), (2,1,%s)", sheets)
        db.execute("""INSERT INTO sales_order(estimate_id,due_date,created,registered,sheet,revision,customer_id,number,canceled,cancel_reason) VALUES
                      (1,'2027-01-05','2026-12-01 10:00+09','2026-12-01 10:00+09',%s,2,2,'SO-0001',false,''),
                      (2,'2027-02-05','2026-12-02 10:00+09','2026-12-02 10:00+09',%s,1,1,'SO-0002',false,''),
                      (3,'2027-03-05','2026-12-03 10:00+09','2026-12-04 10:00+09',NULL,NULL,2,'SO-2612040001',true,'중복'),
                      (NULL,NULL,'2026-12-05 10:00+09',NULL,NULL,NULL,1,NULL,false,'')""", sheets)
        db.execute("INSERT INTO kit(customer_id,name,cols,rows) VALUES (2,'키트',3,1)")
        db.execute("""INSERT INTO sales_order_item(order_id,kit_id,code,name,composition,quantity,price)
                      VALUES (3,1,'K-0001','로봇 키트','3×1 · A × 2, B × 1',30,500)""")
        db.execute("INSERT INTO order_mail(order_id,mid) VALUES (4,2)")
        yield db


def back():
    command.downgrade(Config(str(Path(__file__).with_name("alembic.ini"))), "0014")


def test_existing_orders(before_models, migrate):
    db = before_models
    old = db.execute("SELECT * FROM sales_order ORDER BY id").fetchall(), db.execute("SELECT * FROM sales_order_item").fetchall()
    migrate("0015")
    columns = "order_id,product_id,type,quantity,status,cancel_reason,estimate_id,revision,due_date::text"
    assert db.execute(f"SELECT {columns} FROM order_model ORDER BY id").fetchall() == [
        (1, 1, "수정", 1200, "대기", "", 1, 2, "2027-01-05"), (1, None, "신규", 1200, "대기", "", 1, 2, "2027-01-05"),
        (1, None, "신규", None, "대기", "", 1, 2, "2027-01-05"), (1, 2, "반복", 20, "대기", "", 1, 2, "2027-01-05"),
        (1, None, "신규", 15, "대기", "", 1, 2, "2027-01-05"), (1, None, "신규", None, "대기", "", 1, 2, "2027-01-05"),
        (3, None, "반복", 30, "취소", "중복", 3, None, "2027-03-05")]
    assert db.execute("SELECT DISTINCT created FROM order_model WHERE order_id=3").fetchone()[0].isoformat()[:10] in ("2026-12-04",)
    # 제품에만 있는 세부 사양과 한쪽 면만 적은 PSR은 제품에서 가져온다.
    assert specs(db, "name", "layers", "thickness", "cu_inner", "cu_outer", "psr_top", "psr_bottom", "silk_top", "silk_bottom", "min_drill", "finish", "note")[0] == (
        "가", 4, 1.6, "1", "1/3", "GREEN", None, "흰색", "검정", 0.3, "HASL", "원래 메모")
    # 배열하지 않는 단품은 KIT SIZE가 제품 크기다. 조합한 줄은 낱개로 옮기고 조합의 KIT 크기는 넣지 않는다.
    assert specs(db, "name", "width", "height", "array_none", "array_cols", "array_rows", "kit_width", "kit_height") == [
        ("가", 100, 80, False, 2, 3, 210, 250), ("나", 50, 40, True, None, None, None, None),
        ("다", None, None, False, 1, 2, None, None), ("라", None, None, False, None, None, None, None),
        ("마", 30, 20, True, None, None, None, None), ("바", None, None, False, 2, 2, None, None),
        ("로봇 키트", None, None, False, None, None, None, None)]
    assert specs(db, "layers", "note", "finish")[1:] == [(None, "급함", None), (None, None, None), (None, None, "OSP"), (None, None, None), (None, None, None), (None, "3×1 · A × 2, B × 1", None)]
    assert (db.execute("SELECT * FROM sales_order ORDER BY id").fetchall(), db.execute("SELECT * FROM sales_order_item").fetchall()) == old
    back()
    assert (db.execute("SELECT * FROM sales_order ORDER BY id").fetchall(), db.execute("SELECT * FROM sales_order_item").fetchall()) == old
    migrate()
    # 메일로 받은 빈 수주는 모델을 처음 저장할 때 번호가 붙는다. 옮긴 줄은 그대로 저장하면 제품이 이어진다.
    save(db, 4, model("새 모델"))
    assert db.execute("SELECT number LIKE 'SO-%%0001' FROM sales_order WHERE id=4").fetchone() == (True,)
    lines = db.execute("SELECT id,product_id,type,quantity,spec FROM order_model WHERE order_id=1 ORDER BY id").fetchall()
    save(db, 1, *({"id": i, "product": p, "type": t, "quantity": q or 1, "due_date": None, "changed": False, "spec": s} for i, p, t, q, s in lines))
    assert db.execute("SELECT count(*) FROM order_model WHERE product_id IS NULL AND order_id=1").fetchone() == (0,)
    # 새로 올린 신규만 분석하고, 전에 올라간 신규는 다시 저장해도 대기 그대로다.
    assert db.execute("SELECT order_id,analysis,count(*) FROM order_model WHERE type='신규' GROUP BY 1,2 ORDER BY 1").fetchall() == [(1, "", 4), (4, "분석", 1)]


def test_untouched_orders_go_all_the_way_back(before_models, migrate):
    """0021이 발주 모델에서 지운 SILK 방식 때문에 손대지 않은 수주를 0014로 되돌리지 못하는 일이 없다."""
    db = before_models
    db.execute("UPDATE product SET silk_method='잉크젯' WHERE id=1")
    old = db.execute("SELECT * FROM sales_order ORDER BY id").fetchall()
    migrate("0015")
    assert [value for value, in specs(db, "silk_method")][:2] == ["잉크젯", None]
    migrate()
    assert db.execute("SELECT count(*) FILTER (WHERE spec ? 'silk_method'),count(*) FILTER (WHERE product_id=1) FROM order_model").fetchone() == (0, 1)
    back()
    assert db.execute("SELECT * FROM sales_order ORDER BY id").fetchall() == old
    assert db.execute("SELECT silk_method FROM product WHERE id=1").fetchone() == (None,)


@pytest.mark.parametrize("start", ["0015", "0014_mail"])
def test_join_mail_and_orders(empty_database, migrate, start):
    """수주까지만 올린 DB와 외부 메일까지만 올린 DB 모두 자료를 그대로 두고 같은 버전이 된다."""
    config = Config(str(Path(__file__).with_name("alembic.ini")))
    migrate(start)
    with psycopg.connect(empty_database, autocommit=True) as db:
        db.execute("INSERT INTO customer(name) VALUES ('가 전자')")
        db.execute("INSERT INTO mail(title,source,message_id) VALUES ('발주','legacy','1'), ('수집','external','[\"a\"]')")
        db.execute("INSERT INTO estimate(customer_id,number,sheet) VALUES (1,'E1',%s)", (json.dumps({"head": {}, "rows": ROWS[:1]}),))
        if start == "0015":
            db.execute("INSERT INTO sales_order(customer_id,number,memo) VALUES (1,'SO-1','메모')")
            db.execute("INSERT INTO order_model(order_id,type,spec,quantity,status) VALUES (1,'신규','{\"name\": \"가\"}',3,'투입')")
            db.execute("INSERT INTO order_mail(order_id,mid,note) VALUES (1,1,'첫 메일')")
        else:
            db.execute("INSERT INTO estimate_revision(estimate_id,revision,sheet) SELECT id,1,sheet FROM estimate")
            db.execute("INSERT INTO sales_order(estimate_id,due_date,sheet,revision) SELECT id,'2027-01-05',sheet,1 FROM estimate")
            db.execute("INSERT INTO external_mail(source,account,folder,uid,mid,collected,sent) VALUES ('sample','sales','Inbox','1',2,true,false)")
            db.execute("INSERT INTO mail_dispatch(request_id,source,account,payload) VALUES (gen_random_uuid(),'sample','sales','{}')")
        tables = ["customer", "mail", "estimate"] + (["sales_order", "order_model", "order_mail"] if start == "0015" else ["external_mail", "mail_dispatch"])
        read = lambda: [db.execute(f"SELECT to_jsonb(t) FROM {name} t").fetchall() for name in tables]  # noqa: E731
        before = read()
        migrate("0016")
        assert read() == before
        migrate()
        after = read()
        converted = after[2][0][0]["sheet"]
        converted.pop("prices")
        converted.pop("combos")
        for row in converted["rows"]:
            for key in ("quote_item", "price_id", "spec"):
                row.pop(key, None)
        assert after[2][0][0].pop("stage") == "작성 중"
        assert after[2][0][0].pop("analyzed") == [] and after[0][0][0].pop("version") == 1 and after[0][0][0].pop("active") is True
        assert [(mail.pop("recipient_names"), mail.pop("cc_names")) for mail, in after[1]] == [(None, None)] * 2
        if start == "0014_mail":
            # 새 열의 기본값 외에 기존 행의 모든 값이 그대로 남는다.
            before[3][0][0].update(uidvalidity="")
            before[4][0][0].update(requester="staff", quote_id=None, estimate_id=None, order_id=None, link_method=None)
        else:
            assert (after[4][0][0].pop("sheet_id"), after[4][0][0].pop("analysis"), after[3][0][0].pop("contact_id")) == (None, "", None)
            for field in ("quote_item_id", "price_id", "analysis_source"):
                assert after[4][0][0].pop(field) is None
            assert after[3][0][0].pop("party")["customer"] == "가 전자"
        assert after == before
        app.check_database()
        assert db.execute("SELECT count(*) FROM order_model").fetchone() == (1,)
        assert db.execute("SELECT to_regclass('external_mail') IS NOT NULL").fetchone() == (True,)
        if start == "0015":
            # README의 순서대로 외부 메일만 되돌리면 이전 버전이 다시 열린다.
            command.downgrade(config, "0015")
            command.downgrade(config, "0014_mail@0013")
            assert db.execute("SELECT version_num FROM alembic_version").fetchall() == [("0015",)]
            before[4][0][0]["spec"]["silk_method"] = None
            assert read() == before


@pytest.mark.parametrize("change", [
    "UPDATE order_model SET status='투입' WHERE id=1",
    "UPDATE order_model SET quantity=1 WHERE id=1",
    "DELETE FROM order_model WHERE id=2",
    """INSERT INTO order_model(order_id,type,spec,quantity) VALUES (4,'신규','{"name": "가"}',1)""",
])
def test_downgrade_keeps_changed_models(before_models, migrate, change):
    db = before_models
    migrate("0015")
    db.execute(change)
    kept = db.execute("SELECT * FROM order_model ORDER BY id").fetchall()
    with pytest.raises(RuntimeError, match="되돌릴 수 없습니다"):
        back()
    assert db.execute("SELECT * FROM order_model ORDER BY id").fetchall() == kept


def test_edit_order_specs_without_updating_defaults(db, quote):
    db.execute("UPDATE product SET thickness=1.6,finish='HASL',layers=4,cu_inner='1' WHERE id=1")
    a = model("제어", 1, thickness=1.6, finish="HASL", layers=4, cu_inner="1")
    b = {**a, "initial": a["spec"], "spec": {**a["spec"], "thickness": 2}, "changed": True}
    with db.transaction():
        first = app.create_order(db, new_order(a))
        second = app.create_order(db, new_order(b))
    # 기존 줄은 요청에 든 기준값에 의존하지 않는다.
    edited = {**a, "id": models_of(db, first)[0][0], "initial": {}, "changed": True,
              "spec": {**a["spec"], "finish": "ENIG"}}
    save(db, first, edited)
    assert db.execute("SELECT thickness,finish FROM product WHERE id=1").fetchone() == (1.6, "HASL")
    assert db.execute("SELECT order_id,spec->'thickness',spec->>'finish' FROM order_model ORDER BY id").fetchall() == [
        (first, 1.6, "ENIG"), (second, 2, "HASL")]
    # 수량과 납기만 바꾸거나 이전 값으로 되돌렸으면 제품은 그대로다.
    save(db, first, {**edited, "quantity": 20, "due_date": "2027-01-01"})
    assert db.execute("SELECT thickness,finish FROM product WHERE id=1").fetchone() == (1.6, "HASL")
    # 표면처리를 지우고 층수를 바꿔도 발주 사양에만 반영한다.
    save(db, first, {**edited, "spec": {**a["spec"], "finish": None, "layers": 2}})
    assert db.execute("SELECT thickness,finish,layers,cu_inner FROM product WHERE id=1").fetchone() == (1.6, "HASL", 4, "1")
    assert specs(db, "finish", "layers", "cu_inner")[0] == (None, 2, None)


def test_new_line_compares_with_imported_values(db, sheet_estimate):
    line = app.estimate_models(db, sheet_estimate)["models"][0]
    original = line["spec"]
    db.execute("UPDATE product SET thickness=2,layers=2,finish='OSP' WHERE id=1")
    with db.transaction():
        app.create_order(db, new_order(
            {**model("가", 1, changed=True, estimate=1, revision=line["revision"]), "initial": original, "spec": original},
            {**model("가", 1, changed=True, estimate=1, revision=line["revision"]), "initial": original,
             "spec": {**original, "note": None, "cu_inner": "2"}}))
    assert db.execute("SELECT name,thickness,finish,note,layers,cu_inner FROM product WHERE id=1").fetchone() == (
        "제어", 2, "OSP", "원래 메모", 2, None)
    assert specs(db, "name", "thickness", "finish", "cu_inner") == [("가", 1.6, "HASL", "1"), ("가", 1.6, "HASL", "2")]


@pytest.mark.parametrize("from_list", [True, False])
def test_single_sizes_round_trip(db, quote, from_list):
    with db.transaction():
        app.create_order(db, new_order(model("단품", array_none=True, width=50, height=40, kit_width=60, kit_height=45)))
    finish_analysis(db)
    eid = quote_models(db, 1) if from_list else app.create_estimate(db, {"customer": 1})
    doc = sheet_of(db, eid)
    if not from_list:
        doc["rows"].append(app.order_model_row(db, eid, 1))
    row, = doc["rows"]
    assert row["cells"] == {"model": "단품", "type": "신규", "array": "무", "pcs_size": "50*40", "kit_size": "60*45", "kit": "10"}
    row["cells"]["price"] = "5"
    app.save_sheet(db, {"estimate": eid, "version": 1, **doc})
    with db.transaction():
        app.change_status(db, {"estimate": eid, "version": 2, "action": "complete"})
    result = app.estimate_models(db, eid)
    line, = result["models"]
    assert not result["notices"] and line["quantity"] == 10
    order_from(db, eid, {**line, "product": line["product_id"], "due_date": None, "changed": False})
    assert specs(db, "width", "height", "kit_width", "kit_height") == [(50, 40, 60, 45)] * 2


def test_single_kit_needs_pcs(db, quote):
    with pytest.raises(app.Invalid, match="PCS"), db.transaction():
        app.create_order(db, new_order(model("단품", array_none=True, kit_width=60, kit_height=45)))


def numeric_rows():
    return [{"product": 1, "cells": {"model": "제어", **fields}} for fields in [
        {"layers": "4,6", "thickness": "0T", "pcs_size": "?", "kit_size": "0x8", "array": "1.5*2", "pcs": "1,20"},
        {"layers": "4층", "thickness": "1.6T", "pcs_size": "100×80", "kit_size": "110 x 90 mm", "array": "2X3", "pcs": "1,200"},
        {"layers": "9007199254740992", "thickness": "0", "array": "9007199254740991*2", "pcs": "9007199254740992"},
        {"layers": "4개", "pcs": "4층", "array": "1*2mm", "pcs_size": "1..2*4"},
        {"pcs": "9,007,199,254,740,991 EA"},
    ]]


def test_bad_numbers_are_blank_with_original_text(db, sheet_estimate):
    db.execute("UPDATE product SET layers=6,thickness=2 WHERE id=1")
    db.execute("UPDATE estimate_revision SET sheet=%s", (json.dumps({"rows": numeric_rows()}),))
    result = app.estimate_models(db, 1)
    assert [line["quantity"] for line in result["models"]] == [None, 1200, None, None, 9007199254740991]
    fields = ("layers", "thickness", "width", "height", "kit_width", "kit_height", "array_cols", "array_rows")
    assert [tuple(line["spec"][k] for k in fields) for line in result["models"]] == [
        (None,) * 8, (4, 1.6, 100, 80, 110, 90, 2, 3), (None, None, 10, 10, None, None, None, None),
        (None, 2, None, None, None, None, None, None), (6, 2, 10, 10, None, None, None, None)]
    assert result["notices"] == [f"{r}번 줄의 {field} 읽지 못해 비웠습니다: {raw}" for r, field, raw in [
        (1, "층수를", "4,6"), (1, "두께를", "0T"), (1, "PCS 크기를", "?"), (1, "ARRAY를", "1.5*2"),
        (1, "KIT 크기를", "0x8"), (1, "수량을", "1,20"), (3, "층수를", "9007199254740992"), (3, "두께를", "0"),
        (3, "ARRAY를", "9007199254740991*2"), (3, "수량을", "9007199254740992"),
        (4, "층수를", "4개"), (4, "PCS 크기를", "1..2*4"), (4, "ARRAY를", "1*2mm"), (4, "수량을", "4층")]] + [NO_SPECS]


def test_numeric_migration(before_models, migrate):
    db = before_models
    original = {"rows": numeric_rows()}
    db.execute("UPDATE sales_order SET sheet=%s WHERE id=1", (json.dumps(original),))
    for _ in range(2):
        migrate("0015")
        assert specs(db, "layers", "thickness", "width", "array_cols")[:5] == [
            (None, None, None, None), (4, 1.6, 100, 2), (None, None, 10, None), (None, None, None, None), (None, None, 10, None)]
        assert [m[3] for m in models_of(db)] == [None, 1200, None, None, 9007199254740991]
        back()
        assert db.execute("SELECT sheet FROM sales_order WHERE id=1").fetchone()[0] == original
    migrate("0015")
    # 이미 이전한 DB는 원문과 값이 달라도 임의로 덮어쓰지 않는다.
    db.execute("""UPDATE order_model SET spec=jsonb_set(spec,'{layers}','46'),quantity=120 WHERE id=1""")
    migrate()
    assert db.execute("SELECT spec->'layers',quantity FROM order_model WHERE id=1").fetchone() == (46, 120)
    # 읽지 못해 수량을 비운 모델은 투입할 수 없다.
    with pytest.raises(app.Invalid, match="수량"), db.transaction():
        change(db, models_of(db)[2][0], "투입")
    assert db.execute("SELECT sheet FROM sales_order WHERE id=1").fetchone()[0] == original


def test_unchanged_two_layer_import_keeps_product_copper(db, sheet_estimate):
    db.execute("UPDATE product SET layers=4,cu_inner='2' WHERE id=1")
    db.execute("""UPDATE estimate_revision SET sheet=jsonb_set(sheet,'{rows,0,cells,layers}','"2층"')""")
    line = app.estimate_models(db, 1)["models"][0]
    order_from(db, 1, {**line, "product": 1, "initial": line["spec"], "due_date": None})
    assert specs(db, "layers", "cu_inner") == [(2, None)]
    assert db.execute("SELECT layers,cu_inner FROM product WHERE id=1").fetchone() == (4, "2")


def test_legacy_single_kit_not_reinterpreted(db, quote, web):
    with db.transaction():
        app.create_order(db, new_order(model("단품", array_none=True)))
    finish_analysis(db)
    db.execute("""UPDATE order_model SET spec=spec||'{"kit_width":60,"kit_height":45}'::jsonb""")
    with pytest.raises(app.Invalid, match="PCS"):
        quote_models(db, 1)
    eid = app.create_estimate(db, {"customer": 1})
    with pytest.raises(HTTPError) as error:
        urlopen(f"{web}/estimate-rows/{eid}/orders/1", timeout=5)
    assert error.value.code == 400 and "PCS" in error.value.read().decode()
    assert specs(db, "width", "kit_width") == [(None, 60)]


def test_order_size_edit_is_independent_of_product(db, quote):
    # 발주에서 가로만 바꿔도 발주의 세로를 유지한다. 제품의 크기는 비어 있다.
    a = model("제어", 1, width=50, height=40)
    with db.transaction():
        order = app.create_order(db, new_order(a))
    save(db, order, model("제어", 1, id=1, width=55, height=40))
    assert specs(db, "width", "height") == [(55, 40)]
    assert db.execute("SELECT width,height FROM product WHERE id=1").fetchone() == (None, None)


def test_unread_single_kit_reports_source_column(db, sheet_estimate):
    rows = [{"product": 1, "cells": {"model": "제어", "array": "무", "kit_size": "60×?", "kit": "0"}}]
    db.execute("UPDATE estimate_revision SET sheet=%s", (json.dumps({"rows": rows}),))
    result = app.estimate_models(db, 1)
    line, = result["models"]
    assert line["spec"]["width"] is None and line["spec"]["height"] is None and line["quantity"] is None
    assert result["notices"] == ["1번 줄의 KIT 크기를 읽지 못해 비웠습니다: 60×?", "1번 줄의 수량을 읽지 못해 비웠습니다: 0", NO_SPECS]


def test_two_lines_keep_independent_specs(db, quote):
    # 과거에 저장한 메모는 정규화해 다시 쓰지 않는다.
    db.execute("UPDATE product SET thickness=1.6,finish='HASL',note=' 기존 ' WHERE id=1")
    base = model("제어", 1, thickness=1.6, finish="HASL", note=" 과거 메모 ")
    with db.transaction():
        app.create_order(db, new_order(
            {**base, "initial": base["spec"], "spec": {**base["spec"], "thickness": 2}},
            {**base, "initial": base["spec"], "spec": {**base["spec"], "finish": "ENIG"}}))
    assert db.execute("SELECT thickness,finish,note FROM product WHERE id=1").fetchone() == (1.6, "HASL", " 기존 ")
    assert specs(db, "thickness", "finish") == [(2, "HASL"), (1.6, "ENIG")]
