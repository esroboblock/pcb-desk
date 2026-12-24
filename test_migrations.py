"""사양서·공정(0017, 0018)이 발신 원본 연결(0017_sent)과 0019에서, 업무 이력(0018_history)과 0020에서 만난다."""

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


def add_order(db):
    db.execute("INSERT INTO customer(name) VALUES ('가 전자')")
    db.execute("INSERT INTO sales_order(customer_id,number,memo) VALUES (1,'SO-1','메모')")
    db.execute("INSERT INTO order_model(order_id,type,spec,quantity) VALUES (1,'신규','{\"name\": \"가\"}',3)")


def add_sheet(db, scanned=True):
    db.execute("INSERT INTO spec_sheet(number,made,head,rows) VALUES ('W-1','2026-12-23','{\"cells\": {}}',%s)", (json.dumps([{"model": 1, "cells": {"quantity": "3"}}]),))
    db.execute("UPDATE order_model SET sheet_id=1,status='투입'")
    if scanned:
        with db.transaction():
            process.scan(db, {"text": "W-1", "process": "P1"}, record=app.record)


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
        assert version(db) == ["0020"] and shape(db) == new
        # 더해진 열 말고는 그대로다.
        for name, rows in read(db, tables).items():
            assert [{column: row[column] for column in old} for row, old in zip(rows, before[name], strict=True)] == before[name]


def test_one_side_back(db, migrate):
    """한쪽만 되돌리면 다른 쪽의 자료는 그대로고, 다시 올리면 같은 구조가 된다."""
    new = shape(db)
    add_order(db)
    add_sheet(db)
    kept = read(db, SPEC_TABLES)
    # 0020만 풀면 버전이 둘로 남아 웹을 열지 않고, 다시 올리면 이어진다.
    for only in ("0019", "0018_history"):
        command.downgrade(CONFIG, only)
        assert version(db) == ["0018_history", "0019"]
        with pytest.raises(SystemExit, match="alembic upgrade head"):
            app.check_database()
        migrate()
    for side, left in (("0018_history@0017_sent", "0019"), ("0017_sent@0016", "0018")):
        command.downgrade(CONFIG, side)
        assert version(db) == [left] and read(db, SPEC_TABLES) == kept
        migrate()
        assert version(db) == ["0020"] and shape(db) == new and read(db, SPEC_TABLES) == kept
    db.execute("DELETE FROM process_place; DELETE FROM process_scan; UPDATE order_model SET sheet_id=NULL,status='대기'; DELETE FROM spec_sheet")
    add_mail(db)
    add_history(db)
    kept = read(db, MAIL_TABLES + HISTORY)
    command.downgrade(CONFIG, "0018@0016")
    assert version(db) == ["0018_history"] and read(db, MAIL_TABLES + HISTORY) == kept
    migrate()
    assert version(db) == ["0020"] and shape(db) == new and read(db, MAIL_TABLES + HISTORY) == kept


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
    assert version(db) == ["0020"] and (shape(db), read(db, SPEC_TABLES + MAIL_TABLES + HISTORY)) == before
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
