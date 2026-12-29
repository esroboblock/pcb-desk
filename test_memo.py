"""견적요청의 업무 메모와, 요청 수량과 생산 판정을 지우고 견적요청의 메일을 견적서에 잇는 마이그레이션."""

from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config

import app
from test_transactions import post

import pytest


pytestmark = pytest.mark.module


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
    assert post(web + "/quote-status", {"quote": quote, "canceled": True, "reason": "중복"}) == 204
    assert save("취소한 뒤", memo()) == 409
    assert post(web + "/quote-status", {"quote": quote, "canceled": False}) == 204
    app.estimates.draft_from_items(db, quote, record=app.record)
    assert "가가" not in db.execute("SELECT sheet::text FROM estimate").fetchone()[0]
    assert save("", memo()) == 409
    assert memo() == "가" * 5000


def test_existing_requests_and_estimates(empty_database, migrate):
    migrate("0012")
    with psycopg.connect(empty_database, autocommit=True) as db:
        db.execute("""
            INSERT INTO customer(name) VALUES ('테스트 전자');
            INSERT INTO mail(title) VALUES ('견적서 있음'), ('견적서 없음'), ('더 이은 메일');
            INSERT INTO quote(mid,customer_id,number,memo) VALUES (1,1,'Q1','확인 중'), (2,1,'Q2','');
            INSERT INTO product(customer_id,code,name) VALUES (1,'P-1','보드');
            INSERT INTO quote_item(quote_id,product_id,quantity,array_cols,array_rows,type,verdict,reason)
                VALUES (1,1,5,2,3,'수정','생산 불가','재고 없음'), (2,1,6,NULL,NULL,'신규','생산 가능','');
            INSERT INTO estimate(quote_id,customer_id,number,sheet) VALUES
                (1,NULL,'E1','{"rows": [{"cells": {"pcs": "5"}, "product": 1}]}'), (NULL,1,'E2','{"rows": []}'), (1,NULL,'E3',NULL);
            INSERT INTO estimate_mail(estimate_id,mid,note) VALUES (1,3,'도면'), (2,1,'전화 문의 뒤')
        """)
        kept = "SELECT quote_id,product_id,array_cols,array_rows,type FROM quote_item ORDER BY id"
        before = db.execute(kept).fetchall(), db.execute("SELECT * FROM estimate ORDER BY id").fetchall()
        migrate("0035")
        # 견적서에는 견적요청에서 분석한 제품만 더해진다.
        estimates = db.execute("SELECT * FROM estimate ORDER BY id").fetchall()
        assert (db.execute(kept).fetchall(), [row[:-1] for row in estimates]) == before
        assert [row[-1] for row in estimates] == [[1], [], []]
        columns = "SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='quote_item'"
        assert not {"quantity", "verdict", "reason"} & {name for name, in db.execute(columns)}
        assert db.execute("SELECT memo FROM quote ORDER BY id").fetchall() == [("확인 중",), ("",)]
        # 견적요청이 있는 견적서에는 그 메일이 이어진다. 이미 이은 메일과 메모는 그대로다.
        links = "SELECT * FROM estimate_mail ORDER BY estimate_id,mid"
        assert db.execute(links).fetchall() == [(1, 1, ""), (1, 3, "도면"), (2, 1, "전화 문의 뒤"), (3, 1, "")]
        # 되돌려도 지운 값은 돌아오지 않는다. 견적서를 만든 요청은 생산 가능으로 본다.
        command.downgrade(Config(str(Path(__file__).with_name("alembic.ini"))), "0012")
        assert db.execute("SELECT quantity,verdict,reason FROM quote_item ORDER BY id").fetchall() == [
            (1, "생산 가능", ""), (1, "미판정", "")]
        assert db.execute(kept).fetchall() == before[0]
        assert db.execute(links).fetchall() == [(1, 3, "도면"), (2, 1, "전화 문의 뒤")]
