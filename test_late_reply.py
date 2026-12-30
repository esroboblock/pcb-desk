"""저장의 답이 늦게 온 때의 화면 검사. 답을 붙잡아 두고 그사이 화면을 옮기거나 더 적는다.

화면에 보이는 것만 보므로 화면 코드의 자리나 이름이 바뀌어도 그대로 쓴다.
"""

from contextlib import contextmanager
from typing import Callable, NamedTuple

import pytest

import app
from conftest import desk_value, handoff_data

expect = pytest.importorskip("playwright.sync_api").expect

from test_estimate import finish_reanalysis, row, save as save_rows  # noqa: E402
from test_mail_sync import CHANNEL, external, sent_letter, submit  # noqa: E402,F401
from test_order import model, new_order  # noqa: E402
from test_product_dialog import give_reason, page, review_items  # noqa: E402,F401
from test_spec_page import order, wait_for  # noqa: E402

pytestmark = pytest.mark.browser

UNSAVED = "저장하지 않은 내용이 있습니다. 저장하지 않고 나갈까요?"
SAVING = "저장하는 중입니다. 나가도 저장은 계속됩니다. 나갈까요?"
REFUSED = "다른 곳에서 먼저 바꿨습니다."


@pytest.fixture
def desk(page, web, db):  # noqa: F811
    """견적요청 1, 견적서 2와 3, 발주 1(옮겨 갈 곳)과 2, 등록하지 않은 메일 2, 고객사 1의 키트 2가 있다. 제품은 발주의 모델까지 7개다."""
    db.execute("INSERT INTO product(customer_id,code,name) VALUES (1,'SENS','센서')")
    db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','등록할 메일')")
    db.execute("INSERT INTO kit(customer_id,name,cols,rows,width,height) VALUES (1,'고칠 키트',1,1,50,40)")
    db.execute("INSERT INTO kit_product(customer_id,kit_id,product_id,quantity) VALUES (1,2,1,1)")
    order(db, 1, ("옮겨 간 곳", 5, None, {}))
    order(db, 1, ("고칠 보드", 10, None, {}), ("다른 보드", 20, None, {}))
    for _ in range(2):
        app.create_estimate(db, {"customer": 1})
    page.base, page.asked, page.refuse = web, [], False

    def answer(dialog):
        page.asked.append(dialog.message)
        dialog.dismiss() if page.refuse else dialog.accept()

    page.on("dialog", answer)
    page.set_default_timeout(8000)
    return page


def visit(page, route, ready="#app h1, .mailbar"):  # noqa: F811
    page.goto("about:blank")
    page.goto(f"{page.base}/#{route}")
    expect(page.locator(ready).first).to_be_visible()


def hold(page, url, method="POST"):  # noqa: F811
    """이 주소로 보내는 첫 요청 하나를 붙잡는다."""
    held = []

    def handle(route):
        if held or route.request.method != method:
            route.fallback()
        else:
            held.append(route)

    page.route(url, handle)
    return held


def settle(page):  # noqa: F811
    """받은 답을 화면에 다 쓸 때까지 기다린다."""
    page.evaluate("()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>setTimeout(done))))")


@contextmanager
def reads(page):  # noqa: F811
    """안에서 시작한 자료 다시 읽기가 끝날 때까지 기다린다."""
    def read(name):
        return page.expect_response(lambda r: r.request.method == "GET" and r.url.endswith(name))

    with read("/products") as catalog, read("/overview") as overview:
        yield
    catalog.value.finished()
    overview.value.finished()
    settle(page)


def hold_reads(page):  # noqa: F811
    """이제부터 자료 읽기의 답을 화면 안에서 붙잡고 화면을 그린 횟수를 센다. 답의 내용까지 읽어 두므로 놓으면 그리기까지 바로 이어진다."""
    page.evaluate("""()=>{
      const real=window.fetch
      window.reads=[]
      window.fetch=async(...args)=>{
        const answer=await real(...args)
        if(!window.reads||!/\\/(products|overview)$/.test(args[0]))return answer
        const data=await answer.json()
        await new Promise(go=>window.reads.push(go))
        return {ok:true,json:()=>Promise.resolve(data)}
      }
      window.drawn=0
      new MutationObserver(list=>{if(list.some(m=>m.addedNodes.length))window.drawn++}).observe(document.querySelector('#app'),{childList:true})
    }""")


def reading(page, count=2):  # noqa: F811
    """붙잡을 읽기가 올 때까지 기다린다."""
    page.wait_for_function("count=>window.reads.length===count", arg=count)


def move(page, route):  # noqa: F811
    """붙잡은 읽기를 화면을 옮기는 순간에 놓는다. 주소는 바뀌었고 hashchange는 아직 오지 않은 때다. 옮긴 뒤의 읽기는 다시 붙잡는다."""
    reading(page)
    page.evaluate("""route=>{
      window.drawn=0
      location.hash=route
      window.reads.splice(0).forEach(go=>go())
    }""", route)
    reading(page)
    settle(page)


def finish(page, count=2):  # noqa: F811
    """붙잡은 읽기를 놓고 다 그릴 때까지 기다린다. 그 뒤의 읽기는 붙잡지 않는다."""
    reading(page, count)
    page.evaluate("""()=>{
      const held=window.reads
      window.reads=null
      held.forEach(go=>go())
    }""")
    desk_value(page, "desk=>desk.lastRead")
    settle(page)


def leave(page, text="적던 메모"):  # noqa: F811
    """다른 발주로 가서 메모를 적는다. 그때 묻는 말은 따로 검사하므로 비운다."""
    page.evaluate("location.hash='#orders/1'")
    memo = page.locator('#memoText[data-memo="order/1"]')
    memo.fill(text)
    page.asked.clear()
    return memo


def kept(page, memo, text="적던 메모"):  # noqa: F811
    assert page.evaluate("location.hash") == "#orders/1"
    expect(memo).to_have_value(text)
    expect(memo).to_be_focused()


def josa(text):
    return text + ("을" if text[-1] in "013678" or "가" <= text[-1] <= "힣" and (ord(text[-1]) - 0xAC00) % 28 else "를")


def new_number(table, name, done):
    """마지막에 만든 문서의 번호를 넣은 알림글이다."""
    def note(db):
        if table in ("quote", "estimate"):
            key, number = db.execute(f"SELECT id,number FROM {table} ORDER BY id DESC LIMIT 1").fetchone()
            assert number is None
            return f"{name} {josa(f'초안 #{key}')} {done}."
        return f"{name} {josa(db.execute(f'SELECT number FROM {table} ORDER BY id DESC LIMIT 1').fetchone()[0])} {done}."
    return note


def grid_cell(page, key="model"):  # noqa: F811
    return page.locator(f'.grid [data-r="0"][data-key={key}]')


def type_cell(page, text, key="model"):  # noqa: F811
    grid_cell(page, key).click()
    page.keyboard.type(text)
    page.keyboard.press("Enter")


def add_item(page):  # noqa: F811
    page.locator("#products .findItem").click()
    page.locator('#finder [data-add="4"]').click()


def edit_product(page):  # noqa: F811
    page.locator('[data-open="1"]').click()
    page.locator("#productDialog [name=thickness]").fill("2")
    page.locator("#productDialog [type=submit]").click()


def create_product(page):  # noqa: F811
    page.locator("#app .newProduct").click()
    dialog = page.locator("#productDialog")
    if dialog.locator("[name=customer_id]").count():
        dialog.locator("[name=customer_id]").select_option("1")
    dialog.locator("[name=name]").fill("새 보드")
    dialog.locator("[type=submit]").click()


def save_specs(page):  # noqa: F811
    page.locator("#productSpecs [name=thickness]").fill("2")
    page.locator("#productSpecs [type=submit]").click()


def register(page):  # noqa: F811
    page.locator("#customer").select_option(label="테스트 전자")
    page.locator("#register").click()


def edit_order(page):  # noqa: F811
    page.locator("#orderForm [name=quantity]").first.fill("77")
    page.locator("#orderForm footer button").click()


def create_order(page):  # noqa: F811
    page.locator("#orderForm .findItem").click()
    page.locator('#finder [data-add="1"]').click()
    page.locator("#finder .productActions button").click()
    page.locator("#orderForm [name=quantity]").fill("30")
    page.locator("#orderForm footer button").click()


def quote_models(page):  # noqa: F811
    page.locator('tr[data-id="2"] .pick input').check()
    page.locator("#quoteModels").click()


def start_estimate(page):  # noqa: F811
    page.locator("#newEstimate").click()
    page.locator('#finder [data-customer="1"]').click()


def save_sheet(page):  # noqa: F811
    type_cell(page, "적은 모델")
    page.locator("#sheetForm [type=submit]").click()


def save_kit(page):  # noqa: F811
    for name, value in (("width", "80"), ("height", "60"), ("name", "저장한 키트")):
        page.locator(f"#kitForm [name={name}]").fill(value)
    page.locator("#kitForm [type=submit]").click()


def kit_estimate(db):
    app.insert_line(db, app.insert_estimate(db, None, None, 1), 2, 10)


def analyzing(db):
    """분석할 모델 4가 있는 발주 3."""
    with db.transaction():
        app.create_order(db, new_order(model("분석할 보드")))


def edit_analysis(page):  # noqa: F811
    page.locator('[data-open="4"]').click()
    page.locator("#productDialog [name=thickness]").fill("2")
    page.locator("#productDialog [type=submit]").click()


def save_prices(page):  # noqa: F811
    page.get_by_label("1행 단가").fill("1500")
    page.locator("#pricing [type=submit]").click()


def delete(page):  # noqa: F811
    page.locator(".deleteRecord").click()
    page.locator("#deleteDialog .confirmDelete").click()


class Save(NamedTuple):
    route: str
    act: Callable
    url: str
    done: str  # 저장됐는지 보는 SQL
    after: str  # 그대로 있을 때 보이는 주소
    shown: str  # 그대로 있을 때 보이는 칸
    text: str
    made: Callable | None = None  # 떠났을 때의 알림글
    method: str = "POST"
    prepare: Callable = lambda db: None


SAVES = {
    "품목 삭제": Save("quote/1", lambda page: page.locator('[data-remove="2"]').click(), "quote-items",
                  "SELECT count(*)=1 FROM quote_item", "#quote/1", "#products [role=status]", "아이템을 삭제했습니다."),
    "품목 추가": Save("quote/1", add_item, "quote-items", "SELECT count(*)=3 FROM quote_item",
                  "#quote/1", "#finder [role=status]", "‘센서’ 제품을 요청에 넣었습니다."),
    "품목 저장": Save("quote/1", edit_product, "quote-items", "SELECT (spec->>'thickness')::float=2 FROM quote_item WHERE id=1",
                  "#quote/1", "#products [role=status]", "제품을 저장했습니다."),
    "품목 등록": Save("quote/1", create_product, "quote-items", "SELECT count(*)=3 FROM quote_item",
                  "#quote/1", "#products [role=status]", "제품을 등록하고 요청에 추가했습니다.",
                  lambda db: "‘새 보드’ 제품을 등록하고 요청에 추가했습니다."),
    "요청 등록": Save("mail/2", register, "quotes", "SELECT count(*)=4 FROM quote",
                  "#mail/2", '.detail a[href="#quote/4"]', "초안 #4", new_number("quote", "견적요청", "등록했습니다")),
    "제품 등록": Save("products", create_product, "products", "SELECT count(*)=8 FROM product",
                  "#products/8", "#app h2", "새 보드",
                  lambda db: f"제품 {db.execute('SELECT code FROM product WHERE id=8').fetchone()[0]} · 새 보드를 등록했습니다."),
    "제품 사양": Save("products/1", save_specs, "product-specs", "SELECT thickness=2 FROM product WHERE id=1",
                  "#products/1", "#productSpecs [role=status]", "제품 사양을 저장했습니다."),
    "새 키트": Save("kits/new/1", save_kit, "kits", "SELECT count(*)=3 FROM kit",
                 "#kits/3", "#app h2", "K-0003", lambda db: "키트 K-0003 · 저장한 키트를 만들었습니다."),
    "키트 고치기": Save("kits/2/edit", save_kit, "kits", "SELECT width=80 FROM kit WHERE id=2", "#kits/2", "#app h2", "저장한 키트"),
    "견적서 생성": Save("quote/1", lambda page: page.locator("#issue").click(), "estimates", "SELECT count(*)=3 FROM estimate",
                   "#quote/1", "#app h1", "견적서 상세",
                   lambda db: f"견적서 {josa('초안 #1')} 만들었습니다.",
                   prepare=lambda db: handoff_data(db, 1)),
    "견적서 복사": Save("quote/2", lambda page: page.locator("[data-act=copy]").click(), "estimates",
                   "SELECT count(*)=3 FROM estimate", "#quote/4", "#app h1", "견적서 상세",
                   new_number("estimate", "견적서", "만들었습니다")),
    "신규 견적": Save("estimates", start_estimate, "estimates", "SELECT count(*)=3 FROM estimate",
                  "#quote/4", "#app h1", "견적서 상세", new_number("estimate", "견적서", "만들었습니다")),
    "모델로 견적서": Save("orders", quote_models, "estimates", "SELECT count(*)=3 FROM estimate",
                    "#quote/4", '.grid [data-r="0"][data-key=model]', "고칠 보드", new_number("estimate", "견적서", "만들었습니다")),
    "발주로 견적서": Save("orders/2", lambda page: page.locator("#quoteOrder").click(), "estimates", "SELECT count(*)=3 FROM estimate",
                    "#quote/4", '.grid [data-r="1"][data-key=model]', "다른 보드", new_number("estimate", "견적서", "만들었습니다")),
    "견적서 표": Save("quote/2", save_sheet, "estimate-sheet", "SELECT version=2 FROM estimate WHERE id=2",
                  "#quote/2", "#sheetForm footer [role=status]", "저장했습니다."),
    "키트 단가": Save("quote/4", save_prices, "prices", "SELECT price=1500 FROM estimate_item",
                  "#quote/4", "#pricing [role=status]", "저장했습니다.", prepare=kit_estimate),
    "발주 고치기": Save("orders/2", edit_order, "order-models", "SELECT quantity=77 FROM order_model WHERE id=2",
                   "#orders/2", "#orderForm footer [role=status]", "저장했습니다."),
    "분석 저장": Save("quotes/o3", edit_analysis, "order-analysis", "SELECT spec->'thickness'='2' FROM order_model WHERE id=4",
                  "#quotes/o3", "#products [role=status]", "제품을 저장했습니다.", prepare=analyzing),
    "분석 완료": Save("quotes/o3", lambda page: page.locator("[data-finish]").click(), "order-analysis",
                  "SELECT analysis='완료' FROM order_model WHERE id=4", "#quotes/o3", "#products [role=status]",
                  "‘분석할 보드’ 모델의 분석을 마쳤습니다. 이제 수주 대기입니다.", prepare=analyzing),
    "새 발주": Save("orders/new?customer=1", create_order, "orders", "SELECT count(*)=3 FROM sales_order",
                 "#orders/3", "#app h1", "발주 상세", new_number("sales_order", "발주", "올렸습니다")),
    "기록 삭제": Save("mail/2", delete, "records/mail/2", "SELECT count(*)=1 FROM mail",
                  "#mail", ".mailbar", "받은 메일", method="DELETE"),
}


def send(page, save):  # noqa: F811
    """저장을 보내고 붙잡아 둔 요청을 돌려준다."""
    visit(page, save.route)
    held = hold(page, f"**/{save.url}", save.method)
    save.act(page)
    wait_for(page, held)
    return held[0]


@pytest.mark.parametrize("name", SAVES)
def test_left_screen_is_kept(desk, db, name):
    """답이 오기 전에 떠났으면 옮겨 간 화면과 적던 값, 초점을 건드리지 않고 자료만 읽는다. 새 문서를 만들었으면 알린다."""
    save = SAVES[name]
    save.prepare(db)
    late = send(desk, save)
    memo = leave(desk)
    if save.made:
        with desk.expect_event("dialog"):
            late.continue_()
    else:
        with reads(desk):
            late.continue_()
    kept(desk, memo)
    assert db.execute(save.done).fetchone()[0]
    assert desk.asked == ([save.made(db)] if save.made else [])


@pytest.mark.parametrize("name", SAVES)
def test_left_failure_is_told(desk, db, name):
    """떠난 뒤에 거절되거나 연결이 끊기면 알림창으로 알린다."""
    save = SAVES[name]
    save.prepare(db)
    for lost in (False, True):
        late = send(desk, save)
        memo = leave(desk)
        with desk.expect_event("dialog"):
            late.abort() if lost else late.fulfill(status=400, json={"message": REFUSED})
        kept(desk, memo)
        assert len(desk.asked) == 1 and desk.asked[0]
        assert (desk.asked[0] == REFUSED) != lost
        memo.fill("")
        desk.unroute_all()


@pytest.mark.parametrize("name", SAVES)
def test_same_screen_as_before(desk, db, name):
    """보낸 화면에 그대로 있으면 그 화면을 다시 그리거나 새 문서로 넘어가고, 따로 알리지 않는다."""
    save = SAVES[name]
    save.prepare(db)
    late = send(desk, save)
    desk.asked.clear()
    late.continue_()
    expect(desk.locator(save.shown).first).to_contain_text(save.text)
    expect(desk).to_have_url(f"{desk.base}/{save.after}")
    # 제품을 넣거나 등록하는 창은 이어서 넣을 수 있게 남는다.
    expect(desk.locator("dialog[open]")).to_have_count(1 if name in ("품목 추가", "품목 등록") else 0)
    assert db.execute(save.done).fetchone()[0]
    assert not desk.asked


@pytest.mark.parametrize("route,button,menu,url,name", [
    ("quote/1", "[data-state]", "취소", "quote-status", "취소"), ("estimates", '[data-estimate="2"]', "취소", "estimate-status", "취소"),
    ("orders/2", '[data-model="2"]', "투입", "order-status", "투입")])
def test_status_button_gets_focus_back(desk, route, button, menu, url, name):
    """상태를 바꾼 뒤 초점은 누른 자리로 돌아온다."""
    visit(desk, route)
    # 메뉴는 스크롤하면 닫히므로 단추를 먼저 화면 안에 둔다.
    desk.locator(button).scroll_into_view_if_needed()
    desk.locator(button).click()
    desk.get_by_role("menuitem", name=menu, exact=True).click()
    if url in ("quote-status", "estimate-status"):
        give_reason(desk)
    expect(desk.locator(".state", has=desk.locator(button)).locator("em")).to_have_text(name)
    expect(desk.locator(button)).to_be_focused()


def test_made_without_number(desk, db):
    """만들기는 했는데 자료를 다시 읽지 못했으면 번호 없이 알리고 목록을 확인하라고 한다."""
    late = send(desk, SAVES["신규 견적"])
    memo = leave(desk)
    desk.route("**/products", lambda route: route.abort())
    with desk.expect_event("dialog"):
        late.continue_()
    kept(desk, memo)
    assert desk.asked == ["견적서를 만들었습니다. 견적서 목록을 새로고침해 확인해 주세요."]


def test_left_during_reread(desk, db):
    """저장의 답은 왔고 자료를 다시 읽는 사이에 떠나도 같다."""
    visit(desk, "orders/2")
    held = hold(desk, "**/products", "GET")
    edit_order(desk)
    wait_for(desk, held)
    memo = leave(desk)
    with desk.expect_event("requestfinished", lambda request: request == held[0].request):
        held[0].continue_()
    settle(desk)
    kept(desk, memo)
    # 옮겨 간 발주에 저장했다고 적지 않는다.
    expect(desk.locator("#orderForm footer [role=status]")).to_be_empty()
    assert not desk.asked


@pytest.mark.parametrize("late", ["제품 저장", "상태 변경"])
def test_later_product_dialog(desk, db, late):
    """답을 기다리는 동안 연 제품 창과 적던 값은 남고, 창을 닫으면 바뀐 것이 보인다."""
    visit(desk, "quote/1")
    dialog, thickness = desk.locator("#productDialog"), desk.locator("#productDialog [name=thickness]")
    held = hold(desk, "**/quote-status" if late == "상태 변경" else "**/quote-items")
    if late == "제품 저장":
        desk.locator('[data-open="1"]').click()
        dialog.locator("[name=name]").fill("바꾼 이름")
        dialog.locator("[type=submit]").click()
        wait_for(desk, held)
        dialog.get_by_text("취소", exact=True).click()
    else:
        desk.locator("[data-state]").click()
        desk.get_by_role("menuitem", name="취소").click()
        give_reason(desk)
        wait_for(desk, held)
        desk.locator("#cancelDialog").get_by_role("button", name="닫기").click()
    wait_for(desk, held)
    desk.asked.clear()
    desk.locator('[data-open="2"]').click()
    thickness.fill("3.3")
    with reads(desk):
        held[0].continue_()
    expect(dialog).to_be_visible()
    expect(thickness).to_have_value("3.3")
    expect(thickness).to_be_focused()
    dialog.get_by_text("취소", exact=True).click()
    if late == "제품 저장":
        expect(desk.locator('[data-open="1"]')).to_have_text("바꾼 이름")
    else:
        expect(desk.locator(".state em").first).to_have_text("취소")
    expect(dialog).to_be_hidden()
    assert not desk.asked


def test_someone_saved_first(desk, db):
    """먼저 저장한 사람이 있으면 까닭을 알리고 적은 값과 창을 그대로 둔다. 창을 닫거나 다시 열면 지금 값이 보인다."""
    def send(form, reason):
        with reads(desk):
            form.locator("[type=submit]").click()
        expect(form.locator("[role=status]")).to_contain_text(reason)
        expect(note).to_have_value("늦은 특이사항")

    saved = "SELECT spec->>'name',spec->'thickness',spec->>'note' FROM quote_item WHERE id=1"
    visit(desk, "quote/1")
    dialog, opened = desk.locator("#productDialog"), desk.locator('[data-open="1"]')
    note = dialog.locator("[name=note]")
    opened.click()
    db.execute("UPDATE quote_item SET spec=spec||jsonb_build_object('name','먼저 바꾼 이름','thickness',2) WHERE id=1")
    note.fill("늦은 특이사항")
    # 자료를 새로 읽은 뒤에 그대로 다시 눌러도 덮어쓰지 않는다.
    for _ in range(2):
        send(dialog, "먼저 바꿨습니다. 제품명: 먼저 바꾼 이름, 두께: 2.")
    assert db.execute(saved).fetchone() == ("먼저 바꾼 이름", 2, None)
    dialog.get_by_text("취소", exact=True).click()
    expect(opened).to_have_text("먼저 바꾼 이름")
    opened.click()
    expect(dialog.locator("[name=thickness]")).to_have_value("2")
    note.fill("본 뒤에 적음")
    dialog.locator("[type=submit]").click()
    expect(desk.locator("#products [role=status]")).to_have_text("제품을 저장했습니다.")
    assert db.execute(saved).fetchone() == ("먼저 바꾼 이름", 2, "본 뒤에 적음")
    # 창을 연 사이 조합했으면 적은 KIT 크기를 저장한 것처럼 닫지 않는다.
    opened.click()
    app.save_combo(db, {"quote": 1, "action": "create", "items": [1, 2]})
    for side, size in (("width", "777"), ("height", "666")):
        dialog.locator(f"[name=kit_{side}]").fill(size)
    note.fill("늦은 특이사항")
    send(dialog, "먼저 바꿨습니다. 조합: 다른 제품과 묶음.")
    expect(dialog.locator("[name=kit_width]")).to_have_value("777")
    dialog.get_by_text("취소", exact=True).click()
    expect(desk.locator("#products [data-release]")).to_have_count(1)

    visit(desk, "products/1")
    form = desk.locator("#productSpecs")
    note = form.locator("[name=note]")
    db.execute("UPDATE product SET thickness=3.2 WHERE id=1")
    note.fill("늦은 특이사항")
    send(form, "두께: 3.2.")

    visit(desk, "kits/2/edit")
    db.execute("UPDATE kit SET width=70 WHERE id=2")
    form, name = desk.locator("#kitForm"), desk.locator("#kitForm [name=name]")
    name.fill("늦은 이름")
    with reads(desk):
        form.locator("[type=submit]").click()
    assert "크기: 70×40" in desk.asked[-1]
    expect(name).to_have_value("늦은 이름")
    # 새로 읽은 뒤에 구성을 고쳐도 첫 제품은 추가할 제품에 나오지 않는다.
    form.locator("select").select_option("3")
    form.get_by_role("button", name="제품 추가").click()
    expect(form.locator("select option[value='1']")).to_have_count(0)
    assert db.execute("SELECT name,width FROM kit WHERE id=2").fetchone() == ("고칠 키트", 70)


@pytest.mark.parametrize("route,form,first,second,done", [
    ("products/1", "#productSpecs", ("thickness", "2"), ("note", "이어 적음"), "SELECT thickness=2 AND note='이어 적음' FROM product WHERE id=1"),
    ("quote/1", "#productDialog", ("name", " 바꾼 이름 "), ("array_cols", "3"), "SELECT spec->>'name'='바꾼 이름' AND array_cols=3 FROM quote_item WHERE id=1"),
    ("kits/2/edit", "#kitForm", ("name", " 바꾼 이름 "), ("width", "80"), "SELECT name='바꾼 이름' AND width=80 FROM kit WHERE id=2"),
], ids=["product", "item", "kit"])
def test_own_save_is_not_someone_else(desk, db, route, form, first, second, done):
    """저장한 뒤 자료를 다시 읽지 못해 화면이 그대로여도, 이어서 적고 저장하면 제 저장 때문에 막히지 않는다."""
    visit(desk, route)
    if route == "quote/1":
        desk.locator('[data-open="1"]').click()
        desk.locator(form).locator("[name=array_rows]").fill("1")
        desk.locator(form).locator("[name=array_cols]").fill("1")
    form = desk.locator(form)
    desk.route("**/products", lambda route: route.abort(), times=1)
    for field, value in (first, second):
        form.locator(f"[name={field}]").fill(value)
        with desk.expect_response(lambda r: r.request.method == "POST") as saved:
            form.locator("[type=submit]").click()
        assert saved.value.ok
        settle(desk)
        if field == first[0]:
            expect(form.locator("[type=submit]")).to_be_enabled()
            expect(form.locator(f"[name={field}]")).to_have_value(value)
    assert db.execute(done).fetchone() == (True,)


def test_own_mixed_kit_continues(desk, db):
    """혼합 키트의 구성을 이어서 고쳐도 제 저장과 부딪히지 않는다. 답을 기다리는 동안 고친 수량은 저장한 값으로 보지 않는다."""
    def save(*parts, meanwhile=None):
        desk.route("**/products", lambda route: route.abort(), times=1)
        held = hold(desk, "**/kits")
        with desk.expect_response(lambda r: r.request.method == "POST") as saved:
            form.locator("[type=submit]").click()
            wait_for(desk, held)
            if meanwhile:
                count.fill(meanwhile)
            held[0].continue_()
        assert saved.value.ok
        settle(desk)
        expect(form.locator("[type=submit]")).to_be_enabled()
        assert db.execute("SELECT product_id,quantity FROM kit_product WHERE kit_id=2 ORDER BY quantity,product_id").fetchall() == sorted(parts, key=lambda part: part[::-1])

    visit(desk, "kits/2/edit")
    form = desk.locator("#kitForm")
    count = form.get_by_label("추가 제품 1 수량")
    form.locator("[name=cols]").fill("4")
    form.locator("select").select_option("3")
    form.get_by_role("button", name="제품 추가").click()
    save((1, 3), (3, 1))
    count.fill("2")
    save((1, 2), (3, 2), meanwhile="3")
    save((1, 1), (3, 3))
    form.get_by_role("button", name="제외").click()
    save((1, 4))


def test_typed_kit_size(desk, db):
    """같은 견적요청에서 답을 기다리거나 자료를 다시 읽는 동안 적은 KIT 크기는 남는다. 저장한 칸은 저장한 값이 된다."""
    app.update_item(db, {"action": "create", "quote": 1, "name": "셋째"})
    app.save_combo(db, {"action": "create", "quote": 1, "items": [1, 2]})
    visit(desk, "quote/1")
    width, height, status = desk.locator("[name=kit_width]").last, desk.locator("[name=kit_height]").last, desk.locator("#products [role=status]")
    # 품목 삭제의 답을 기다리는 동안 가로를, 다시 읽는 동안 세로를 적는다.
    held, reading = hold(desk, "**/quote-items"), hold(desk, "**/products", "GET")
    desk.locator('[data-remove="3"]').click()
    wait_for(desk, held)
    width.fill("190")
    held[0].continue_()
    wait_for(desk, reading)
    height.fill("90")
    reading[0].continue_()
    expect(status).to_have_text("아이템을 삭제했습니다.")
    expect(width).to_have_value("190")
    expect(height).to_have_value("90")
    expect(height).to_be_focused()
    # 크기를 보낸 뒤에 고친 칸은 고친 값으로, 그대로 둔 칸은 저장한 값으로 남는다.
    sizes = hold(desk, "**/quote-combos")
    height.press("Enter")
    wait_for(desk, sizes)
    width.fill("200")
    sizes[0].continue_()
    expect(status).to_have_text("조합의 KIT 사이즈를 저장했습니다.")
    expect(width).to_have_value("200")
    expect(height).to_have_value("90")
    assert db.execute("SELECT kit_width,kit_height FROM quote_combo").fetchone() == (190, 90)
    review_items(desk)
    # 고친 가로만 저장하지 않은 값이다.
    desk.locator("#issue").click()
    assert "먼저 저장" in desk.asked[-1]
    width.fill("190")
    desk.locator("#issue").click()
    expect(desk.locator("[data-act=start]")).to_be_visible()
    expect(desk).to_have_url(f"{desk.base}/#quote/1")


def open_combo_size(desk, db, width=100, height=80):
    app.save_combo(db, {"action": "create", "quote": 1, "items": [1, 2]})
    app.save_combo(db, {"action": "size", "quote": 1, "combo": 1, "kit_width": width, "kit_height": height})
    visit(desk, "quote/1")
    return desk.locator('[data-combo="1"]')


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
@pytest.mark.parametrize("initial,method,field,typed", [
    ((100, 80), "POST", "kit_width", "100"),
    ((100, 80), "POST", "kit_width", "110"),
    ((100, 80), "POST", "kit_width", None),
    ((None, None), "POST", "kit_width", ""),
    ((100, 80), "GET", "kit_width", "100"),
    ((100, 80), "GET", "kit_height", "80"),
], ids=["restore-width", "new-width", "untouched", "restore-empty", "width-during-get", "height-during-get"])
def test_combo_size_edited_while_saving(desk, db, initial, method, field, typed):
    form = open_combo_size(desk, db, *initial)
    width, height = form.locator("[name=kit_width]"), form.locator("[name=kit_height]")
    edited = form.locator(f"[name={field}]")
    status = desk.locator("#products [role=status]")
    issue = desk.locator("#issue")
    sizes = "SELECT kit_width,kit_height FROM quote_combo"
    expect(width).to_have_value("" if initial[0] is None else str(initial[0]))
    expect(height).to_have_value("" if initial[1] is None else str(initial[1]))
    width.fill("120")
    height.fill("90")
    held = hold(desk, "**/quote-combos")
    reading = hold(desk, "**/products", "GET") if method == "GET" else None
    height.press("Enter")
    wait_for(desk, held)
    reply = held[0].fetch()
    assert reply.ok
    assert db.execute(sizes).fetchone() == (120, 90)

    if reading is not None:
        held[0].fulfill(response=reply)
        wait_for(desk, reading)
        edited.fill(typed)
        reading[0].continue_()
    else:
        if typed is not None:
            edited.fill(typed)
        held[0].fulfill(response=reply)

    expect(status).to_have_text("조합의 KIT 사이즈를 저장했습니다.")
    expected_width = typed if field == "kit_width" and typed is not None else "120"
    expected_height = typed if field == "kit_height" else "90"
    expect(width).to_have_value(expected_width)
    expect(height).to_have_value(expected_height)
    if typed is not None:
        expect(edited).to_be_focused()
    expect(width).to_have_js_property("defaultValue", "120")
    expect(height).to_have_js_property("defaultValue", "90")
    assert db.execute(sizes).fetchone() == (120, 90)

    review_items(desk)
    if typed is not None:
        issue.click()
        assert desk.asked == ["조합의 KIT 사이즈를 먼저 저장해 주세요."]
        expect(desk).to_have_url(f"{desk.base}/#quote/1")
        desk.asked.clear()
        if typed == "":
            # 가로와 세로를 함께 적어야 저장할 수 있다.
            expected_width = "105"
            width.fill(expected_width)
        with reads(desk):
            form.get_by_role("button", name="저장").click()
        expect(width).to_have_js_property("defaultValue", expected_width)
        expect(height).to_have_js_property("defaultValue", expected_height)
        assert db.execute(sizes).fetchone() == (int(expected_width), int(expected_height))
    if typed is not None:
        review_items(desk)
    issue.click()
    expect(desk.locator("[data-act=start]")).to_be_visible()
    expect(desk).to_have_url(f"{desk.base}/#quote/1")
    assert not desk.asked


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_combo_size_save_keeps_other_drafts(desk, db):
    first = open_combo_size(desk, db)
    for name in ("셋째", "넷째", "다섯째"):
        app.update_item(db, {"action": "create", "quote": 1, "name": name})
    app.save_combo(db, {"action": "create", "quote": 1, "items": [3, 4]})
    app.save_combo(db, {"action": "size", "quote": 1, "combo": 2, "kit_width": 75, "kit_height": 65})
    visit(desk, "quote/1")
    other = desk.locator('[data-combo="2"] [name=kit_width]')
    pick = desk.locator("[data-pick]")
    other.fill("95")
    pick.check()

    width = first.locator("[name=kit_width]")
    width.fill("120")
    held = hold(desk, "**/quote-combos")
    width.press("Enter")
    wait_for(desk, held)
    other.fill("96")
    held[0].continue_()

    expect(desk.locator("#products [role=status]")).to_have_text("조합의 KIT 사이즈를 저장했습니다.")
    expect(other).to_have_value("96")
    expect(other).to_have_js_property("defaultValue", "75")
    expect(other).to_be_focused()
    expect(pick).to_be_checked()
    assert db.execute("SELECT kit_width,kit_height FROM quote_combo ORDER BY id").fetchall() == [(120, 80), (75, 65)]


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
@pytest.mark.parametrize("lost", [False, True], ids=["rejected", "disconnected"])
def test_combo_size_save_failure_keeps_draft_and_baseline(desk, db, lost):
    form = open_combo_size(desk, db)
    width, height = form.locator("[name=kit_width]"), form.locator("[name=kit_height]")
    held = hold(desk, "**/quote-combos")
    width.fill("120")
    if not lost:
        height.fill("")
    width.press("Enter")
    wait_for(desk, held)
    width.fill("100")
    height.fill("85")
    with desk.expect_event("dialog"):
        if lost:
            held[0].abort()
        else:
            reply = held[0].fetch()
            assert reply.status == 400
            held[0].fulfill(response=reply)

    expect(form.get_by_role("button", name="저장")).to_be_enabled()
    expect(width).to_have_value("100")
    expect(width).to_have_js_property("defaultValue", "100")
    expect(height).to_have_value("85")
    expect(height).to_have_js_property("defaultValue", "80")
    expect(height).to_be_focused()
    assert db.execute("SELECT kit_width,kit_height FROM quote_combo").fetchone() == (100, 80)
    assert desk.asked == [(
        "서버 연결을 확인하고 새로고침해 주세요." if lost else "KIT 크기는 가로와 세로를 모두 0보다 크게 입력해 주세요."
    )]


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
@pytest.mark.parametrize("method", ["POST", "GET"])
def test_combo_size_save_keeps_destination_screen(desk, db, method):
    form = open_combo_size(desk, db)
    width = form.locator("[name=kit_width]")
    width.fill("120")
    held = hold(desk, "**/quote-combos")
    reading = hold(desk, "**/products", "GET") if method == "GET" else None
    width.press("Enter")
    wait_for(desk, held)
    if reading is not None:
        held[0].continue_()
        wait_for(desk, reading)

    memo = leave(desk)
    original = memo.element_handle()
    if reading is None:
        with reads(desk):
            held[0].continue_()
    else:
        with desk.expect_event("requestfinished", lambda request: request == reading[0].request):
            reading[0].continue_()
        settle(desk)

    kept(desk, memo)
    assert memo.evaluate("(el, original) => el === original", original)
    expect(desk.locator("#orderForm footer [role=status]")).to_be_empty()
    assert db.execute("SELECT kit_width,kit_height FROM quote_combo").fetchone() == (120, 80)
    assert not desk.asked


def test_searching_while_status_changes(desk, db):
    """목록에서 상태를 바꾸고 찾기 칸에 이어 쳐도 바뀐 상태가 보이고, 치던 자리도 그대로다."""
    visit(desk, "estimates")
    held = hold(desk, "**/estimate-status")
    desk.locator('[data-estimate="2"]').click()
    desk.get_by_role("menuitem", name="취소").click()
    give_reason(desk)
    wait_for(desk, held)
    # 취소 사유 창의 모달 초점을 풀어야 목록에서 찾기 칸을 편집할 수 있다.
    desk.keyboard.press("Escape")
    expect(desk.locator("#cancelDialog")).to_be_hidden()
    search = desk.locator(".search input")
    search.type("초안 # 전자")
    for _ in range(3):
        search.press("ArrowLeft")
    held[0].continue_()
    expect(desk.locator("tr", has=desk.locator('[data-estimate="2"]')).locator("em")).to_have_text("취소")
    expect(search).to_be_focused()
    desk.keyboard.type("2")
    expect(search).to_have_value("초안 #2 전자")
    expect(desk.locator("[data-estimate]")).to_have_count(1)
    expect(desk.locator("[data-estimate=\"2\"]")).to_have_count(1)


def test_copy_while_typing(desk, db):
    """복사의 답을 기다리는 동안 견적서에 더 적었으면 넘어가지 않고 알린다."""
    visit(desk, "quote/2")
    type_cell(desk, "적은 모델")
    desk.locator("#sheetForm [type=submit]").click()
    expect(desk.locator("#sheetForm footer [role=status]")).to_have_text("저장했습니다.")
    held = hold(desk, "**/estimates")
    desk.locator("[data-act=copy]").click()
    wait_for(desk, held)
    desk.locator("#sheetForm [name=notice]").fill("이어서 적은 문구")
    with desk.expect_event("dialog"):
        held[0].continue_()
    expect(desk.locator("[data-act=copy]")).to_be_enabled()
    expect(desk.locator("#sheetForm [name=notice]")).to_have_value("이어서 적은 문구")
    assert desk.evaluate("location.hash") == "#quote/2"
    assert desk.asked == [SAVES["견적서 복사"].made(db)]


def test_finder_opened_again(desk, db):
    """신규 견적의 답을 기다리는 동안 창을 닫고 다시 열었으면 그 창은 그대로 두고 만든 것을 알린다."""
    visit(desk, "estimates")
    held = hold(desk, "**/estimates")
    start_estimate(desk)
    wait_for(desk, held)
    desk.locator("#finder .productActions button").click()
    desk.locator("#newEstimate").click()
    words = desk.locator("#finder [name=words]")
    words.fill("다른")
    with desk.expect_event("dialog"):
        held[0].continue_()
    expect(words).to_be_visible()
    expect(words).to_have_value("다른")
    assert desk.asked == [SAVES["신규 견적"].made(db)]
    # 창을 닫으면 새 견적서가 목록에 보인다.
    desk.locator("#finder .productActions button").click()
    desk.reload()
    expect(desk.locator("#app h1")).to_have_text("견적서 목록 3")


def test_finder_opened_after_linking_mail(desk, db):
    """메일을 잇는 동안 다른 찾기 창을 열었으면 그 창을 닫지 않는다."""
    visit(desk, "quote/2")
    held = hold(desk, "**/estimate-mails")
    desk.locator("#linkedMails header button").click()
    desk.locator("#finder [name=mail]").first.check()
    desk.locator("#finder .productActions button").last.click()
    wait_for(desk, held)
    desk.locator("#finder .productActions button").first.click()
    desk.locator(".findRow").click()
    desk.locator("#finder [name=words]").fill("센서")
    with reads(desk):
        held[0].continue_()
    expect(desk.locator("#finder")).to_be_visible()
    expect(desk.locator("#finderHeading")).to_have_text("제품 찾기")
    expect(desk.locator("#finder [name=words]")).to_have_value("센서")
    expect(desk.locator("#linkedMails [data-mail]")).to_have_count(1)


@pytest.mark.parametrize("answer", ["취소", "거절"])
def test_other_cancel_dialog(desk, db, answer):
    """모델 취소의 답을 기다리는 동안 다른 모델의 취소 창을 열었으면 그 창과 적던 사유를 건드리지 않는다."""
    visit(desk, "orders/2")
    held, dialog = hold(desk, "**/order-status"), desk.locator("#cancelDialog")

    def cancel(model, why):
        # 화면이 움직이면 메뉴가 닫히므로 다 움직인 뒤에 누른다.
        desk.locator(f'[data-model="{model}"]').scroll_into_view_if_needed()
        settle(desk)
        desk.locator(f'[data-model="{model}"]').click()
        desk.get_by_role("menuitem", name="취소").click()
        dialog.locator("textarea").fill(why)

    cancel(2, "중복")
    dialog.locator("button").last.click()
    wait_for(desk, held)
    dialog.locator("button").first.click()
    cancel(3, "다른 사유")
    if answer == "취소":
        with reads(desk):
            held[0].continue_()
    else:
        with desk.expect_event("dialog"):
            held[0].fulfill(status=400, json={"message": REFUSED})
    expect(dialog.locator("b")).to_have_text("다른 보드")
    expect(dialog.locator("textarea")).to_have_value("다른 사유")
    expect(dialog.locator("small")).to_be_empty()
    assert desk.asked == ([] if answer == "취소" else [REFUSED])
    dialog.locator("button").first.click()
    expect(desk.locator(".state", has=desk.locator('[data-model="2"]')).locator("em")).to_have_text("취소" if answer == "취소" else "대기")


@pytest.mark.parametrize("done", [True, False], ids=["완료", "완료 실패"])
@pytest.mark.parametrize("way", ["단추", "열린 창", "늦은 답"])
def test_nothing_is_added_while_completing(desk, db, way, done):
    """견적서를 완료하는 동안에는 제품과 수주 모델을 넣을 수 없다. 열어 둔 창이나 늦게 온 답이 넣으려 하면 알린다. 완료하지 못했으면 다시 넣을 수 있다."""
    save_rows(db, [row(model="보드", layers="4", pcs=100, kit=10, price=1000)], eid=2)
    finish_reanalysis(db, 2)
    price_id, = db.execute("SELECT id FROM quote_price WHERE quote_id=2").fetchone()
    visit(desk, "quote/2")
    expect(desk.locator("#sheetForm")).to_be_visible()
    refused = "완료를 시작한 뒤라 ‘센서’ 사양을 넣지 않았습니다. 완료되지 않았으면 다시 넣어 주세요."

    def add():
        desk.locator("#finder .hit", has_text="센서").get_by_role("button", name="넣기").click()

    def close():
        desk.locator("#finder .productActions button").click()

    if way == "늦은 답":
        late = hold(desk, "**/estimate-rows/**", "GET")
        desk.locator(".findRow").click()
        add()
        wait_for(desk, late)
        close()
    if way == "열린 창":
        type_cell(desk, "1200", "price")
        stored = hold(desk, "**/estimate-sheet")
    held = hold(desk, "**/estimate-status")
    desk.locator("[data-act=complete]").click()
    if way == "열린 창":
        # 저장하는 동안 창만 열어 두면 이어서 완료한다.
        wait_for(desk, stored)
        desk.locator(".findRow").click()
        assert stored[0].request.post_data_json["return_rows"] is True
        with desk.expect_response("**/estimate-sheet") as saved:
            stored[0].continue_()
        assert saved.value.status == 200
        assert saved.value.json()["rows"][0]["price_id"] == price_id
    wait_for(desk, held)
    desk.asked.clear()
    if way == "단추":
        for button in (".findRow", ".findOrder"):
            desk.locator(button).scroll_into_view_if_needed()
            desk.locator(button).click(force=True)
            settle(desk)
            expect(desk.locator("#finder")).to_be_hidden()
    else:
        with desk.expect_event("dialog"):
            add() if way == "열린 창" else late[0].continue_()
        assert desk.asked == [refused]
    if done:
        with reads(desk):
            held[0].continue_()
        expect(desk.locator("#estimateState em")).to_have_text("발행 완료")
        issued, = db.execute("SELECT sheet FROM quote_revision WHERE quote_id=2").fetchone()
        assert [r["price_id"] for r in issued["rows"]] == [price_id]
        assert [p["id"] for p in issued["prices"]] == [price_id]
        return
    with desk.expect_event("dialog"):
        # 화면을 다시 그리지 않는 거절이라 열어 둔 창이 남는다.
        held[0].fulfill(status=403, json={"message": REFUSED})
    if way != "열린 창":
        desk.locator(".findRow").click()
    add()
    expect(desk.locator("#finder [role=status]")).to_contain_text("‘센서’ 사양을 2번 줄에 넣었습니다.")
    close()
    expect(desk.locator("#sheetForm footer [role=status]")).to_have_text("저장되지 않은 변경사항이 있습니다.")

    # 거절 후 추가한 수량에는 새 가격 번호를 주고, 앞서 저장한 줄은 기존 번호를 유지한다.
    desk.locator('.grid [data-r="1"][data-key=pcs]').click()
    desk.keyboard.type("250")
    desk.keyboard.press("Enter")
    with desk.expect_response("**/estimate-sheet") as retry:
        desk.locator("#sheetForm [type=submit]").click()
    assert retry.value.status == 200
    rows = retry.value.json()["rows"]
    assert len(rows) == 2 and rows[0]["price_id"] == price_id
    assert rows[1]["price_id"] != price_id
    assert db.execute("SELECT id,quantity FROM quote_price WHERE quote_id=2 ORDER BY position").fetchall() == [
        (price_id, 100), (rows[1]["price_id"], 250)]


def test_other_sheet_is_untouched(desk, db):
    """견적서를 저장하고 다른 견적서로 갔으면 그 견적서의 상태와 버튼, 안내를 바꾸지 않는다."""
    late = send(desk, SAVES["견적서 표"])
    desk.evaluate("location.hash='#quote/3'")
    expect(desk.locator("#app h2").first).to_contain_text("초안 #3")
    type_cell(desk, "둘째 모델")
    note = desk.locator("#completeNote").inner_text()
    desk.asked.clear()
    with reads(desk):
        late.continue_()
    expect(grid_cell(desk)).to_have_text("둘째 모델")
    expect(desk.locator("#estimateState em")).to_have_text("작성 중")
    expect(desk.locator("#completeNote")).to_have_text(note)
    expect(desk.locator("[data-act=complete]")).to_be_disabled()
    assert not desk.asked


def test_new_order_is_locked(desk, db):
    """새 발주를 올리는 동안에는 함께 보낸 고객사, 메모, 메일도 고칠 수 없다. 실패하면 다시 고칠 수 있다."""
    late = send(desk, SAVES["새 발주"])
    for part in ("#orderOwner", "#memo", "#related", "#orderForm"):
        assert desk.locator(part).evaluate("el=>el.inert")
    late.fulfill(status=400, json={"message": REFUSED})
    expect(desk.locator("#orderForm footer [role=status]")).to_have_text(REFUSED)
    desk.locator("#memoText").click()
    desk.keyboard.type("다시 적음")
    expect(desk.locator("#memoText")).to_have_value("다시 적음")
    expect(desk.locator("#orderForm [name=quantity]")).to_have_value("30")
    assert not desk.asked


def save_memo(page):  # noqa: F811
    page.locator("#memoText").fill("저장할 메모")
    page.locator("#memo button").click()


def bring_model(page, name):  # noqa: F811
    page.locator(".bring").click()
    page.locator(".waitingModels tbody tr", has_text=name).locator("input").check()
    page.locator("#finder .add").click()


def save_spec(page):  # noqa: F811
    if not page.locator(".specModels [data-line]").count():
        bring_model(page, "고칠 보드")
    page.locator(".save").click()


def save_new_spec(page):  # noqa: F811
    """새 사양서를 저장하고 그 뒤의 자료 읽기를 붙잡는다. 불러오기 창이 열리며 보낸 읽기는 먼저 끝낸다."""
    visit(page, "specs/new")
    with reads(page):
        bring_model(page, "고칠 보드")
    # 모델은 서버가 답한 뒤에 들어간다. 그 전에 저장하면 같은 모델을 또 불러오려 한다.
    expect(page.locator(".specModels [data-line]")).to_have_count(1)
    hold_reads(page)
    save_spec(page)


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_scan_right_after_saving(desk, db):
    """사양서를 저장한 직후 공정으로 가도 한 번만 그린다. 고른 공정과 친 번호, 초점이 남고 Enter 한 번에 한 번 기록한다."""
    save_new_spec(desk)
    move(desk, "process")
    finish(desk)
    assert desk.evaluate("window.drawn") == 1
    assert db.execute("SELECT number FROM spec_sheet").fetchone() == (None,)
    app.save_spec(db, dict(sheet=1, version=1, action="issue"))
    number, = db.execute("SELECT number FROM spec_sheet").fetchone()
    process, box = desk.locator(".scanPanel select"), desk.locator(".scanForm input")
    process.select_option("P1")
    expect(box).to_be_focused()
    desk.keyboard.type(number)
    expect(box).to_have_value(number)
    expect(box).to_be_focused()
    desk.keyboard.press("Enter")
    expect(desk.locator(".board li.latest a")).to_have_text(number)
    expect(process).to_have_value("P1")
    assert db.execute("SELECT process FROM process_scan").fetchall() == [("P1",)]
    assert desk.evaluate("window.drawn") == 1 and not desk.asked


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_new_sheet_right_after_saving(desk, db):
    """저장한 직후 새 사양서를 시작해도 한 번만 그려 넣은 모델이 남는다. 가는 주소가 마지막에 그린 주소와 같다."""
    save_new_spec(desk)
    move(desk, "specs/new")
    finish(desk)
    expect(desk.locator(".specModels [data-line]")).to_have_count(0)
    bring_model(desk, "다른 보드")
    expect(desk.locator(".specModels [data-line]")).to_have_count(1)
    assert desk.evaluate("window.drawn") == 1 and not desk.asked


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_there_and_back(desk):
    """다른 메뉴를 눌렀다가 바로 돌아와도 한 번만 그린다."""
    visit(desk, "process")
    hold_reads(desk)
    desk.evaluate("location.hash='customers'")
    move(desk, "process")
    finish(desk)
    expect(desk.locator(".scanForm input")).to_be_focused()
    assert desk.evaluate("window.drawn") == 1


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_saved_sheet_is_shown(desk, db):
    """저장한 뒤 그대로 있으면 저장한 사양서를 한 번 그린다."""
    save_new_spec(desk)
    finish(desk)
    assert db.execute("SELECT number FROM spec_sheet").fetchone() == (None,)
    expect(desk.locator("h1")).to_have_text("사양서 초안 #1")
    expect(desk).to_have_url(f"{desk.base}/#specs/1")
    assert desk.evaluate("window.drawn") == 1


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_searching_while_mail_is_reread(desk, db):
    """다른 탭의 알림으로 다시 읽는 동안 찾기 칸에 쳐서 주소만 바뀌어도 새 메일이 보이고, 치던 자리도 그대로다.

    서버가 아직 읽지 않은 메일을 찾아 주면 메일부터 새로 읽는다. 그동안은 앞의 목록이 남는다.
    """
    visit(desk, "mail")
    hold_reads(desk)
    db.execute("INSERT INTO mail(sender,title) VALUES ('담당자','새로 온 메일')")
    desk.evaluate("new BroadcastChannel('mail:'+new URL('./',location.href).pathname).postMessage('')")
    reading(desk)
    search, found = desk.locator(".search input"), desk.locator(".results .item")
    search.type("메일")
    reading(desk, 3)
    expect(desk.locator(".results[aria-busy=true] .item")).to_have_count(2)
    assert "?q=" in desk.url
    finish(desk, 3)
    expect(found).to_have_count(2)
    expect(search).to_have_value("메일")
    expect(search).to_be_focused()


@pytest.mark.parametrize("route,act,url,saved,prepare", [
    ("orders/2", edit_order, "order-models", "#orderForm footer [role=status]:text-is('저장했습니다.')", None),
    ("orders/new?customer=1", create_order, "orders", "#app h1:text-is('발주 상세')", None),
    ("quote/2", save_sheet, "estimate-sheet", "#sheetForm footer [role=status]:text-is('저장했습니다.')", None),
    ("quote/4", save_prices, "prices", "#pricing [role=status]:text-is('저장했습니다.')", kit_estimate),
    ("quote/1", save_memo, "quote-memo", "#memo [role=status]:text-is('업무 메모를 저장했습니다.')", None),
    ("orders/2", save_memo, "order-memo", "#memo [role=status]:text-is('업무 메모를 저장했습니다.')", None),
    ("specs/new", save_spec, "specs", "h1:has-text('사양서 초안 #')", None),
], ids=["발주", "새 발주", "견적서 표", "키트 단가", "요청 메모", "발주 메모", "사양서"])
def test_leaving_while_saving(desk, db, route, act, url, saved, prepare):
    """저장을 보낸 뒤 나가면 저장하는 중이라고 묻는다. 실패하면 다시 저장하지 않은 내용이고, 저장했으면 묻지 않는다."""
    if prepare:
        prepare(db)
    visit(desk, route)
    held = hold(desk, f"**/{url}")
    act(desk)
    wait_for(desk, held)
    desk.asked.clear()
    desk.refuse = True

    def go():
        with desk.expect_event("dialog"):
            desk.evaluate("location.hash='#customers'")
        expect(desk).to_have_url(f"{desk.base}/#{route}")

    go()
    assert desk.asked == [SAVING]
    failed = "#memo button:enabled" if url.endswith("memo") else None
    held[0].fulfill(status=400, json={"message": REFUSED})
    if failed:
        expect(desk.locator(failed)).to_be_visible()
        assert desk.asked == [SAVING, REFUSED]
    else:
        expect(desk.locator("#app [role=status]", has_text=REFUSED)).to_be_visible()
    desk.asked.clear()
    go()
    assert desk.asked == [UNSAVED]
    # 다시 저장하면 묻지 않고 나간다.
    desk.locator({"specs": ".save", "prices": "#pricing [type=submit]", "estimate-sheet": "#sheetForm [type=submit]"}.get(
        url, "#memo button" if failed else "#orderForm footer button")).click()
    expect(desk.locator(saved)).to_be_visible()
    desk.asked.clear()
    desk.evaluate("location.hash='#customers'")
    expect(desk.locator("#app h1")).to_contain_text("고객사")
    assert not desk.asked


@pytest.mark.parametrize("typed", ["저장하기 전의 메모", "보낸 뒤의 메모"])
def test_leaving_with_other_memo(desk, db, typed):
    """발주를 저장하는 중이어도 따로 적은 업무 메모가 있으면 저장하지 않은 내용이라고 묻는다."""
    visit(desk, "orders/2")
    held = hold(desk, "**/order-models")
    if typed == "저장하기 전의 메모":
        desk.locator("#memoText").fill(typed)
    edit_order(desk)
    wait_for(desk, held)
    if typed == "보낸 뒤의 메모":
        desk.locator("#memoText").fill(typed)
    desk.refuse = True
    with desk.expect_event("dialog"):
        desk.evaluate("location.hash='#customers'")
    assert desk.asked == [UNSAVED]
    held[0].continue_()
    expect(desk.locator("#orderForm footer [role=status]")).to_have_text("저장했습니다.")
    expect(desk.locator("#memoText")).to_have_value(typed)


def test_memo_sent_before_redraw(desk, db):
    """메모를 저장하는 동안 화면을 다시 그려도 저장하는 중으로 본다. 그 뒤에 더 적으면 저장하지 않은 내용이다."""
    visit(desk, "quote/1")
    memos, desk.refuse = hold(desk, "**/quote-memo"), False
    save_memo(desk)
    wait_for(desk, memos)
    desk.locator('[data-remove="2"]').click()
    expect(desk.locator("#products [role=status]")).to_have_text("아이템을 삭제했습니다.")
    desk.asked.clear()
    desk.refuse = True
    for text, question in (("저장할 메모", SAVING), ("더 적은 메모", UNSAVED)):
        desk.locator("#memoText").fill(text)
        with desk.expect_event("dialog"):
            desk.evaluate("location.hash='#customers'")
        expect(desk).to_have_url(f"{desk.base}/#quote/1")
        assert desk.asked.pop() == question
    memos[0].continue_()


def test_delete_cannot_be_dismissed(desk, db):
    """삭제를 보낸 뒤에는 [취소]와 Esc로 닫을 수 없다. 거절되거나 연결이 끊기면 닫고 알린다."""
    dialog = desk.locator("#deleteDialog")
    for answer in (lambda route: route.fulfill(status=409, json={"message": REFUSED}), lambda route: route.abort()):
        late = send(desk, SAVES["기록 삭제"])
        expect(dialog.locator("[role=status]")).to_have_text("삭제하는 중입니다.")
        for button in dialog.locator("button").all():
            expect(button).to_be_disabled()
        for _ in range(3):
            desk.keyboard.press("Escape")
        settle(desk)
        expect(dialog).to_be_visible()
        with desk.expect_event("dialog"):
            answer(late)
        expect(dialog).to_be_hidden()
        # 다음에 연 창은 다시 닫을 수 있다.
        desk.locator(".deleteRecord").click()
        expect(dialog.locator("[role=status]")).to_be_empty()
        desk.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        desk.unroute_all()
    assert desk.asked == [REFUSED, "삭제 결과를 확인하려면 새로고침해 주세요."]
    assert db.execute("SELECT count(*) FROM mail").fetchone() == (2,)


def test_delete_without_answer(desk, db):
    """삭제의 답이 끝내 오지 않으면 한도 뒤에 창을 닫고 확인하라고 알린다."""
    # 기다리는 한도를 바로 끝나게 바꾸고 화면이 정한 한도를 적어 둔다.
    desk.add_init_script("""AbortSignal.timeout=limit=>{
        const control=new AbortController()
        window.limit=limit
        window.expire=()=>control.abort()
        return control.signal
    }""")
    send(desk, SAVES["기록 삭제"])
    with desk.expect_event("dialog"):
        desk.evaluate("expire()")
    expect(desk.locator("#deleteDialog")).to_be_hidden()
    assert desk.asked == ["삭제 결과를 확인하려면 새로고침해 주세요."]
    assert desk.evaluate("limit") == 30000


def test_other_delete_dialog(desk, db):
    """삭제를 보내고 뒤로 가서 다른 기록의 삭제 창을 열었으면 늦은 답이 그 창을 닫지 않는다."""
    db.execute("INSERT INTO mail(title) VALUES ('다른 기록')")
    visit(desk, "mail/3")
    desk.evaluate("location.hash='#mail/2'")
    expect(desk.locator(".detail h2").first).to_contain_text("등록할 메일")
    held = hold(desk, "**/records/mail/2", "DELETE")
    delete(desk)
    wait_for(desk, held)
    desk.go_back()
    expect(desk.locator(".detail h2").first).to_contain_text("다른 기록")
    desk.locator(".deleteRecord").click()
    dialog = desk.locator("#deleteDialog")
    expect(dialog).to_contain_text("다른 기록")
    with reads(desk):
        held[0].continue_()
    expect(dialog).to_be_visible()
    expect(dialog.locator(".confirmDelete")).to_be_enabled()
    desk.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    assert desk.evaluate("location.hash") == "#mail/3"
    assert db.execute("SELECT id FROM mail ORDER BY id").fetchall() == [(1,), (3,)] and not desk.asked


@pytest.fixture
def letter(external, desk, web, db):  # noqa: F811
    """외부로 보낸 메일 하나. 다시 보내거나 원본을 이을 수 있다."""
    import mail_sync

    key = submit(web)

    def finish(state):
        with mail_sync.claim(*CHANNEL) as job:
            mail_sync.finish(key, 1, state)
        return job
    return finish


@pytest.mark.parametrize("act", ["다시 발송", "원본 연결"])
@pytest.mark.parametrize("answer", ["저장", "거절"])
def test_mail_actions(letter, desk, db, act, answer):
    """외부 메일의 다시 발송과 원본 연결도 떠난 화면을 건드리지 않고, 실패하면 알린다."""
    import mail_sync

    if act == "다시 발송":
        letter("failed")
        visit(desk, "sent")
    else:
        mid = mail_sync.register(db, **dict(sent_letter(letter("unknown")), original_id=None))
        visit(desk, f"sent/{mid}")
        desk.get_by_label("발송 요청 선택").select_option(index=1)
        expect(desk.get_by_role("button", name="원본 연결")).to_be_enabled()
    held = hold(desk, "**/messages/staff")
    desk.get_by_role("button", name=act).click()
    wait_for(desk, held)
    memo = leave(desk)
    if answer == "저장":
        with reads(desk):
            held[0].continue_()
    else:
        with desk.expect_event("dialog"):
            held[0].fulfill(status=409, json={"message": REFUSED})
    kept(desk, memo)
    assert desk.asked == ([] if answer == "저장" else [REFUSED])
    row = db.execute("SELECT state,mid FROM mail_dispatch").fetchone()
    if answer == "거절":
        assert row == ("failed" if act == "다시 발송" else "unknown", None)
    else:
        assert row[0] == "pending" if act == "다시 발송" else row[1]


def test_mail_failure_after_leaving(external, desk, db):  # noqa: F811
    """보내지 못한 메일은 작성 화면을 떠났어도 알린다."""
    visit(desk, "write", ".draft")
    for name, value in (("to", "buyer@example.test"), ("title", "합성 발신"), ("body", "확인")):
        desk.locator(f".draft [name={name}]").fill(value)
    held = hold(desk, "**/messages/staff")
    desk.locator(".draft button").click()
    wait_for(desk, held)
    memo = leave(desk)
    with desk.expect_event("dialog"):
        held[0].fulfill(status=503, json={"message": REFUSED})
    kept(desk, memo)
    assert desk.asked == [REFUSED]
