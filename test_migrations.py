"""사양서·공정(0017, 0018)이 발신 원본 연결(0017_sent)과 0019에서, 업무 이력(0018_history)과 0020에서 만난다. 0021과 0022가 그 뒤를 잇는다."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import DBAPIError

import app
from backend.processes import service as process
from database import connect
from test_order import model, new_order

pytestmark = pytest.mark.common

CONFIG = Config(str(Path(__file__).with_name("alembic.ini")))
SPEC_TABLES = ["spec_sheet", "order_model", "process_scan", "process_place", "process_board"]
MAIL_TABLES = ["mail", "external_mail", "mail_dispatch"]
HISTORY = ["business_history"]


def shape(db):
    """표, 열, 제약, 색인, 트리거를 이름과 내용으로 읽는다. 열의 순서는 보지 않는다."""
    here = "(SELECT current_schema()::regnamespace)"
    return [db.execute(query).fetchall() for query in (
        "SELECT table_name,column_name,data_type,is_nullable,column_default,is_identity FROM information_schema.columns WHERE table_schema=current_schema() ORDER BY 1,2",
        f"SELECT conrelid::regclass::text,conname,pg_get_constraintdef(oid) FROM pg_constraint WHERE connamespace={here} AND contype<>'n' ORDER BY 1,2",
        "SELECT indexname,replace(indexdef,current_schema()||'.','') FROM pg_indexes WHERE schemaname=current_schema() ORDER BY 1",
        f"SELECT tgrelid::regclass::text,tgname FROM pg_trigger JOIN pg_class c ON c.oid=tgrelid WHERE c.relnamespace={here} AND NOT tgisinternal ORDER BY 1,2",
        f"SELECT proname,prosrc FROM pg_proc WHERE pronamespace={here} ORDER BY 1")]


def version(db):
    return [row[0] for row in db.execute("SELECT version_num FROM alembic_version ORDER BY 1")]


def read(db, tables):
    return {name: [row[0] for row in db.execute(f"SELECT to_jsonb(t) FROM {name} t ORDER BY to_jsonb(t)::text")] for name in tables}


def remove_price_refs(models):
    for model in models:
        for key in ("quote_item_id", "price_id", "analysis_source"):
            assert model.pop(key, None) is None


def remove_review_fields(tables):
    for row in tables.get("quote", []):
        row.pop("review_version", None)
    for row in tables.get("quote_item", []):
        for key in ("analysis_required", "analysis_result", "analysis_source", "update_product", "confirmed_at"):
            del row[key]


def legacy_quote_snapshot(tables):
    legacy = dict(tables)
    for table in ("quote", "quote_item"):
        legacy[table] = [(dict(row),) for row, in tables[table]]
    remove_review_fields({name: [row for row, in legacy[name]] for name in ("quote", "quote_item")})
    return legacy


def without_0021(tables):
    """0021까지 내린 모양. 제품과 발주 모델에 SILK 방식의 빈 칸이 생기고 취소 사유와 고객사의 버전, 이은 담당자가 없어지는 것 말고는 그대로다."""
    tables = json.loads(json.dumps(tables))
    remove_review_fields(tables)
    remove_price_refs(tables.get("order_model", []))
    for row in tables.get("quote_item", []):
        del row["spec"]
    for row in tables.get("customer", []):
        del row["version"]
        row.pop("active", None)
    for row in [*tables.get("quote", []), *tables.get("sales_order", [])]:
        row.pop("contact_id", None)
        row.pop("party", None)
    for row in tables.get("product", []):
        row["silk_method"] = None
    for row in tables.get("order_model", []):
        row["spec"]["silk_method"] = None
    for row in tables.get("quote", []):
        del row["cancel_reason"]
    return tables


def without_0022(tables):
    """0021부터 0023까지 함께 내린 모양. 발주 모델의 분석과 사양서의 회수도 없어진다."""
    tables = without_0021(tables)
    for row in tables.get("order_model", []):
        del row["analysis"]
    for row in tables.get("spec_sheet", []):
        for column in ("recalled", "recall_reason", "recalled_from", "extensions", "publication", "requested_number", "source_id"):
            row.pop(column, None)
    return tables


def add_order(db):
    db.execute("INSERT INTO customer(name) VALUES ('가 전자')")
    db.execute("INSERT INTO sales_order(customer_id,number,memo) VALUES (1,'SO-1','메모')")
    db.execute("INSERT INTO order_model(order_id,type,spec,quantity) VALUES (1,'신규','{\"name\": \"가\"}',3)")


def add_sheet(db, scanned=True):
    db.execute("INSERT INTO spec_sheet(number,made,head,rows) VALUES ('W-1','2026-12-23','{\"cells\": {}}',%s)", (json.dumps([{"model": 1, "cells": {"quantity": "3"}}]),))
    db.execute("UPDATE order_model SET sheet_id=1,status='투입'")
    if scanned:
        # 이전 버전의 DB에도 넣으므로 지금의 찍기 함수를 쓰지 않는다.
        db.execute("INSERT INTO process_scan(sheet_id,process,scanned) VALUES (1,'P1',now())")
        db.execute("INSERT INTO process_place(sheet_id,process,entered,scan_id) VALUES (1,'P1',now(),1)")


def add_mail(db):
    db.execute("INSERT INTO mail(title,source,message_id) VALUES ('수집','external','[\"a\"]')")
    db.execute("INSERT INTO external_mail(source,account,folder,uid,mid,collected,sent) VALUES ('sample','sales','Sent','1',1,true,true)")
    db.execute("INSERT INTO mail_dispatch(request_id,source,account,payload) VALUES (gen_random_uuid(),'sample','sales','{}')")


def add_history(db):
    db.execute("""INSERT INTO business_history(area,target_kind,target_id,action,actor_kind,actor_id,display_name)
                  VALUES ('orders','sales_order','1','memo','user','A','작성자')""")


@pytest.mark.parametrize("start", ["0016", "0017_sent", "0018_history", "0018", "0019"])
def test_every_start_meets(empty_database, migrate, start):
    """어느 쪽까지 올린 DB든 기존 값을 그대로 두고 빈 DB에서 올린 것과 같은 구조가 된다."""
    with psycopg.connect(empty_database, autocommit=True) as db:
        migrate()
        new = shape(db)
        schema = db.execute("SELECT current_schema()").fetchone()[0]
        db.execute(f"DROP SCHEMA {schema} CASCADE")
        db.execute(f"CREATE SCHEMA {schema}")
        migrate(start)
        add_order(db)
        add_mail(db)
        tables = [*MAIL_TABLES, "order_model"]
        if start in ("0018", "0019"):
            add_sheet(db)
            tables = MAIL_TABLES + SPEC_TABLES
        if start == "0018_history":
            add_history(db)
            tables += HISTORY
        before = read(db, tables)
        with pytest.raises(SystemExit, match="alembic upgrade head"):
            app.check_database()
        migrate()
        app.check_database()
        assert version(db) == ["0043"] and shape(db) == new
        # 더해진 열 말고는 그대로다.
        for name, rows in read(db, tables).items():
            assert [{column: row[column] for column in old} for row, old in zip(rows, before[name], strict=True)] == before[name]


def test_one_side_back(db, migrate):
    """한쪽만 되돌리면 다른 쪽의 자료는 그대로고, 다시 올리면 같은 구조가 된다."""
    new = shape(db)
    add_order(db)
    add_sheet(db)
    kept = read(db, SPEC_TABLES)
    # 0020까지만 풀면 버전이 둘로 남아 웹을 열지 않고, 다시 올리면 이어진다.
    for only in ("0019", "0018_history"):
        command.downgrade(CONFIG, only)
        assert version(db) == ["0018_history", "0019"]
        with pytest.raises(SystemExit, match="alembic upgrade head"):
            app.check_database()
        migrate()
    for side, left in (("0018_history@0017_sent", "0019"), ("0017_sent@0016", "0018")):
        command.downgrade(CONFIG, side)
        assert version(db) == [left] and read(db, SPEC_TABLES) == without_0022(kept)
        migrate()
        assert version(db) == ["0043"] and shape(db) == new and read(db, SPEC_TABLES) == kept
    db.execute("DELETE FROM process_place; DELETE FROM process_scan; UPDATE order_model SET sheet_id=NULL,status='대기'; DELETE FROM spec_sheet")
    add_mail(db)
    add_history(db)
    kept = read(db, MAIL_TABLES + HISTORY)
    command.downgrade(CONFIG, "0018@0016")
    assert version(db) == ["0018_history"] and read(db, MAIL_TABLES + HISTORY) == {**kept, "mail": [
        {key: value for key, value in row.items() if key not in ("recipient_names", "cc_names")} for row in kept["mail"]]}
    migrate()
    assert version(db) == ["0043"] and shape(db) == new and read(db, MAIL_TABLES + HISTORY) == kept


def test_cancel_reason_and_silk_method(empty_database, migrate):
    """0021은 전에 취소한 요청의 사유를 비워 두고 SILK 방식만 지운다. 내리면 빈 칸이 다시 생기고 지운 값은 돌아오지 않는다."""
    migrate("0020")
    with psycopg.connect(empty_database, autocommit=True) as db:
        old = shape(db)
        db.execute("INSERT INTO customer(name) VALUES ('가 전자')")
        db.execute("INSERT INTO mail(title) VALUES ('접수'), ('취소')")
        db.execute("INSERT INTO quote(mid,customer_id,number,canceled,memo) VALUES (1,1,'Q1',false,''), (2,1,'Q2',true,'메모')")
        db.execute("""INSERT INTO product(customer_id,code,name,silk_method,silk_top,via) VALUES
                      (1,'P-1','가','잉크젯','흰색','오픈'), (1,'P-2','나',NULL,NULL,NULL)""")
        db.execute("INSERT INTO sales_order(customer_id,number,version) VALUES (1,'SO-1',3)")
        for product, spec in ((1, {"name": "가", "silk_method": "노광", "silk_top": "흰색"}), (2, {"name": "나", "silk_method": None})):
            db.execute("INSERT INTO order_model(order_id,product_id,type,spec,quantity) VALUES (1,%s,'신규',%s,3)", (product, json.dumps(spec)))
        tables = ["quote", "product", "order_model", "sales_order"]
        before = read(db, tables)
        migrate("0021")
        new, now = shape(db), read(db, tables)
        back = without_0021(now)
        assert [row.pop("cancel_reason") for row in now["quote"]] == ["", ""]
        assert [row["spec"] for row in now["order_model"]] == [{"name": "가", "silk_top": "흰색"}, {"name": "나"}]
        for row in before["product"]:
            del row["silk_method"]
        for row in before["order_model"]:
            del row["spec"]["silk_method"]
        assert now == before
        # 취소하지 않은 요청에는 사유가 남지 않는다. 사유를 모르는 옛 취소는 받는다.
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute("UPDATE quote SET cancel_reason='사유' WHERE id=1")
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute("UPDATE quote SET canceled=false,cancel_reason='사유' WHERE id=2")
        db.execute("UPDATE quote SET cancel_reason='사유' WHERE id=2")
        command.downgrade(CONFIG, "0020")
        assert version(db) == ["0020"] and shape(db) == old
        assert read(db, tables) == back
        migrate("0021")
        assert shape(db) == new and [row["cancel_reason"] for row in read(db, ["quote"])["quote"]] == ["", ""]


def test_order_analysis(empty_database, migrate):
    """0022는 이미 올라간 신규 모델을 분석으로 되돌리지 않는다. 내리면 분석 중인 모델이 대기가 되고 다른 값은 그대로다."""
    migrate("0021")
    with psycopg.connect(empty_database, autocommit=True) as db:
        old = shape(db)
        add_order(db)
        db.execute("""INSERT INTO order_model(order_id,type,spec,quantity,status,cancel_reason) VALUES
                      (1,'신규','{"name": "나"}',5,'투입',''), (1,'신규','{"name": "다"}',5,'취소','중복')""")
        tables = ["order_model", "sales_order"]
        before = read(db, tables)
        migrate()
        new, now = shape(db), read(db, tables)
        remove_price_refs(now["order_model"])
        assert [row.pop("analysis") for row in now["order_model"]] == ["", "", ""]
        assert now["sales_order"][0].pop("contact_id") is None and now["sales_order"][0].pop("party")["customer"] == "가 전자" and now == before
        # 분석 중인 모델은 취소할 수 있지만 투입할 수 없다.
        db.execute("UPDATE order_model SET analysis='분석' WHERE status<>'투입'")
        for wrong in ("status='투입',cancel_reason='' WHERE id=1", "analysis='분석' WHERE id=2", "analysis='대기' WHERE id=1"):
            with pytest.raises(psycopg.errors.CheckViolation):
                db.execute(f"UPDATE order_model SET {wrong}")
        db.execute("UPDATE order_model SET analysis='완료' WHERE id=2")
        command.downgrade(CONFIG, "0021")
        assert version(db) == ["0021"] and shape(db) == old and read(db, tables) == before
        migrate()
        assert shape(db) == new and {row["analysis"] for row in read(db, ["order_model"])["order_model"]} == {""}


def test_recall(db, migrate):
    """0023은 있던 사양서를 회수하지 않은 것으로 둔다. 회수한 사양서가 있으면 내리지 않고 멈춘다."""
    new = shape(db)
    add_order(db)
    add_sheet(db)
    kept = read(db, SPEC_TABLES)
    command.downgrade(CONFIG, "0022")
    migrate()
    assert shape(db) == new and read(db, SPEC_TABLES) == kept
    for wrong in ("recalled=now()", "recall_reason='중복'", "recalled_from='P1'"):
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute(f"UPDATE spec_sheet SET {wrong}")
    db.execute("UPDATE spec_sheet SET recalled=now(),recall_reason='중복',recalled_from='P1'")
    before = read(db, SPEC_TABLES)
    with pytest.raises(RuntimeError, match="회수한 사양서가 1장"):
        command.downgrade(CONFIG, "0022")
    assert version(db) == ["0043"] and shape(db) == new and read(db, SPEC_TABLES) == before


def test_quoted_specs(db, migrate):
    """0024는 이미 완료한 리비전의 사양을 비워 두고 내용은 그대로 둔다."""
    command.downgrade(CONFIG, "0035")
    new = shape(db)
    add_order(db)
    db.execute("INSERT INTO estimate(customer_id,number,sheet,drafting) VALUES (1,'E-1','{\"rows\": []}',false)")
    db.execute("INSERT INTO estimate_revision(estimate_id,revision,sheet,sent) VALUES (1,1,'{\"rows\": []}',now())")
    kept = read(db, ["estimate", "estimate_revision"])
    db.execute("UPDATE estimate_revision SET specs='{\"1\": {}}'")
    command.downgrade(CONFIG, "0023")
    migrate("0035")
    assert shape(db) == new and read(db, ["estimate", "estimate_revision"]) == kept


def test_undone_sends(db, migrate):
    """0033은 되돌린 기록이 없을 때만 되돌리고, 있으면 아무것도 바꾸지 않고 멈춘다. 견적서를 지우면 함께 지워진다."""
    command.downgrade(CONFIG, "0035")
    new = shape(db)
    db.execute("INSERT INTO customer(name) VALUES ('테스트')")
    db.execute("INSERT INTO estimate(customer_id,number,sheet,drafting) VALUES (1,'E-1','{\"rows\": []}',false)")
    db.execute("INSERT INTO estimate_revision(estimate_id,revision,sheet,sent) VALUES (1,1,'{\"rows\": []}',now())")
    kept = read(db, ["estimate", "estimate_revision"])
    command.downgrade(CONFIG, "0032")
    migrate("0035")
    assert shape(db) == new and read(db, ["estimate", "estimate_revision"]) == kept
    for reason, error in (("", psycopg.errors.CheckViolation), (None, psycopg.errors.NotNullViolation)):
        with pytest.raises(error):
            db.execute("INSERT INTO estimate_unsend(estimate_id,revision,sent,reason) VALUES (1,1,now(),%s)", (reason,))
    db.execute("INSERT INTO estimate_unsend(estimate_id,revision,sent,reason) VALUES (1,1,now(),'잘못 누름')")
    before = read(db, ["estimate_unsend"])
    with pytest.raises(RuntimeError, match="되돌린 발신 기록이 1건"):
        command.downgrade(CONFIG, "0031")
    assert version(db) == ["0035"] and shape(db) == new and read(db, ["estimate_unsend"]) == before
    db.execute("DELETE FROM estimate WHERE id=1")
    assert not read(db, ["estimate_unsend"])["estimate_unsend"]


def test_analyzed_products(db, quote, migrate):
    """0027은 전에 만든 견적서에 지금 표와 모든 리비전의 제품을 적는다. 견적요청의 지금 제품은 적지 않는다."""
    command.downgrade(CONFIG, "0035")
    new = shape(db)
    lines = ['{"rows": [{"product": 3}, {"product": 2}, {"cells": {}}]}', '{"rows": [{"product": 2}, {"fee": true}]}', '{"rows": [{"cells": {}}]}']
    for number, (source, sheet) in enumerate(((1, lines[0]), (1, lines[2]), (1, None), (None, lines[0]))):
        db.execute("INSERT INTO estimate(quote_id,customer_id,number,sheet) VALUES (%s,%s,%s,%s)", (source, None if source else 1, number, sheet))
    db.execute("INSERT INTO estimate_revision(estimate_id,revision,sheet) VALUES (1,1,%s), (1,2,'{\"rows\": [{\"product\": 1}]}')", (lines[1],))
    command.downgrade(CONFIG, "0026")
    migrate("0035")
    assert shape(db) == new
    assert db.execute("SELECT analyzed FROM estimate ORDER BY id").fetchall() == [([1, 2, 3],), ([],), ([],), ([],)]


def test_analyzed_products_of_a_kit_estimate(db, quote, migrate):
    """이전 키트의 구성 제품 번호는 보존하되 분석을 완료했다는 근거로 쓰지 않는다."""
    command.downgrade(CONFIG, "0035")
    kit, = db.execute("INSERT INTO kit(customer_id,name,cols,rows) VALUES (1,'제어 키트',1,1) RETURNING id").fetchone()
    db.execute("INSERT INTO kit_product(customer_id,kit_id,product_id,quantity) VALUES (1,%s,1,1)", (kit,))
    db.execute("""INSERT INTO estimate(quote_id,number,sheet)
                  VALUES (1,'E-1',NULL),(1,'E-2','{"head":{},"rows":[{"cells":{"model":"전원"}}]}')""")
    app.insert_line(db, 1, kit, 10)
    db.execute("DELETE FROM quote_item WHERE product_id=1")
    command.downgrade(CONFIG, "0026")
    migrate("0035")
    assert db.execute("SELECT analyzed FROM estimate ORDER BY id").fetchall() == [([1],), ([],)]
    migrate()
    app.create_order(db, new_order(model("제어", 1, type="신규"), model("전원", 3, type="신규")))
    assert db.execute("SELECT product_id,analysis FROM order_model ORDER BY id").fetchall() == [(1, "분석"), (3, "분석")]


def test_same_customer_names(db, migrate):
    """0029는 대소문자나 띄어쓰기만 다른 고객사가 이미 있으면 합치지 않고 몇 가지인지 알리고 멈춘다. 알림에 이름을 적지 않는다."""
    new = shape(db)
    command.downgrade(CONFIG, "0028")
    db.execute("INSERT INTO customer(name) VALUES ('Abc 전자'), (' ABC  전자'), ('Abc전자'), ('다른 곳')")
    with pytest.raises(RuntimeError, match="고객사 이름이 1가지") as stopped:
        migrate()
    assert "전자" not in str(stopped.value) and version(db) == ["0028"]
    db.execute("DELETE FROM customer WHERE id=2")
    migrate()
    assert shape(db) == new and db.execute("SELECT name,version FROM customer ORDER BY id").fetchall() == [("Abc 전자", 1), ("Abc전자", 1), ("다른 곳", 1)]


def test_contact_links(db, migrate):
    """0030은 전에 저장한 담당자를 그대로 두고 문서에는 잇지 않는다. 주소 없는 담당자가 있으면 내리지 않고 멈춘다."""
    new = shape(db)
    command.downgrade(CONFIG, "0029")
    old = shape(db)
    add_order(db)
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,'김담당','kim@example.test')")
    before = read(db, ["customer_contact", "sales_order"])
    migrate()
    now = read(db, ["customer_contact", "sales_order"])
    assert shape(db) == new and (now["customer_contact"][0].pop("phone"), now["sales_order"][0].pop("contact_id")) == ("", None)
    assert now["customer_contact"][0].pop("active") is True and now["sales_order"][0].pop("party") == {"customer": "가 전자", "person": "", "email": "", "phone": ""}
    assert now == before
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,'이담당',''), (1,'박담당','')")
    with pytest.raises(RuntimeError, match="담당자가 2명"):
        command.downgrade(CONFIG, "0029")
    assert version(db) == ["0043"] and shape(db) == new
    db.execute("DELETE FROM customer_contact WHERE address=''")
    command.downgrade(CONFIG, "0029")
    assert shape(db) == old and read(db, ["customer_contact", "sales_order"]) == before


def test_used_numbers(db, migrate):
    """0025는 있는 사양서의 번호와, 저절로 붙인 번호를 1번부터 마지막 순번까지 쓴 번호로 적는다. 전에 지운 번호도 다시 쓰지 않는다."""
    from test_permissions import client, new_sheet  # 그 파일이 부르는 파일이 이 파일을 부른다.

    new, used = shape(db), lambda: [number for number, in db.execute("SELECT number FROM spec_number ORDER BY 1")]
    add_order(db)
    command.downgrade(CONFIG, "0024")
    day, = db.execute("SELECT to_char(now() AT TIME ZONE 'Asia/Seoul','YYMMDD')").fetchone()
    # 오늘 셋을 붙이고 첫째를 지웠다. 직접 적은 번호가 하나 있고, 순번이 네 자리를 넘은 날도 있다.
    db.execute("INSERT INTO spec_counter VALUES ((now() AT TIME ZONE 'Asia/Seoul')::date,3), ('2026-01-02',10001)")
    for number in (f"W-{day}0002", f"W-{day}0003", "TEST-1"):
        db.execute("INSERT INTO spec_sheet(number,made,head,rows) VALUES (%s,'2026-01-02','{}','[]')", (number,))
    migrate()
    assert shape(db) == new
    assert used() == sorted(["TEST-1", *(f"W-{day}000{turn}" for turn in (1, 2, 3)), *(f"W-260102{turn:04}" for turn in range(1, 10002))])
    user, first = client("specifications", "processes"), f"W-{day}0001"
    assert user.post("/specs", json={**new_sheet(db, 1), "number": first}).status_code == 201
    sid, = db.execute("SELECT max(id) FROM spec_sheet").fetchone()
    assert user.post("/specs", json=dict(action="issue",sheet=sid,version=1)).status_code == 409
    assert app.delete_record(db,"specs",sid,0)[0] == 200
    assert user.post("/process-scan", json={"text": first, "process": "P1"}).status_code == 400
    assert user.post("/specs", json=new_sheet(db, 1)).status_code == 201
    sid, = db.execute("SELECT max(id) FROM spec_sheet").fetchone()
    assert user.post("/specs", json=dict(action="issue",sheet=sid,version=1)).status_code == 204
    assert db.execute("SELECT number FROM spec_sheet ORDER BY id DESC LIMIT 1").fetchone() == (f"W-{day}0004",)
    assert db.execute("SELECT count(*) FROM process_scan").fetchone() == (0,)
    before = used()
    db.execute("UPDATE spec_sheet SET publication=NULL WHERE id=%s", (sid,))
    command.downgrade(CONFIG, "0024")
    migrate()
    assert used() == before and f"W-{day}0004" in before


@pytest.mark.parametrize("target,scanned,error,reason", [
    ("0018@0016", True, RuntimeError, "공정 기록이 1건"),
    # 공정 표를 먼저 지운 뒤에 멈추지만 그것도 되돌아온다.
    ("0018@0016", False, RuntimeError, "사양서가 1장"),
    ("0018_history@0017_sent", True, DBAPIError, "업무 이력"),
    ("0017_sent@0016", True, DBAPIError, "업무 이력"),
    ("0016", True, (RuntimeError, DBAPIError), "공정 기록이 1건|업무 이력"),
    ("0013", False, (RuntimeError, DBAPIError), "사양서가 1장|업무 이력"),
])
def test_refused_back_changes_nothing(db, target, scanned, error, reason):
    """자료가 있으면 까닭을 알리고 멈추며, 중간까지만 되돌아간 상태로 남지 않는다."""
    add_order(db)
    add_sheet(db, scanned)
    add_mail(db)
    add_history(db)
    before = shape(db), read(db, SPEC_TABLES + MAIL_TABLES + HISTORY)
    with pytest.raises(error, match=reason):
        command.downgrade(CONFIG, target)
    assert version(db) == ["0043"] and (shape(db), read(db, SPEC_TABLES + MAIL_TABLES + HISTORY)) == before
    app.check_database()


@pytest.mark.parametrize("target,reason", [("0017", "공정 기록이 1건"), ("0016", "사양서가 1장")])
def test_back_waits_for_writers(db, target, reason):
    """되돌리기를 시작할 때 저장하던 것이 있으면 끝나기를 기다린 뒤 세어, 그 자료를 지우지 않는다."""
    add_order(db)
    if target == "0017":
        add_sheet(db, scanned=False)
    else:
        command.downgrade(CONFIG, "0017")
    with ThreadPoolExecutor(1) as pool:
        with connect() as writer:
            if target == "0017":
                process.scan(writer, {"text": "W-1", "process": "P1"}, record=lambda *_, **__: None)
            else:
                writer.execute("INSERT INTO spec_sheet(number,made,head,rows) VALUES ('W-1','2026-12-23','{}','[]')")
            back = pool.submit(command.downgrade, CONFIG, target)
            limit = time.monotonic() + 20
            while not db.execute("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid)))", (writer.info.backend_pid,)).fetchone()[0]:
                assert not back.done() and time.monotonic() < limit
                time.sleep(.01)
        with pytest.raises(RuntimeError, match=reason):
            back.result(20)
    assert db.execute(f"SELECT count(*) FROM {'process_place' if target == '0017' else 'spec_sheet'}").fetchone() == (1,)


def test_quote_item_specs(db, migrate):
    new = shape(db)
    command.downgrade(CONFIG, "0033")
    db.execute("INSERT INTO customer(name) VALUES ('가 전자')")
    db.execute("INSERT INTO mail(title) VALUES ('접수')")
    db.execute("INSERT INTO quote(mid,customer_id,number) VALUES (1,1,'Q1')")
    db.execute("""INSERT INTO product(customer_id,code,name,thickness)
                  SELECT 1,'P-'||n,'제품'||n,2 FROM generate_series(1,4) n""")
    db.execute("INSERT INTO quote_item(quote_id,product_id) SELECT 1,id FROM product ORDER BY id")
    db.execute("UPDATE quote_item SET array_none=true,array_cols=NULL,array_rows=NULL WHERE id=1")
    db.execute("""INSERT INTO estimate(quote_id,number,sheet,drafting)
                  VALUES (1,'E-1','{"rows":[]}',false)""")
    sheet = {"rows": [{"product": n} for n in (1, 2, 3)]}
    sheet["rows"][0]["cells"] = {"thickness": "2.0T", "kit_size": "50×60", "array": "무"}
    sheet["rows"].extend([{"product": 2, "cells": {"thickness": "3.0"}}, {"cells": {"model": "제품4"}}])
    for revision, thickness in enumerate((1.2, 1.6), 1):
        specs = {"1": {"name": "원본", "thickness": 1.6, "via": "오픈"},
                 "2": {"name": "제품2", "thickness": thickness}}
        db.execute("""INSERT INTO estimate_revision(estimate_id,revision,sheet,specs,sent)
                      VALUES (1,%s,%s,%s,now())""", (revision, json.dumps(sheet), json.dumps(specs)))
    kept = read(db, ["product", "estimate_revision", "quote_item"])
    migrate()
    assert shape(db) == new
    assert db.execute("""SELECT spec->>'name',spec->'thickness',spec->>'via'
                         FROM quote_item ORDER BY id""").fetchall() == [
        ("원본", 2, "오픈"), ("제품2", None, None), ("제품3", None, None), ("제품4", None, None)]
    assert db.execute("SELECT item_id FROM quote_item_spec_review ORDER BY 1").fetchall() == [(2,), (3,), (4,)]
    assert db.execute("SELECT spec->'width',spec->'height' FROM quote_item WHERE id=1").fetchone() == (50, 60)
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("INSERT INTO quote_item(quote_id,product_id,spec,array_none) SELECT 1,1,spec,true FROM quote_item WHERE id=1")
    command.downgrade(CONFIG, "0033")
    assert read(db, kept) == kept


def test_quote_item_defaults_and_unsafe_downgrade(db, quote, migrate):
    command.downgrade(CONFIG, "0033")
    db.execute("UPDATE product SET thickness=1.6,via='IVH' WHERE id=1")
    migrate()
    assert db.execute("SELECT spec->'thickness',spec->>'via' FROM quote_item WHERE id=1").fetchone() == (1.6, "IVH")
    assert not db.execute("SELECT * FROM quote_item_spec_review").fetchall()
    db.execute("UPDATE product SET thickness=2 WHERE id=1")
    db.execute("INSERT INTO quote_item(quote_id,product_id) VALUES (1,1)")
    kept = read(db, ["quote_item", "product"])
    with pytest.raises(DBAPIError) as error:
        command.downgrade(CONFIG, "0033")
    assert isinstance(error.value.orig, psycopg.errors.UniqueViolation)
    assert version(db) == ["0043"] and read(db, kept) == kept


def issued_items(db, *revisions):
    """0033의 요청에 제품별 발행본을 넣는다. 요청의 기존 배열과 개별 KIT는 1×1, 10×10이다."""
    from backend.estimates.service import check_complete

    command.downgrade(CONFIG, "0033")
    db.execute("UPDATE quote_item SET array_cols=1,array_rows=1,kit_width=10,kit_height=10")
    db.execute("""INSERT INTO estimate(quote_id,number,sheet,drafting)
                  VALUES (1,'E-1','{"rows":[]}',false)""")
    specs = {"1": {"name": "제어"}, "3": {"name": "전원"}}
    for revision, rows in enumerate(revisions, 1):
        check_complete(rows)
        db.execute("""INSERT INTO estimate_revision(estimate_id,revision,sheet,specs,sent)
                      VALUES (1,%s,%s,%s,now())""", (revision, json.dumps({"rows": rows}), json.dumps(specs)))


@pytest.mark.parametrize("other", [None, (3, 30), (2, 30), (3, 20)])
def test_issued_item_array_and_kit(db, quote, migrate, other):
    from test_estimate import row

    def revision(cols, width):
        return [row(product=1, model="제어", array=f"{cols}*1", kit_size=f"{width}*10", pcs=6, price=100, amount=600)]

    issued_items(db, revision(2, 20), revision(*(other or (2, 20))))
    migrate()
    review = db.execute("SELECT item_id FROM quote_item_spec_review WHERE item_id=1").fetchall()
    if other is None:
        assert not review
        db.execute("UPDATE quote SET stage='분석 중' WHERE id=1")
        eid = app.estimates.draft_from_items(db, quote)
        sheet, = db.execute("SELECT sheet FROM estimate WHERE id=%s", (eid,)).fetchone()
        cells = next(line["cells"] for line in sheet["rows"] if line["product"] == 1)
        assert (cells["array"], cells["kit_size"]) == ("2*1", "20*10")
        assert db.execute("SELECT array_cols,array_rows,kit_width,kit_height FROM quote_item WHERE id=1").fetchone() == (2, 1, 20, 10)
    else:
        assert review == [(1,)]


def test_issued_combo_own_array(db, quote, migrate):
    from test_estimate import combo_rows

    rows = combo_rows(kit=100, kit_size="180*40", manual=["kit"])
    for line, pid in zip(rows, (1, 3)):
        line["product"] = pid
        line["cells"].update(price="100", amount=str(int(line["cells"]["pcs"]) * 100))
    issued_items(db, rows)
    db.execute("INSERT INTO quote_combo(quote_id,kit_width,kit_height) VALUES (1,180,40)")
    db.execute("UPDATE quote_item SET combo_id=1")
    migrate()
    assert not db.execute("SELECT * FROM quote_item_spec_review").fetchall()
    assert db.execute("SELECT array_cols,array_rows,kit_width,kit_height FROM quote_item ORDER BY id").fetchall() == [
        (2, 1, 10, 10), (1, 1, 10, 10)]


@pytest.mark.parametrize("length", [100, 101])
def test_issued_material_limit(db, quote, migrate, length):
    from conftest import seen
    from test_estimate import row

    material = "가" * length
    issued_items(db, [row(product=1, model="제어", material=material, array="1*1", kit_size="10*10",
                          pcs=1, price=100, amount=100)])
    original = read(db, ["estimate_revision"])
    migrate()
    # 의뢰한 요청은 잠기므로 원본을 남기고 같은 사양의 새 요청에서 편집한다.
    db.execute("INSERT INTO mail(title) VALUES ('추가 접수')")
    db.execute("INSERT INTO quote(mid,customer_id,number) SELECT max(id),1,'Q2' FROM mail")
    item, = db.execute("""INSERT INTO quote_item(quote_id,product_id,spec,array_cols,array_rows)
                  SELECT 2,product_id,spec,1,1 FROM quote_item WHERE id=1 RETURNING id""").fetchone()
    app.update_item(db, dict(action="update", quote=2, item=item, array_cols=1, array_rows=1,
                             thickness=2, seen=seen(db, item=item)))
    assert seen(db, item=item)["thickness"] == 2
    assert seen(db, item=item)["material"] == (material if length == 100 else None)
    assert db.execute("SELECT item_id FROM quote_item_spec_review WHERE item_id=1").fetchall() == (
        [] if length == 100 else [(1,)])
    assert read(db, original) == original


def test_uneditable_product_without_revision(db, quote, migrate):
    command.downgrade(CONFIG, "0033")
    db.execute("UPDATE product SET material=repeat('가',101),width=50,height=40 WHERE id=1")
    db.execute("UPDATE quote_item SET array_none=true,kit_width=80,kit_height=60 WHERE id=1")
    migrate()
    assert "PCS" in db.execute("SELECT reason FROM quote_item_spec_review WHERE item_id=1").fetchone()[0]
    assert db.execute("SELECT length(material) FROM product WHERE id=1").fetchone() == (101,)


def test_quote_item_analysis(db, quote, migrate):
    new = shape(db)
    command.downgrade(CONFIG, "0034")
    db.execute("""INSERT INTO estimate(quote_id,number,sheet,drafting)
                  VALUES (1,'E-1','{"rows":[]}',true)""")
    kept = read(db, ["quote", "quote_item", "estimate"])
    migrate()
    assert shape(db) == new
    assert db.execute("""SELECT analysis_result,analysis_source,confirmed_at=e.created
                         FROM quote_item i JOIN estimate e ON e.quote_id=i.quote_id""").fetchall() == [
        ("기존", {"kind": "quote", "id": 1}, True)] * 2
    command.downgrade(CONFIG, "0034")
    assert read(db, kept) == kept


def test_review_version(db, quote):
    def version():
        return db.execute("SELECT review_version FROM quote WHERE id=1").fetchone()[0]

    before = version()
    assert db.execute("SELECT analysis_required,analysis_result FROM quote_item WHERE id=1").fetchone() == (True, "미검토")
    db.execute("INSERT INTO quote_combo(quote_id) VALUES (1)")
    db.execute("UPDATE quote_item SET combo_id=1")
    assert version() > before
    db.execute("""UPDATE quote_item SET analysis_result='완료',confirmed_at=now(),
                  analysis_source='{}',update_product=true""")
    before = version()
    db.execute("UPDATE quote_combo SET kit_width=10,kit_height=20")
    assert version() > before
    assert db.execute("""SELECT analysis_result,analysis_source,confirmed_at,update_product
                         FROM quote_item""").fetchall() == [("미검토", None, None, False)] * 2
    before = version()
    db.execute("UPDATE quote SET canceled=true")
    assert version() > before
    db.execute("UPDATE quote_item SET type='반복',combo_id=NULL")
    assert db.execute("SELECT analysis_required FROM quote_item").fetchall() == [(None,), (None,)]


def test_combo_membership_invalidates_other_members(db, quote):
    db.execute("INSERT INTO quote_combo(quote_id) VALUES (1)")
    db.execute("UPDATE quote_item SET combo_id=1")
    db.execute("UPDATE quote_item SET analysis_result='완료',confirmed_at=now()")
    db.execute("UPDATE quote_item SET combo_id=NULL WHERE id=1")
    assert db.execute("SELECT analysis_result FROM quote_item ORDER BY id").fetchall() == [("미검토",)] * 2


@pytest.mark.parametrize("thickness", [1.6, 2.0])
def test_legacy_draft_cannot_confirm_new_analysis(db, quote, migrate, thickness):
    """0034 초안의 제품 번호는 기존 의뢰만 보존하고 새 견적·발주의 완료 근거가 되지 않는다."""
    from backend.quote_requests.service import list_items
    from test_order import model, new_order
    from test_quote_requests import client

    command.downgrade(CONFIG, "0034")
    db.execute("UPDATE quote_item SET spec=spec || '{\"thickness\":1.6}',array_cols=1,array_rows=1 WHERE id=1")
    db.execute("""INSERT INTO estimate(quote_id,number,sheet,drafting,analyzed)
                  SELECT 1,'E-1',jsonb_build_object('rows',jsonb_build_array(
                      jsonb_build_object('product',product_id,'spec',spec,'cells','{}'::jsonb))),true,ARRAY[product_id]
                  FROM quote_item WHERE id=1""")
    kept = read(db, ["estimate"])
    migrate("0037")
    assert read(db, kept)["estimate"] == [{**row, "stage": "견적 대기"} for row in kept["estimate"]]
    assert db.execute("""SELECT analysis_result,analysis_source,confirmed_at=e.created
                         FROM quote_item i JOIN estimate e ON e.quote_id=i.quote_id WHERE i.id=1""").fetchone() == (
        "기존", {"kind": "quote", "id": 1}, True)

    migrate()
    converted = read(db, ["estimate"])
    assert converted["estimate"][0]["sheet"]["rows"][0]["spec"]["thickness"] == 1.6
    db.execute("INSERT INTO mail(title) VALUES ('신규 접수')")
    app.create_quote(db, 2, 1)
    app.update_item(db, dict(action="add", quote=2, product=1, type="신규", thickness=thickness,
                             array_cols=1, array_rows=1))
    item = next(line for line in list_items(db) if line["quote_id"] == 2)
    assert item["thickness"] == thickness
    payload = dict(quote=2, version=item["review_version"], item=item["id"], decision="승계", update_product=False)
    response = client("quotes").post("/quote-review", json=payload)
    app.create_order(db, new_order(model("제어", product=1, type="신규", thickness=thickness, array_cols=1, array_rows=1)))
    assert (item["available_source"], response.status_code, db.execute("SELECT analysis FROM order_model").fetchone()) == (
        None, 409, ("분석",))
    assert read(db, converted) == converted


def test_mail_names(db, migrate):
    """0041은 이미 있는 메일의 내용을 바꾸지 않고 이름을 비워 둔다. 되돌리면 이름만 사라진다."""
    from test_mail_sync import LETTER
    from mail_sync import register

    db.execute("INSERT INTO mail(sender,title,time) VALUES ('옛 메일','참조 칸이 없음','어제')")
    for uid in "12":
        register(db, **{**LETTER, "uid": uid})
    before = read(db, MAIL_TABLES + ["mailbox_entry", "mail_file"])
    assert all(row["recipient_names"] is row["cc_names"] is None for row in before["mail"])
    db.execute("UPDATE mail SET recipient_names='{영업}' WHERE title='등록'")
    for wrong in ("recipient_names='{가,나}'", "cc_names='{}'", "recipients='{}'"):
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute(f"UPDATE mail SET {wrong} WHERE title='등록'")
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE mail SET cc_names='{}' WHERE title='참조 칸이 없음'")
    command.downgrade(CONFIG, "0040")
    assert version(db) == ["0040"] and not {"recipient_names", "cc_names"} & read(db, ["mail"])["mail"][0].keys()
    migrate()
    assert version(db) == ["0043"] and read(db, [*before]) == before


def test_0042_keeps_numbered_draft_and_shop_history(db, migrate):
    command.downgrade(CONFIG, "0041")
    add_order(db)
    add_sheet(db)
    db.execute("INSERT INTO quote(customer_id,number) VALUES (1,'E-LEGACY')")
    tables = [*SPEC_TABLES, "spec_number", "quote", "quote_revision", "quote_revision_price"]
    before = read(db, tables)
    migrate()
    after = read(db, tables)
    for name, columns in (("quote", ("extensions",)), ("spec_sheet", ("extensions", "publication", "requested_number", "source_id"))):
        for row in after[name]:
            for column in columns:
                assert row.pop(column) == ({} if column == "extensions" else None)
    assert after["quote"][0].pop("party")["customer"] == "가 전자"
    assert after == before
    assert version(db) == ["0043"]


PARTY_TABLES = ["customer", "customer_contact", "quote", "quote_revision", "sales_order", "order_model", "business_history"]


def test_party_and_active(db, migrate):
    """0043은 있던 업무에 전환할 때의 고객사와 이은 담당자를 남기고 번호와 연결은 그대로 둔다. 되돌리면 더한 칸만 사라진다."""
    new = shape(db)
    command.downgrade(CONFIG, "0042")
    old = shape(db)
    db.execute("INSERT INTO customer(name) VALUES ('가 전자'),('나 전자')")
    db.execute("""INSERT INTO customer_contact(customer_id,name,address,phone) VALUES
                  (1,'김담당','kim@example.test','010-1'),(1,'','lee@example.test',''),(2,'박담당','','')""")
    db.execute("INSERT INTO quote(customer_id,number,contact_id,version) VALUES (1,'E-1',1,3),(1,NULL,2,1),(2,'E-3',NULL,1)")
    db.execute("INSERT INTO sales_order(customer_id,number,contact_id) VALUES (2,'SO-1',3),(1,'SO-2',NULL)")
    add_history(db)
    before = read(db, PARTY_TABLES)
    migrate()
    assert shape(db) == new
    assert [tuple(party.values()) for party, in db.execute("""
        SELECT jsonb_build_object('1',party->'customer','2',party->'person','3',party->'email','4',party->'phone')
        FROM (SELECT 1 AS k,id,party FROM quote UNION ALL SELECT 2,id,party FROM sales_order) d ORDER BY k,id""")] == [
        ("가 전자", "김담당", "kim@example.test", "010-1"), ("가 전자", "", "lee@example.test", ""), ("나 전자", "", "", ""),
        ("나 전자", "박담당", "", ""), ("가 전자", "", "", "")]
    after = read(db, PARTY_TABLES)
    assert all(row.pop("active") is True for name in ("customer", "customer_contact") for row in after[name])
    for row in after["quote"] + after["sales_order"]:
        del row["party"]
    assert after == before
    command.downgrade(CONFIG, "0042")
    assert shape(db) == old and read(db, PARTY_TABLES) == before


def test_party_filled_when_missing(db):
    """거래처를 적지 않고 넣은 업무에는 customers.party와 같은 값이 남는다. 적은 값과 나중에 바꾼 담당자는 건드리지 않는다."""
    from backend.customers.service import party

    db.execute("INSERT INTO customer(name) VALUES ('가 전자')")
    db.execute("""INSERT INTO customer_contact(customer_id,name,address,phone) VALUES
                  (1,'김담당','kim@example.test','010-1'),(1,'이담당','','010-2'),(1,'박담당','park@example.test',''),(1,'','no@example.test','')""")
    given = {"customer": "적은 이름", "person": "", "email": "", "phone": ""}
    for table in ("quote", "sales_order"):
        for contact in (None, 1, 2, 3, 4):
            saved, = db.execute(f"INSERT INTO {table}(customer_id,contact_id) VALUES (1,%s) RETURNING party", (contact,)).fetchone()
            assert saved == party(db, 1, contact)
        kept, = db.execute(f"INSERT INTO {table}(customer_id,contact_id,party) VALUES (1,1,%s) RETURNING id", (json.dumps(given),)).fetchone()
        db.execute(f"UPDATE {table} SET contact_id=2 WHERE id=%s", (kept,))
        assert db.execute(f"SELECT party FROM {table} WHERE id=%s", (kept,)).fetchone() == (given,)
        for wrong in ("NULL", "'{}'", "'[\"customer\",\"person\",\"email\",\"phone\"]'"):
            with pytest.raises((psycopg.errors.NotNullViolation, psycopg.errors.CheckViolation)):
                db.execute(f"UPDATE {table} SET party={wrong}")


def test_inactive_contacts(db):
    """사용 중지한 담당자의 주소는 이어받을 수 있고, 사용 중인 것끼리는 겹치지 않는다. 이은 담당자는 지울 수 없고, 중지한 것이 있으면 되돌리지 않는다."""
    db.execute("INSERT INTO customer(name) VALUES ('가 전자')")
    add = "INSERT INTO customer_contact(customer_id,name,address) VALUES (1,%s,'sales@example.test')"
    db.execute(add, ("김담당",))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute(add, ("이담당",))
    db.execute("UPDATE customer_contact SET active=false")
    db.execute(add, ("이담당",))
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("UPDATE customer_contact SET active=true")
    db.execute("INSERT INTO sales_order(customer_id,contact_id) VALUES (1,1)")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute("DELETE FROM customer_contact WHERE id=1")
    before = shape(db), read(db, PARTY_TABLES)
    with pytest.raises(RuntimeError, match="고객사 0곳과 담당자 1명"):
        command.downgrade(CONFIG, "0042")
    assert version(db) == ["0043"] and (shape(db), read(db, PARTY_TABLES)) == before
