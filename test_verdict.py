"""견적요청의 업무 메모와 요청 제품의 생산 판정."""

import psycopg
import pytest

import app
from test_transactions import approve, post, simultaneous


@pytest.fixture
def judge(db, quote):
    def save(item, verdict, reason=""):
        with db.transaction():
            app.save_verdict(db, {"quote": quote, "action": "one", "item": item, "verdict": verdict, "reason": reason})

    return save


def verdicts(db):
    return db.execute("SELECT verdict,reason FROM quote_item ORDER BY id").fetchall()


def test_memo(db, quote, web):
    def save(memo, before=""):
        return post(web + "/quote-memo", {"quote": quote, "memo": memo, "before": before})

    def memo():
        return db.execute("SELECT memo FROM quote").fetchone()[0]

    assert save("첫 줄\r\n  둘째 줄 <b>\n\n") == 204
    assert memo() == "첫 줄\n  둘째 줄 <b>"
    # 다른 화면에서 고친 메모는 덮어쓰지 않는다.
    assert save("예전 화면에서 적음") == 409
    assert memo() == "첫 줄\n  둘째 줄 <b>"
    assert save("가" * 5001, memo()) == 400
    assert save("가" * 5000, memo()) == 204
    assert save(None, memo()) == 400
    assert post(web + "/quote-status", {"quote": quote, "canceled": True}) == 204
    assert save("취소한 뒤", memo()) == 409
    assert post(web + "/quote-status", {"quote": quote, "canceled": False}) == 204
    app.create_estimate(db, {"quote": quote})
    assert "가가" not in db.execute("SELECT sheet::text FROM estimate").fetchone()[0]
    assert save("", memo()) == 204
    assert memo() == ""


def test_verdict_rules(db, quote, web, judge):
    db.execute("UPDATE quote_item SET verdict='미판정'")
    for reason in ("", "  ", "가" * 301):
        with pytest.raises(app.Invalid):
            judge(1, "생산 불가", reason)
    judge(1, "생산 불가", " 드릴이 너무 작음 ")
    assert verdicts(db) == [("생산 불가", "드릴이 너무 작음"), ("미판정", "")]
    with pytest.raises(app.Conflict, match="미판정 1개, 생산 불가 1개"):
        app.create_estimate(db, {"quote": quote})
    # 한꺼번에 바꿀 때 생산 불가로 적어 둔 제품과 화면에 없던 제품은 그대로 둔다.
    app.update_item(db, {"quote": quote, "action": "create", "name": "나중에 넣은 제품", "quantity": 1})
    url, every = web + "/quote-verdicts", {"quote": quote, "action": "all", "items": [1, 2]}
    assert post(url, every) == 204
    assert [verdict for verdict, _ in verdicts(db)] == ["생산 불가", "생산 가능", "미판정"]
    assert post(web + "/estimates", {"quote": quote}) == 409
    judge(3, "생산 가능")
    with pytest.raises(app.Conflict, match=r"\(생산 불가 1개\)"):
        app.create_estimate(db, {"quote": quote})
    # 판정을 바꾸면 사유는 지운다.
    judge(1, "생산 가능", "남은 사유")
    assert verdicts(db) == [("생산 가능", "")] * 3
    assert post(web + "/estimates", {"quote": quote}) == 201
    # 복사와 새 리비전은 판정과 상관없다.
    judge(1, "생산 불가", "재고 없음")
    assert post(web + "/estimates", {"copy": 1}) == 201

    one = {"quote": quote, "action": "one", "item": 1, "verdict": "생산 가능"}
    assert post(url, dict(one, item=99)) == 409
    for wrong in ({"verdict": "보류"}, {"item": "1"}, {"action": "none"}, {"reason": 3}):
        assert post(url, dict(one, **wrong)) == 400
    assert post(url, dict(every, items=["1"])) == 400
    db.execute("UPDATE estimate SET canceled=true")
    assert post(web + "/quote-status", {"quote": quote, "canceled": True}) == 204
    assert post(url, one) == post(url, every) == 409
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE quote_item SET verdict='생산 불가',reason='' WHERE id=2")


def test_changes_need_a_new_verdict(db, quote, judge):
    db.execute("INSERT INTO mail(sender_company_id) VALUES (1)")
    other = app.create_quote(db, 2, 1)
    app.update_item(db, {"quote": other, "action": "add", "product": 1, "quantity": 1})
    assert verdicts(db)[2] == ("미판정", "")
    saved = {"material": "FR-4", "thickness": 1.6, "width": 10, "height": 20}
    same = {**saved, "quote": quote, "action": "update", "item": 1, "name": "제어", "quantity": 120,
            "array_cols": 2, "array_rows": 1, "kit_width": 20, "kit_height": 20}
    app.update_item(db, same)

    def after(change):
        """이 요청의 품목 1, 품목 2와 다른 요청의 같은 제품이 판정을 유지했는지 돌려준다."""
        approve(db)
        change()
        return [verdict == "생산 가능" for verdict, _ in verdicts(db)]

    def update(**change):
        return after(lambda: app.update_item(db, dict(same, **change)))

    for change in ({}, {"quantity": 9}, {"note": "주의"}, {"type": "수정"}, {"name": "새 이름"}):
        assert update(**change) == [True, True, True], change
    assert after(lambda: app.update_item(db, {"quote": quote, "action": "edit", "item": 1, "quantity": 7})) == [True] * 3
    # ARRAY와 KIT 크기는 이 요청에서만, 제품의 사양과 크기는 그 제품이 든 모든 요청에서 다시 판정한다.
    for change in ({"array_cols": 3}, {"array_none": True}, {"kit_width": 21}, {"kit_width": None, "kit_height": None}):
        assert update(**change) == [False, True, True], change
        app.update_item(db, same)
    for change in ({"thickness": 2}, {"height": 21}, {"min_drill": 0.2}):
        assert update(**change) == [False, True, False], change
        app.update_item(db, same)
    specs = {**saved, "product": 1}
    assert after(lambda: app.update_specs(db, dict(specs, note="메모만"))) == [True] * 3
    assert after(lambda: app.update_specs(db, dict(specs, layers=4))) == [False, True, False]
    assert after(lambda: app.save_size(db, {"product": 1, "width": 10, "height": 20})) == [True] * 3
    assert after(lambda: app.save_size(db, {"product": 1, "width": 20, "height": 10})) == [False, True, False]
    # 생산 불가의 사유도 사양을 고치면 지운다.
    judge(1, "생산 불가", "너무 두꺼움")
    app.update_specs(db, specs)
    assert verdicts(db)[0] == ("미판정", "")

    combo = {"quote": quote, "items": [1, 2]}
    assert after(lambda: app.save_combo(db, dict(combo, action="create"))) == [True] * 3
    size = {"quote": quote, "action": "size", "combo": 1, "kit_width": 180, "kit_height": 40}
    assert after(lambda: app.save_combo(db, size)) == [False, False, True]
    assert after(lambda: app.save_combo(db, size)) == [True] * 3
    # 조합한 품목은 조합의 KIT 크기를 쓰므로 따로 적은 크기를 보내도 바뀌지 않는다.
    app.update_item(db, same)
    assert update(kit_width=77) == [True] * 3
    assert after(lambda: app.save_combo(db, {"quote": quote, "action": "release", "combo": 1})) == [True] * 3


def test_same_product_in_two_requests(db, quote, web):
    """두 견적요청에서 같은 제품을 동시에 고쳐도 서로 기다리다 실패하지 않는다."""
    db.execute("INSERT INTO mail(sender_company_id) VALUES (1)")
    other = app.create_quote(db, 2, 1)
    app.update_item(db, {"quote": other, "action": "add", "product": 1, "quantity": 1})
    items = [(quote, 1), (other, 3)]
    for thickness in range(1, 9):
        approve(db)
        changes = [{"quote": qid, "action": "update", "item": item, "name": "제어", "quantity": 1, "thickness": thickness + n / 2}
                   for n, (qid, item) in enumerate(items)]
        assert simultaneous(web + "/quote-items", *changes) == [204, 204]
        assert [verdict for verdict, _ in verdicts(db)] == ["미판정", "생산 가능", "미판정"]


def test_existing_items_get_verdicts(empty_database, migrate):
    migrate("0009")
    with psycopg.connect(empty_database, autocommit=True) as db:
        db.execute("""
            INSERT INTO customer(name) VALUES ('테스트 전자');
            INSERT INTO mail(title) VALUES ('견적서 있음'), ('견적서 없음'), ('취소한 견적서');
            INSERT INTO quote(mid,customer_id,number) VALUES (1,1,'Q1'), (2,1,'Q2'), (3,1,'Q3');
            INSERT INTO product(customer_id,code,name) VALUES (1,'P-1','보드');
            INSERT INTO quote_item(quote_id,product_id,quantity) VALUES (1,1,5), (2,1,6), (3,1,7);
            INSERT INTO estimate(quote_id,number,sheet,canceled) VALUES (1,'E1','{"rows": []}',false), (3,'E3','{"rows": []}',true)
        """)
        migrate()
        assert verdicts(db) == [("생산 가능", ""), ("미판정", ""), ("생산 가능", "")]
        assert db.execute("SELECT DISTINCT memo FROM quote").fetchall() == [("",)]
        assert db.execute("SELECT quantity FROM quote_item ORDER BY id").fetchall() == [(5,), (6,), (7,)]
