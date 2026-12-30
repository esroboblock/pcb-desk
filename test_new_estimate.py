"""견적요청 없이 고객사만 골라 만드는 견적서."""

import pytest
from alembic import command
from alembic.config import Config

import app
from conftest import handoff_data
from test_estimate import change, finish_reanalysis, row, save, sheet_of, status
from test_related import current_link, links
from test_transactions import post, simultaneous


pytestmark = pytest.mark.module


@pytest.fixture
def blank(db, registered_products):
    return app.create_estimate(db, {"customer": 1})


def test_new_estimate(db, quote, web):
    day, today = db.execute("""SELECT to_char(now() AT TIME ZONE 'Asia/Seoul', 'YYMMDD'),
                                      to_char(now() AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD')""").fetchone()
    requests = [{"customer": 1}, handoff_data(db, quote), {"customer": 2}]
    assert simultaneous(web + "/estimates", *requests) == [201] * 3
    # 번호는 견적요청으로 만든 견적서와 함께 이어진다.
    numbers = db.execute("SELECT number FROM estimate ORDER BY number").fetchall()
    assert numbers == [(f"E-{day}{n:04}",) for n in (1, 2, 3)]
    eid, document = db.execute("SELECT id,sheet FROM estimate WHERE customer_id=2").fetchone()
    assert (status(db, eid), document["rows"]) == ("작성 중", [])
    assert (document["head"]["company"], document["head"]["person"], document["head"]["date"]) == ("다른 고객", "", today)
    for wrong, code in (({"customer": 99}, 409), ({"customer": "1"}, 400), ({"customer": None}, 400)):
        assert post(web + "/estimates", wrong) == code
    assert db.execute("SELECT id,mid FROM quote WHERE id=1").fetchone() == (quote, 1)
    assert db.execute("SELECT count(*) FROM quote WHERE mid IS NULL").fetchone() == (2,)


def test_same_flow_without_a_request(db, blank):
    with pytest.raises(app.Invalid, match="품목"):
        change(db, "complete")
    cells = dict(model="새 보드", type="신규", material="FR-4", layers=2, thickness=1.6, cu_outer="1oz", psr="녹색",
                 silk="흰색", finish="HASL", array="무", kit_size="100*80", kit=10, price=500)
    assert save(db, [row(manual=["kit"], **cells)])[0]["cells"]["amount"] == "5000"
    assert status(db) == "작성 중"
    change(db, "cancel")
    assert status(db) == "취소"
    change(db, "resume")
    finish_reanalysis(db)
    change(db, "complete")
    change(db, "send")
    assert status(db) == "발송 완료"
    change(db, "revise")
    change(db, "discard")
    assert status(db) == "발송 완료"
    copy = app.create_estimate(db, {"copy": blank})
    assert db.execute("SELECT quote_id,customer_id FROM estimate WHERE id=%s", (copy,)).fetchone() == (None, 1)
    original, = sheet_of(db, blank)["rows"]
    copied, = sheet_of(db, copy)["rows"]
    assert copied["cells"] == original["cells"]
    assert copied["quote_item"] != original["quote_item"]
    assert copied["price_id"] != original["price_id"]
    assert db.execute("SELECT quote_id,item_id FROM quote_price WHERE id=%s",
                      (copied["price_id"],)).fetchone() == (copy, copied["quote_item"])


def test_fill_from_products_and_mail(db, blank, quote, web):
    db.execute("UPDATE quote_item SET array_cols=NULL,array_rows=NULL WHERE id=1")
    # 고른 고객사의 제품만 넣는다. 이미 있던 모델이므로 구분은 반복이다. 지난 요청의 ARRAY가 미입력이면 비워 둔다.
    assert app.product_row(db, blank, 1)["cells"] == {"model": "제어", "type": "반복"}
    with pytest.raises(LookupError):
        app.product_row(db, blank, 2)

    # 처음에는 이어진 메일이 없다.
    assert links(db, blank) == []
    link = {"action": "link", "estimate": blank, "mail": 1, "note": "전화 문의 뒤 받은 메일"}
    assert post(web + "/estimate-mails", link) == 204
    assert links(db, blank) == [(1, "전화 문의 뒤 받은 메일")]
    assert post(web + "/estimate-mails", dict(current_link(db, blank, 1), action="remove")) == 204
    assert links(db, blank) == []


def test_customer_with_an_estimate_is_kept(db, blank):
    db.execute("INSERT INTO customer(name) VALUES ('메일 없는 고객')")
    eid = app.create_estimate(db, {"customer": 3})
    code, info = app.delete_record(db, "customers", 3, 0)
    assert (code, info["links"]) == (409, [{"kind": "estimates", "id": eid}])
    assert app.delete_record(db, "estimates", eid, 0)[0] == 409
    assert app.delete_record(db, "customers", 3, 0)[0] == 409


def test_downgrade_keeps_estimates_without_a_request(db, blank, migrate):
    config = Config("alembic.ini")
    command.downgrade(config, "0035")
    with pytest.raises(RuntimeError, match="견적요청 없이"):
        command.downgrade(config, "0010")
    assert db.execute("SELECT customer_id FROM estimate").fetchall() == [(1,)]
    db.execute("DELETE FROM estimate WHERE id=%s", (blank,))
    command.downgrade(config, "0010")
    migrate()
