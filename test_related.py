import json
from urllib.error import HTTPError
from urllib.request import urlopen

import psycopg
import pytest

import app
from database import connect
from test_transactions import post, simultaneous
from virtual_mail import supplement


@pytest.fixture
def estimate(db, quote):
    """메일 2는 보완 메일, 3은 아직 잇지 않은 메일이다."""
    db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','도면 추가'), ('다른 사람','납기 문의')")
    supplement(db, 2, quote, False)
    return app.create_estimate(db, {"quote": quote})


def links(db, eid):
    return db.execute("SELECT mid,note FROM estimate_mail WHERE estimate_id=%s ORDER BY mid", (eid,)).fetchall()


def test_linked_mails(db, quote, estimate):
    # 최초 메일은 견적요청에서 읽고 보완 메일은 처음부터 들어 있다.
    assert links(db, estimate) == [(2, "")]
    before = db.execute("SELECT version,sheet FROM estimate").fetchone()
    app.link_mail(db, {"estimate": estimate, "mail": 3, "note": " 납기 확인 "})
    app.link_mail(db, {"estimate": estimate, "mail": 2, "note": "도면"})
    assert links(db, estimate) == [(2, "도면"), (3, "납기 확인")]
    app.link_mail(db, {"estimate": estimate, "mail": 2, "remove": True})
    assert links(db, estimate) == [(3, "납기 확인")]
    # 견적서 내용이 아니므로 버전이 그대로여서 다른 화면에서 고치던 견적서를 저장할 수 있다.
    assert db.execute("SELECT version,sheet FROM estimate").fetchone() == before
    for wrong, error in (
        ({"mail": 1}, app.Invalid),
        ({"mail": 1, "remove": True}, app.Invalid),
        ({"mail": 3, "note": "가" * 301}, app.Invalid),
        ({"mail": 99}, app.Conflict),
        ({"mail": "3"}, ValueError),
        ({"mail": 3, "note": None}, ValueError),
        ({"estimate": 99, "mail": 3}, app.Conflict),
    ):
        with pytest.raises(error), db.transaction():
            app.link_mail(db, {"estimate": estimate, **wrong})

    # 복사한 견적서에는 보완 메일만 다시 들어가고 더 이은 메일은 따라가지 않는다.
    copy = app.copy_estimate(db, estimate)
    assert links(db, copy) == [(2, "")]
    # 연결한 메일은 삭제할 수 없고, 견적서를 삭제하면 연결만 사라진다.
    assert app.delete_record(db, "mail", 3, 0)[1]["links"] == [{"kind": "estimates", "id": estimate}]
    count = app.deletion_info(db, "estimates", estimate)["count"]
    assert app.delete_record(db, "estimates", estimate, count)[0] == 200
    assert links(db, estimate) == []
    assert app.delete_record(db, "mail", 3, 0) == (200, {})


def test_links_need_a_draft(db, estimate):
    db.execute("UPDATE estimate SET canceled=true")
    with pytest.raises(app.Conflict, match="취소"), db.transaction():
        app.link_mail(db, {"estimate": estimate, "mail": 3})
    db.execute("""UPDATE estimate SET canceled=false,drafting=false""")
    db.execute("INSERT INTO estimate_revision(estimate_id,revision,sheet,completed) SELECT id,1,sheet,now() FROM estimate")
    for change in ({"mail": 3}, {"mail": 2, "remove": True}):
        with pytest.raises(app.Conflict, match="완료"), db.transaction():
            app.link_mail(db, {"estimate": estimate, **change})
    assert links(db, estimate) == [(2, "")]


def test_link_and_delete_together(db, estimate, web):
    """메일을 잇는 동안 다른 화면에서 삭제해도 없는 메일이 이어지지 않는다."""
    with connect() as other:
        other.execute("SELECT 1")  # 삭제를 이 연결이 끝날 때까지 확정하지 않는다.
        assert app.delete_record(other, "mail", 3, 0) == (200, {})
        with connect() as blocked:
            blocked.execute("SET lock_timeout='200ms'")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                app.link_mail(blocked, {"estimate": estimate, "mail": 3})
    assert post(web + "/estimate-mails", {"estimate": estimate, "mail": 3}) == 409
    payload = {"estimate": estimate, "mail": 2, "note": "같은 메모"}
    assert simultaneous(web + "/estimate-mails", payload, payload) == [204, 204]
    assert links(db, estimate) == [(2, "같은 메모")]


def test_product_row(db, quote, estimate, web):
    db.execute("""UPDATE product SET material='FR-4',layers=4,thickness=2,cu_inner='1',psr_top='파랑',psr_bottom='x',
                  finish='HASL',width=80,height=100,note='주의',drill_holes=9 WHERE id=3""")

    def row(pid, eid=estimate):
        with urlopen(f"{web}/estimate-rows/{eid}/{pid}", timeout=3) as response:
            return json.load(response)

    expected = {"model": "전원", "type": "신규", "material": "FR-4", "layers": "4", "thickness": "2.0", "cu_inner": "1oz",
                "psr": "파랑/x", "finish": "HASL", "pcs_size": "80*100", "note": "주의"}
    assert row(3) == {"cells": expected, "product": 3}
    # 견적요청에서 정한 구분을 쓰고, 요청에 없는 제품은 새 품목과 같은 규칙을 따른다.
    db.execute("UPDATE quote_item SET type='수정' WHERE product_id=3")
    assert row(3)["cells"]["type"] == "수정"
    db.execute("DELETE FROM quote_item WHERE product_id=3")
    db.execute("UPDATE mail SET type='반복' WHERE id=1")
    assert row(3)["cells"]["type"] == "반복"
    # 다른 고객사의 제품이나 없는 견적서에는 넣을 수 없다.
    for wrong in ((2, estimate), (99, estimate), (3, 99)):
        with pytest.raises(HTTPError) as error:
            row(*wrong)
        assert error.value.code == 404


def test_canceled_request_takes_no_supplement(db, quote, web):
    db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','도면 추가'), ('담당자','도면 재추가')")
    url, link = web + "/supplement", {"id": 2, "quote": quote, "remove": False}
    assert post(url, link) == 204
    assert post(web + "/quote-status", {"quote": quote, "canceled": True}) == 204
    assert post(url, dict(link, id=3)) == 409
    # 이미 이은 메일은 그대로 두고, 잘못 이은 것은 취소한 뒤에도 풀 수 있다.
    assert db.execute("SELECT mid FROM quote_extra").fetchall() == [(2,)]
    assert post(url, dict(link, remove=True)) == 204
    assert post(web + "/quote-status", {"quote": quote, "canceled": False}) == 204
    assert post(url, dict(link, id=3)) == 204
