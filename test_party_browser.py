"""견적과 수주에 적힌 담당자를 보고 그 업무에서만 바로잡는 화면. 고객사명은 접수할 때의 이름이고 두 이름 모두로 찾는다."""
import pytest

expect = pytest.importorskip("playwright.sync_api").expect

from test_orders_browser import desk, line, page, permit  # noqa: E402,F401
from test_party import complete  # noqa: E402
from test_spec_page import wait_for  # noqa: E402

pytestmark = pytest.mark.browser


def correct(page, **values):  # noqa: F811
    """[고치기]로 연 창에 적어 저장한다."""
    page.locator(".workParty button").click()
    box = page.locator("#customerDialog")
    for name, value in values.items():
        box.locator(f"[name={name}]").fill(value)
    box.get_by_role("button", name="저장", exact=True).click()
    return box


def written(db, kind, key):
    found, = db.execute(f"SELECT party FROM {kind} WHERE id=%s", (key,)).fetchone()
    return found["person"], found["email"], found["phone"]


def test_order(desk, db):  # noqa: F811
    db.execute("INSERT INTO customer_contact(customer_id,name,address,phone) VALUES (1,'김담당','kim@example.test','02-1')")
    desk.visit("orders/1")
    shown = desk.locator(".workParty div")
    expect(shown).to_have_text("담당자　없음")
    with desk.expect_response("**/order-contacts"):
        desk.locator(".contactPick select").select_option("1")
    expect(shown).to_have_text("담당자　김담당 · kim@example.test · 02-1")
    # 적던 모델이 있으면 먼저 저장하게 한다.
    line(desk, 0).locator("[name=quantity]").fill("7")
    desk.locator(".workParty button").click()
    assert desk.asked == ["저장하지 않은 내용이 있습니다. 먼저 저장해 주세요."]
    line(desk, 0).locator("[name=quantity]").fill("10")
    box = correct(desk, person="<b>박</b> 과장", phone="")
    expect(shown).to_have_text("담당자　<b>박</b> 과장 · kim@example.test")
    expect(box).to_be_hidden()
    expect(desk.locator(".workParty button")).to_be_focused()
    assert db.execute("SELECT name,phone FROM customer_contact").fetchall() == [("김담당", "02-1")]
    # 그사이 다른 화면에서 바꿨으면 알리고 적은 값은 창에 남긴다.
    db.execute("UPDATE sales_order SET version=version+1 WHERE id=1")
    correct(desk, person="최 부장")
    expect(box.locator("[role=status]")).to_contain_text("다른 화면에서 이 수주를 먼저 바꿨습니다.")
    expect(box.locator("[name=person]")).to_have_value("최 부장")
    assert written(db, "sales_order", 1) == ("<b>박</b> 과장", "kim@example.test", "")


def test_quote(desk, db, monkeypatch):  # noqa: F811
    """분석 화면과 견적서 화면에서 고치고, 견적서에 적어 둔 글자와 발행본은 그대로다. 취소했거나 권한이 없으면 보기만 한다."""
    before = db.execute("SELECT sheet->'head' FROM quote WHERE id=1").fetchone()
    for n, address in enumerate(("quote/1/analysis", "quote/1")):
        desk.visit(address)
        correct(desk, person=f"담당 {n}", email="a@example.test")
        expect(desk.locator(".workParty div")).to_have_text(f"담당자　담당 {n} · a@example.test")
        assert written(db, "quote", 1) == (f"담당 {n}", "a@example.test", "")
    assert db.execute("SELECT sheet->'head' FROM quote WHERE id=1").fetchone() == before
    permit(monkeypatch, "orders")
    desk.visit("quote/1")
    desk.reload()
    expect(desk.locator(".workParty div")).to_have_text("담당자　담당 1 · a@example.test")
    expect(desk.locator(".workParty button")).to_have_count(0)
    permit(monkeypatch, "quotes", "estimates")
    db.execute("UPDATE quote SET canceled=true WHERE id=1")
    desk.reload()
    expect(desk.locator(".workParty div")).to_be_visible()
    expect(desk.locator(".workParty button")).to_have_count(0)


def test_saved_then_corrected(desk, db):  # noqa: F811
    """견적서를 저장한 화면에서 이어서 고쳐도 옛 버전으로 보내지 않는다."""
    desk.visit("estimates")
    desk.locator("#newEstimate").click()
    desk.locator('#finder [data-customer="1"]').click()
    notice = desk.locator("#sheetForm [name=notice]")
    notice.fill("확인")
    desk.locator(".workParty button").click()
    assert desk.asked == ["저장하지 않은 내용이 있습니다. 먼저 저장해 주세요."]
    desk.locator("#sheetForm button[type=submit]").click()
    expect(desk.locator("#sheetForm footer [role=status]")).to_contain_text("저장")
    correct(desk, person="박 과장")
    expect(desk.locator(".workParty div")).to_have_text("담당자　박 과장")
    expect(notice).to_have_value("확인")


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
@pytest.mark.parametrize("refused", [False, True])
def test_late_answer(desk, db, refused):  # noqa: F811
    """저장의 답이 늦을 때 창을 닫아도, 다시 그릴 때까지 뒤의 화면이 잠겨 그사이 적은 수량이 사라지지 않는다. 저장하지 못하면 풀고 알린다."""
    desk.visit("orders/1")
    quantity, held, reads = line(desk, 0).locator("[name=quantity]"), [], []
    desk.route("**/order-party", lambda route: held.append(route))
    correct(desk, person="박 과장")
    wait_for(desk, held)
    desk.locator("#customerDialog").get_by_role("button", name="취소").click()
    expect(desk.locator("#customerDialog")).to_be_hidden()

    def locked():
        quantity.evaluate("el=>el.focus()")
        assert quantity.evaluate("el=>!!el.closest('[inert]')&&document.activeElement!==el")

    locked()
    if refused:
        db.execute("UPDATE sales_order SET version=version+1 WHERE id=1")
        held[0].continue_()
        expect(desk.locator("#app [inert]")).to_have_count(0)
        assert len(desk.asked) == 1 and "다른 화면에서 이 수주를 먼저 바꿨습니다." in desk.asked[0]
        assert written(db, "sales_order", 1) == ("", "", "")
        return
    # 저장은 끝났고 자료를 다시 읽는 사이에도 잠겨 있다.
    desk.route("**/products", lambda route: reads.append(route))
    held[0].continue_()
    wait_for(desk, reads)
    locked()
    desk.unroute("**/products")
    reads[0].continue_()
    expect(desk.locator(".workParty div")).to_have_text("담당자　박 과장")
    expect(desk.locator("#app [inert]")).to_have_count(0)
    quantity.fill("77")
    expect(quantity).to_have_value("77")


def test_names(desk, db):  # noqa: F811
    """고객사 이름을 고쳐도 업무에는 접수할 때의 이름이 보이고 고객사 화면으로 이어진다. 새 이름으로도 찾는다."""
    db.execute("UPDATE customer SET name='새 이름' WHERE id=1")
    for address, words in (("orders", "발주"), ("estimates", "견적서"), ("quotes", "분석")):
        desk.visit(address)
        for name in ("새 이름", "테스트 전자"):
            desk.locator(".search input").fill(name)
            expect(desk.locator("#list tr").nth(1)).to_contain_text("테스트 전자")
    desk.visit("orders/1")
    link = desk.locator(".detail h2 a")
    expect(link).to_have_text("테스트 전자")
    link.click()
    expect(desk.locator(".detail h2")).to_have_text("새 이름")
    desk.visit("mail/2")
    expect(desk.locator(".workLine .who").first).to_have_text("테스트 전자")


def test_sheet_is_not_changed(desk, db, web):  # noqa: F811
    """담당자 칸의 모양이 견적서 양식에 번지지 않는다. 양식의 '수신'과 '공급자'는 작성 화면과 출력에서 표의 모든 줄에 걸친 칸이고, 담당자는 보통 글자다."""
    measured = """heads => heads.map(head => {
      const table=head.closest('table')
      return [head.textContent,getComputedStyle(head).display,head.rowSpan===table.rows.length,
        Math.abs(head.getBoundingClientRect().height-table.getBoundingClientRect().height)<4]
    })"""
    desk.visit("estimates")
    desk.locator("#newEstimate").click()
    desk.locator('#finder [data-customer="1"]').click()
    heads = desk.locator(".sheetHead th.party")
    expect(heads.first).to_be_visible()
    sheet = heads.evaluate_all(measured)
    assert [head[0] for head in sheet] == ["수신", "공급자"] and all(head[1:] == ["table-cell", True, True] for head in sheet), sheet
    looks = "node => { const {fontWeight,color,backgroundColor}=getComputedStyle(node); return [fontWeight,color,backgroundColor] }"
    weight, color, background = desk.locator(".workParty div").evaluate(looks)
    assert (weight, background) == ("400", "rgba(0, 0, 0, 0)") and color == desk.locator(".workParty").evaluate(looks)[1]
    eid = db.execute("SELECT max(id) FROM quote").fetchone()[0]
    complete(db, eid)
    desk.goto("about:blank")
    desk.goto(f"{web}/#quote-print/{eid}/1")
    expect(desk.locator("#papers .paper").first).to_be_visible()
    desk.emulate_media(media="print")
    assert desk.locator("#papers .sheetHead th.party").evaluate_all(measured) == sheet
