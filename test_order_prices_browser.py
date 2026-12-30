"""수주 품목의 견적 근거와 가격별 출처를 직접 화면에서 연다."""
import pytest

import app
from test_estimate import change, finish_reanalysis, row, save, sheet_of
from test_order import model, new_order
from test_orders_browser import both, desk, expect, line, page, submit  # noqa: F401

pytestmark = pytest.mark.browser


def publish(db, lines):
    eid = app.create_estimate(db, {"customer": 1})
    save(db, lines, eid=eid)
    finish_reanalysis(db, eid)
    change(db, "complete", eid=eid)
    return eid


@both
def test_choose_published_price_and_keep_original_revision(desk, db):
    eid = publish(db, [row(model="제어", product=1, type="반복", pcs=n, price=unit)
                       for n, unit in ((100, 1500), (500, 1200), (1000, 990))])
    desk.visit(f"orders/new?quote={eid}")
    select = desk.locator("#orderForm [data-price-choice]")
    expect(select).to_have_count(1)
    expect(select).to_have_value("")
    expect(submit(desk)).to_be_disabled()
    expect(select.locator("option").nth(2)).to_contain_text("500 PCS")
    select.select_option(index=2)
    expect(line(desk, 0).locator("[name=quantity]")).to_have_value("500")
    line(desk, 0).locator("[name=quantity]").fill("480")
    line(desk, 0).locator("[name=analysis_required]").select_option("yes")
    submit(desk).click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    expect(line(desk, 0).locator(".state em")).to_have_text("분석")
    expect(line(desk, 0).locator("[name=analysis_required]")).to_have_count(0)
    expect(desk.locator("#quoteOrder")).to_be_disabled()
    change(db, "revise", eid=eid)
    save(db, [row(model="제어", product=1, pcs=500, price=800)], eid=eid)
    finish_reanalysis(db, eid)
    change(db, "complete", eid=eid)
    desk.reload()
    expect(line(desk, 0).locator("[name=quantity]")).to_have_value("480")
    link = line(desk, 0).locator("[data-price-link]")
    expect(link).to_contain_text("1,200원")
    link.click()
    expect(desk.locator("h1")).to_contain_text("R1")
    expect(desk.locator('.sheetItems [data-line="1"]')).to_have_class("spotted")
    desk.locator(".linkedOrders [data-order-line]").click()
    expect(line(desk, 0)).to_have_class("spotted")


@both
def test_quote_from_two_order_lines_retains_both_origins(desk, db):
    with db.transaction():
        oid = app.create_order(db, new_order(model("제어", 1, 1000), model("제어", 1, 3000)))
    desk.visit(f"orders/{oid}")
    desk.locator("#quoteOrder").click()
    expect(desk.locator("#sheetForm")).to_be_visible()
    rows = sheet_of(db, int(desk.url.split("#quote/")[1]))["rows"]
    assert rows[0]["quote_item"] == rows[1]["quote_item"]
    assert rows[0]["price_id"] != rows[1]["price_id"]
    links = desk.locator(".linkedOrders [data-order-line]")
    expect(links).to_have_count(2)
    links.last.click()
    expect(line(desk, 1)).to_have_class("spotted")
    line(desk, 1).locator("[data-price-link]").click()
    expect(desk.locator('.grid [data-r="1"][data-key=price]')).to_have_count(1)


@both
def test_combined_price_keeps_components_and_common_sources(desk, db):
    merged = ["array", "kit_size", "kit", "price", "amount"]
    eid = publish(db, [
        row(model="제어", product=1, pcs=100, price=5000, combo=1, own="1*1", kit_size="200*90"),
        row(merged, model="전원", product=3, pcs=200, combo=1, own="2*1"),
    ])
    desk.visit(f"orders/new?quote={eid}")
    expect(desk.locator("#orderForm [data-price-choice]")).to_have_count(0)
    expect(desk.locator("#orderForm [data-price-link]")).to_have_count(2)
    for link in desk.locator("#orderForm [data-price-link]").all():
        expect(link).to_contain_text("조합 공통가")
        expect(link).to_contain_text("100 KIT")
    line(desk, 0).locator("[name=quantity]").fill("80")
    line(desk, 1).locator("[name=quantity]").fill("160")
    submit(desk).click()
    expect(desk.locator("h1")).to_have_text("발주 상세")
    oid = int(desk.url.split("#orders/")[1])
    data = db.execute("""SELECT id,quote_item_id,price_id FROM order_model WHERE order_id=%s ORDER BY id""", (oid,)).fetchall()
    assert data[0][1] != data[1][1] and data[0][2] == data[1][2]
    assert data[0][2] is not None and all(r[1] is not None for r in data)
    desk.locator("#quoteOrder").click()
    expect(desk.locator("#sheetForm")).to_be_visible()
    sheet = sheet_of(db, int(desk.url.split("#quote/")[1]))
    assert sheet["prices"][0]["sources"] == [m[0] for m in data]
    assert len(sheet["prices"]) == 1
    expect(desk.locator(".linkedOrders [data-order-line]")).to_have_count(2)


@both
def test_direct_repeat_and_updated_can_choose_reanalysis(desk, db):
    desk.visit("orders/1")
    for index in (0, 1):
        line(desk, index).locator("[name=analysis_required]").select_option("yes")
    line(desk, 0).locator("[data-act=open]").click()
    dialog = desk.locator("#productDialog")
    dialog.locator("[name=thickness]").fill("2.4")
    dialog.locator("[type=submit]").click()
    expect(line(desk, 0).locator("[name=analysis_required]")).to_have_value("yes")
    submit(desk).click()
    expect(desk.locator("#orderForm .state em")).to_have_text(["분석", "분석", "취소"])
    assert db.execute("SELECT type FROM order_model WHERE id IN (1,2) ORDER BY id").fetchall() == [("수정",), ("반복",)]
    old = db.execute("SELECT thickness FROM product WHERE id=1").fetchone()
    desk.visit("quotes/o1")
    expect(desk.locator("[data-finish]")).to_have_count(2)
    update = desk.locator("[data-update-product='1']")
    expect(update).not_to_be_checked()
    update.check()
    desk.locator("[data-finish='1']").click()
    expect(desk.locator("[data-finish='1']")).to_have_count(0)
    assert old != db.execute("SELECT thickness FROM product WHERE id=1").fetchone()


@both
def test_removed_draft_order_link_still_points_to_issued_price(desk, db):
    with db.transaction():
        oid = app.create_order(db, new_order(model("제어", 1, 500)))
    desk.visit(f"orders/{oid}")
    desk.locator("#quoteOrder").click()
    expect(desk.locator("#sheetForm")).to_be_visible()
    eid = int(desk.url.split("#quote/")[1])
    line1 = sheet_of(db, eid)["rows"][0]
    save(db, [{**line1, "cells": {**line1["cells"], "price": "320"}}], eid=eid)
    finish_reanalysis(db, eid)
    change(db, "complete", eid=eid)
    change(db, "revise", eid=eid)
    save(db, [row(model="다른 보드", pcs=300, price=1200)], eid=eid)
    desk.visit(f"orders/{oid}")
    old = line(desk, 0).locator("[data-price-link]")
    expect(old).to_have_count(1)
    expect(old).to_contain_text("R1")
    expect(old).to_contain_text("320원")
    old.click()
    expect(desk.locator("h1")).to_contain_text("R1")
    expect(desk.locator(".linkedOrders [data-order-line]")).to_have_count(1)
    desk.locator(".linkedOrders [data-order-line]").click()
    expect(line(desk, 0)).to_have_class("spotted")


@both
def test_skip_repeat_and_updated_keeps_product_unchanged(desk, db):
    before = db.execute("SELECT thickness FROM product WHERE id=1").fetchone()
    desk.visit("orders/1")
    line(desk, 0).locator("[data-act=open]").click()
    dialog = desk.locator("#productDialog")
    dialog.locator("[name=thickness]").fill("3.2")
    dialog.locator("[type=submit]").click()
    expect(line(desk, 0).locator("td").nth(1)).to_have_text("수정")
    for i in (0, 1):
        choice = line(desk, i).locator("[name=analysis_required]")
        expect(choice).to_have_value("no")
        choice.select_option("yes")
        choice.select_option("no")
    submit(desk).click()
    expect(desk.locator("#orderForm .state em")).to_have_text(["대기", "대기", "취소"])
    expect(desk.locator("#orderForm footer [role=status]")).to_have_text("저장했습니다.")
    assert db.execute("SELECT thickness FROM product WHERE id=1").fetchone() == before
    assert db.execute("SELECT spec->>'thickness' FROM order_model WHERE id=1").fetchone() == ("3.2",)


@both
def test_new_model_cannot_skip_by_changing_type(desk):
    desk.visit("orders/new?customer=1")
    desk.locator("#orderForm .newProduct").click()
    dialog = desk.locator("#productDialog")
    dialog.locator("[name=name]").fill("맨 처음")
    dialog.locator("[name=type]").select_option("반복")
    dialog.locator("[type=submit]").click()
    expect(line(desk, 0)).to_contain_text("최초 분석 필수")
    expect(line(desk, 0).locator("[name=analysis_required]")).to_have_count(0)
    line(desk, 0).locator("[name=quantity]").fill("12")
    submit(desk).click()
    expect(desk.locator("#orderForm .state em")).to_have_text("분석")
