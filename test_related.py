import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import urlopen

import psycopg
import pytest

import app
from conftest import seen
from database import connect
from test_transactions import post, simultaneous


pytestmark = pytest.mark.integration


@pytest.fixture
def estimate(db, quote):
    """메일 1은 견적요청의 메일, 2는 견적서에 더 이은 메일, 3은 아직 잇지 않은 메일이다."""
    db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','도면 추가'), ('다른 사람','납기 문의')")
    eid = app.estimates.draft_from_items(db, quote, record=app.record)
    assert links(db, eid) == [(1, "")]
    app.link_mail(db, {"estimate": eid, "action": "link", "mail": 2})
    return eid


def links(db, eid):
    return db.execute("SELECT mid,note FROM estimate_mail WHERE estimate_id=%s ORDER BY mid", (eid,)).fetchall()


def current_link(db, estimate, mid):
    version = db.execute("SELECT xmin::text FROM quote_mail WHERE quote_id=%s AND mid=%s",
                         (estimate, mid)).fetchone()[0]
    return dict(estimate=estimate, mail=mid, version=version)


def test_linked_mails(db, quote, estimate):
    before = db.execute("SELECT version,sheet FROM estimate").fetchone()
    app.link_mail(db, {"estimate": estimate, "action": "link", "mail": 3, "note": " 납기 확인 "})
    app.link_mail(db, {**current_link(db, estimate, 2), "action": "update", "note": "도면"})
    assert links(db, estimate) == [(1, ""), (2, "도면"), (3, "납기 확인")]
    # 원본은 메모만 고칠 수 있고 해제할 수 없다.
    app.link_mail(db, {**current_link(db, estimate, 1), "action": "update", "note": "처음 문의"})
    assert links(db, estimate)[0] == (1, "처음 문의")
    with pytest.raises(app.Conflict):
        app.link_mail(db, dict(current_link(db, estimate, 1), action="remove"))
    app.link_mail(db, dict(current_link(db, estimate, 2), action="remove"))
    assert links(db, estimate) == [(1, "처음 문의"), (3, "납기 확인")]
    # 견적서 내용이 아니므로 버전이 그대로여서 다른 화면에서 고치던 견적서를 저장할 수 있다.
    assert db.execute("SELECT version,sheet FROM estimate").fetchone() == before
    for wrong, error in (
        ({"mail": 3, "note": "가" * 301}, app.Invalid),
        ({"mail": 99}, app.Conflict),
        ({"mail": "3"}, ValueError),
        ({"mail": 3, "note": None}, ValueError),
        ({"estimate": 99, "mail": 3}, app.Conflict),
    ):
        with pytest.raises(error), db.transaction():
            app.link_mail(db, {"estimate": estimate, "action": "link", **wrong})

    copy = app.copy_estimate(db, estimate)
    assert not links(db, copy)
    assert app.delete_record(db, "mail", 1, 0)[1]["links"] == [{"kind": "quotes", "id": quote}]
    assert app.delete_record(db, "mail", 3, 0)[1]["links"] == [{"kind": "estimates", "id": estimate}]
    assert app.delete_record(db, "estimates", estimate, 2)[0] == 409
    app.link_mail(db, dict(current_link(db, estimate, 3), action="remove"))
    assert app.delete_record(db, "mail", 3, 0) == (200, {})


@pytest.mark.parametrize("stage", ["접수", "분석 중", "견적 대기", "작성 중", "발행 완료", "발송 완료"])
def test_links_in_every_stage(db, quote, stage):
    """어느 단계에서나 메일을 잇고 메모를 고치고 뺀다. 견적의 단계와 버전, 발행본, 발신 기록은 그대로다. 취소한 견적만 막는다."""
    db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','도면 추가'), ('다른 사람','납기 문의')")
    early = stage in ("접수", "분석 중")
    if early:
        db.execute("UPDATE quote SET stage=%s", (stage,))
    else:
        app.estimates.draft_from_items(db, quote, record=app.record)
        db.execute("UPDATE quote SET stage=%s,drafting=%s", (stage, stage in ("견적 대기", "작성 중")))
    if stage in ("발행 완료", "발송 완료"):
        db.execute("INSERT INTO quote_revision(quote_id,revision,sheet,sent) SELECT id,1,sheet,CASE WHEN stage='발송 완료' THEN now() END FROM quote")
    if stage == "발송 완료":
        db.execute("INSERT INTO quote_send(quote_id,revision,sender) VALUES (1,1,'가')")
    kept = lambda: [db.execute(f"SELECT to_jsonb(t) FROM {table} t ORDER BY 1").fetchall() for table in ("quote", "quote_revision", "quote_send", "quote_item")]  # noqa: E731
    before, first = kept(), links(db, quote)
    assert before[0][0][0]["stage"] == stage and first == ([] if early else [(1, "")])
    app.link_mail(db, {"estimate": quote, "action": "link", "mail": 3, "note": "추가 자료"})
    app.link_mail(db, {**current_link(db, quote, 3), "action": "update", "note": "도면"})
    assert links(db, quote) == [*first, (3, "도면")]
    app.link_mail(db, {**current_link(db, quote, 3), "action": "remove"})
    assert links(db, quote) == first and kept() == before
    app.link_mail(db, {"estimate": quote, "action": "link", "mail": 3, "note": "도면"})
    # 견적서를 만들기 전에는 원본 메일이 연결 표에 없지만 이미 이어진 것이다.
    with pytest.raises(app.Conflict, match="원본"), db.transaction():
        app.link_mail(db, {"estimate": quote, "action": "link", "mail": 1})
    if early:
        app.estimates.draft_from_items(db, quote, record=app.record)
        assert links(db, quote) == [(1, ""), (3, "도면")]
        first = [(1, "")]
    db.execute("UPDATE quote SET canceled=true")
    link = current_link(db, quote, 3)
    for refused in ({"mail": 2, "action": "link"}, {**link, "action": "remove"}, {**link, "action": "update", "note": "변경"}):
        with pytest.raises(app.Conflict, match="취소"), db.transaction():
            app.link_mail(db, {"estimate": quote, **refused})
    assert links(db, quote) == [*first, (3, "도면")]


def test_link_and_order_together(db, registered_products):
    """메일을 견적에 잇는 동안 그 메일로 그 견적의 발주를 올려도 서로를 기다리다 실패하지 않는다."""
    from test_estimate import change, finish_reanalysis, priced, save
    from test_order import brought, new_order
    from test_permissions import client

    db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','발주')")
    app.create_estimate(db, {"customer": 1})
    save(db, [{**priced()[0], "product": 1}])
    finish_reanalysis(db)
    for action in ("complete", "revise"):
        change(db, action)
    issued = {**brought(app.estimate_models(db, 1)["models"][0]), "estimate": 1, "revision": 1}
    user, answers = lambda: client("orders", "quotes", "products", "estimates"), []  # noqa: E731
    waiting = "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'"
    with ThreadPoolExecutor(2) as pool, connect() as first:
        # 발주가 메일을 잠근 채 고객사를 기다리는 동안 잇는 요청이 들어온다.
        first.execute("SELECT 1 FROM customer WHERE id=1 FOR UPDATE")
        for count, (path, data) in enumerate((("/orders", new_order(issued, mails=[2])), ("/estimate-mails", {"estimate": 1, "action": "link", "mail": 2})), 1):
            answers.append(pool.submit(user().post, path, json=data))
            end = time.monotonic() + 10
            while db.execute(waiting).fetchone()[0] < count:
                assert time.monotonic() < end, f"{path}이 기다리지 않았습니다."
                time.sleep(.01)
        first.commit()
        assert [answer.result(20).status_code for answer in answers] == [201, 204]
    assert links(db, 1) == [(2, "")] and db.execute("SELECT mid FROM order_mail").fetchall() == [(2,)]


def test_same_mail_together(db, estimate, web):
    """두 사람이 같은 메일을 동시에 이으면 하나만 되고 나머지는 까닭을 받는다."""
    link = {"estimate": estimate, "action": "link", "mail": 3}
    assert simultaneous(web + "/estimate-mails", link, link, link) == [204, 409, 409]
    assert links(db, estimate) == [(1, ""), (2, ""), (3, "")]


def test_link_and_delete_together(db, estimate, web):
    """메일을 잇는 동안 다른 화면에서 삭제해도 없는 메일이 이어지지 않는다."""
    with connect() as other:
        other.execute("SELECT 1")  # 삭제를 이 연결이 끝날 때까지 확정하지 않는다.
        assert app.delete_record(other, "mail", 3, 0) == (200, {})
        with connect() as blocked:
            blocked.execute("SET lock_timeout='200ms'")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                app.link_mail(blocked, {"estimate": estimate, "action": "link", "mail": 3})
    assert post(web + "/estimate-mails", {"estimate": estimate, "action": "link", "mail": 3}) == 409
    payload = {**current_link(db, estimate, 2), "action": "update", "note": "같은 메모"}
    assert simultaneous(web + "/estimate-mails", payload, payload) == [204, 409]
    assert links(db, estimate) == [(1, ""), (2, "같은 메모")]


def test_quote_single_kit_cannot_become_pcs(db, quote, web):
    estimate = app.create_estimate(db, {"customer": 1})
    # 예전 요청이거나 나중에 제품 크기를 지웠다면 잘못된 단품 견적서를 만들지 않는다.
    db.execute("UPDATE quote_item SET array_none=true,kit_width=60,kit_height=45 WHERE product_id=1")
    with pytest.raises(app.Invalid, match="PCS 크기"):
        app.estimates.draft_from_items(db, quote, record=app.record)
    with pytest.raises(HTTPError) as error:
        urlopen(f"{web}/estimate-rows/{estimate}/1", timeout=5)
    assert error.value.code == 400 and "PCS 크기" in json.load(error.value)["message"]
    assert db.execute("SELECT count(*) FROM estimate").fetchone() == (1,)
    # 조합의 공유 KIT는 개별 제품의 PCS가 없어도 허용한다.
    app.save_combo(db, {"quote": quote, "action": "create", "items": [1, 2]})
    app.save_combo(db, {"quote": quote, "action": "size", "combo": 1, "kit_width": 90, "kit_height": 70})
    app.update_item(db, {"quote": quote, "action": "update", "item": 1, "name": "제어", "array_none": True, "seen": seen(db, item=1)})
    eid = app.estimates.draft_from_items(db, quote, record=app.record)
    rows = db.execute("SELECT sheet->'rows' FROM estimate WHERE id=%s", (eid,)).fetchone()[0]
    assert rows[0]["cells"]["kit_size"] == "90*70" and "kit_size" in rows[1]["merged"]


def test_product_row(db, quote, estimate, web):
    db.execute("""UPDATE product SET material='FR-4',layers=4,thickness=2,cu_inner='1',psr_top='파랑',psr_bottom='x',
                  finish='HASL',width=80,height=100,note='주의',drill_holes=9 WHERE id=3""")

    def row(pid, eid=estimate):
        with urlopen(f"{web}/estimate-rows/{eid}/{pid}", timeout=3) as response:
            return json.load(response)

    # 이 견적서의 견적요청에 든 제품이면 거기에 적은 ARRAY, KIT 크기, 구분을 넣는다.
    db.execute("UPDATE quote_item SET type='수정',array_cols=2,array_rows=3,kit_width=170,kit_height=310.5 WHERE product_id=3")
    expected = {"model": "전원", "type": "수정", "material": "FR-4", "layers": "4", "thickness": "2.0", "cu_inner": "1oz",
                "psr": "파랑/x", "finish": "HASL", "array": "2*3", "pcs_size": "80*100", "kit_size": "170*310.5", "note": "주의"}
    assert row(3) == {"cells": expected, "product": 3}

    # 아니면 취소하지 않은 가장 최근 견적요청의 값이고 구분은 반복이다. 메일에 적힌 구분은 쓰지 않는다.
    db.execute("DELETE FROM quote_item WHERE product_id=3")
    db.execute("UPDATE mail SET type='신규'")
    for mid, values in ((2, "1,2,11,12"), (3, "4,5,410,520")):
        qid = app.create_quote(db, mid, 1)
        db.execute(f"""INSERT INTO quote_item(quote_id,product_id,type,array_cols,array_rows,kit_width,kit_height)
                       VALUES ({qid},3,'수정',{values})""")
    cells = {**expected, "type": "반복"}
    assert row(3)["cells"] == {**cells, "array": "4*5", "kit_size": "410*520"}
    db.execute("UPDATE quote SET canceled=true WHERE mid=3")
    assert row(3)["cells"] == {**cells, "array": "1*2", "kit_size": "11*12"}
    db.execute("UPDATE quote_item SET array_none=true,array_cols=NULL,array_rows=NULL,kit_width=NULL,kit_height=NULL WHERE product_id=3")
    alone = {key: value for key, value in cells.items() if key != "pcs_size"}
    assert row(3)["cells"] == {**alone, "array": "무", "kit_size": "80*100"}
    # 견적요청에 넣은 적이 없으면 1×1이다.
    db.execute("DELETE FROM quote_item WHERE product_id=3")
    first = {key: value for key, value in cells.items() if key != "kit_size"}
    assert row(3)["cells"] == {**first, "array": "1*1"}
    # 다른 고객사의 제품이나 없는 견적서에는 넣을 수 없다.
    for wrong in ((2, estimate), (99, estimate), (3, 99)):
        with pytest.raises(HTTPError) as error:
            row(*wrong)
        assert error.value.code == 404


@pytest.mark.parametrize("mid", [1, 2])
def test_delayed_note_cannot_relink(db, estimate, web, mid):
    url = web + "/estimate-mails"
    link = dict(estimate=estimate, mail=mid)
    old = current_link(db, estimate, mid)
    if mid == 1:
        assert post(url, dict(old, action="remove")) == 409
        assert mid in dict(links(db, estimate))
        return
    delayed = dict(old, action="update", note="늦은 메모")
    assert post(url, dict(old, action="remove")) == 204
    assert post(url, delayed) == 409
    assert mid not in dict(links(db, estimate))
    assert post(url, dict(link, action="link", note="재연결")) == 204
    assert post(url, dict(link, action="link", note="중복")) == 409
    assert dict(links(db, estimate))[mid] == "재연결"


@pytest.mark.parametrize("new_note", ["B 새 메모", ""])
def test_old_screen_cannot_change_reconnected_mail(db, estimate, web, new_note):
    url = web + "/estimate-mails"
    link = dict(estimate=estimate, mail=2)
    old = current_link(db, estimate, 2)
    assert post(url, dict(old, action="remove")) == 204
    assert post(url, dict(link, action="link", note=new_note)) == 204
    assert post(url, dict(old, action="update", note="A 이전 화면")) == 409
    assert post(url, dict(old, action="remove")) == 409
    assert dict(links(db, estimate))[2] == new_note
