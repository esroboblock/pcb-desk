"""이미 열린 화면에서 서비스가 멈췄을 때의 안내. 저장이 503이면 입력 오류와 구분하고, 저장은 됐는데 다시 읽지 못했으면 저장된 것을 알린다."""
import pytest

expect = pytest.importorskip("playwright.sync_api").expect

from test_estimate import change, finish_reanalysis, row, save as save_rows  # noqa: E402
from test_late_reply import REFUSED, SAVES, Save, desk, page, send, settle, type_cell, visit  # noqa: E402,F401
from test_product_dialog import give_reason  # noqa: E402

pytestmark = pytest.mark.browser

STOPPED = "서비스가 일시 중단되었습니다. 복구된 뒤 처리 결과를 확인하고 다시 시도해 주세요."
UNREAD = "저장했습니다. 최신 내용을 불러오지 못했으니 새로고침해 확인해 주세요."
ANSWERS = {"글": dict(status=503, content_type="text/plain", body="service unavailable"), "빈 답": dict(status=503, body="")}


def menu(button, name):
    """상태 메뉴에서 고르고, 사유를 물으면 적는다."""
    def act(desk):  # noqa: F811
        desk.locator(button).click()
        desk.get_by_role("menuitem", name=name, exact=True).click()
        if desk.locator("#cancelDialog").is_visible():
            give_reason(desk)
    return act


def contact(db):
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,'김담당','kim@example.com')")


def sent_estimate(*later):
    def prepare(db):
        save_rows(db, [row(model="보드", pcs=100, price=1000)], eid=2)
        finish_reanalysis(db, 2)
        for action in ("complete", "send", *later):
            change(db, action, 2)
    return prepare


def undo(desk):  # noqa: F811
    desk.locator("[data-unsend]").click()
    give_reason(desk)


CHANGES = {
    "견적서 취소": Save("estimates", menu('[data-estimate="2"]', "취소"), "estimate-status", "SELECT canceled FROM estimate WHERE id=2", "", "", ""),
    "견적요청 취소": Save("quote/1", menu("[data-state]", "취소"), "quote-status", "SELECT canceled FROM quote WHERE id=1", "", "", ""),
    "발신 되돌리기": Save("quote/2", undo, "estimate-status", "SELECT count(*)=1 FROM estimate_unsend", "", "", "", prepare=sent_estimate()),
    "적는 중 되돌리기": Save("quote/2", undo, "estimate-status", "SELECT count(*)=1 FROM estimate_unsend", "", "", "", prepare=sent_estimate("revise")),
    "모델 투입": Save("orders/2", menu('[data-model="2"]', "투입"), "order-status", "SELECT status='투입' FROM order_model WHERE id=2", "", "", ""),
    "모델 취소": Save("orders/2", menu('[data-model="2"]', "취소"), "order-status", "SELECT status='취소' FROM order_model WHERE id=2", "", "", ""),
    "발주 담당자": Save("orders/2", lambda desk: desk.locator(".contactPick select").select_option(label="김담당 · kim@example.com"), "order-contacts",
                    "SELECT contact_id IS NOT NULL FROM sales_order WHERE id=2", "", "", "", prepare=contact),
}


def watch(desk, save):  # noqa: F811
    """화면에서 보낸 이 저장과 누른 자리를 모은다."""
    sent = []
    desk.on("request", lambda request: request.method == save.method and request.url.endswith(f"/{save.url}") and sent.append(request.url))
    desk.evaluate("addEventListener('click',event=>{window.pressed=event.target.closest('button')},true)")
    return sent


def told(desk, words):  # noqa: F811
    """알림창이나 화면의 안내 칸에 이 글이 뜰 때까지 기다린다. 안내 칸이 없어지지 않는 곳에 있는지도 본다."""
    for _ in range(500):
        if words in desk.asked or words in desk.locator("[role=status]:visible").all_inner_texts():
            return
        desk.wait_for_timeout(10)
    raise AssertionError((words, desk.asked, desk.locator("[role=status]:visible").all_inner_texts()))


def typed(desk):  # noqa: F811
    """화면과 창에 적은 값 모두."""
    return desk.evaluate("""() => [...document.querySelectorAll('#app :is(input,select,textarea), dialog[open] :is(input,select,textarea)')]
      .map(el => [el.name || el.id || el.dataset.draft || '', el.type === 'checkbox' ? el.checked : el.value]).concat([...document.querySelectorAll('.grid [data-key]')].map(el => el.textContent))""")


@pytest.mark.parametrize("answer", ANSWERS)
@pytest.mark.parametrize("name", SAVES)
def test_stopped(desk, db, name, answer):  # noqa: F811
    """저장이 까닭 없는 503이면 입력이 틀렸다고 하지 않는다. 적은 값을 두고 다시 보내지 않으며, 복구된 뒤 다시 누르면 저장된다."""
    save = SAVES[name]
    save.prepare(db)
    visit(desk, save.route)
    sent, before = watch(desk, save), []
    desk.route(f"**/{save.url}", lambda route: (before.append(typed(desk)) or route.fulfill(**ANSWERS[answer])) if route.request.method == save.method else route.fallback())
    save.act(desk)
    told(desk, STOPPED)
    settle(desk)
    assert len(sent) == len(before) == 1 and not db.execute(save.done).fetchone()[0]
    if save.method == "POST":
        assert typed(desk) == before[0]
    desk.unroute_all()
    if save.method == "DELETE":
        save.act(desk)
    else:
        press(desk)
    expect(desk).to_have_url(f"{desk.base}/{save.after}")
    expect(desk.locator(save.shown).first).to_contain_text(save.text)
    assert db.execute(save.done).fetchone()[0] and len(sent) == 2


def press(desk):  # noqa: F811
    """앞에서 누른 단추를 사람이 누르듯 다시 누른다. 가려지거나 잠겼으면 아무 일도 없다."""
    box = desk.evaluate_handle("window.pressed").as_element().bounding_box()
    if box:
        desk.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def retype(desk):  # noqa: F811
    """키트명을 한 글자 적었다 지우고 다시 저장한다."""
    name = desk.locator("#kitForm [name=name]")
    name.press("End")
    name.press("a")
    name.press("Backspace")
    desk.locator("#kitForm [type=submit]").click(force=True)


def rechoose(desk):  # noqa: F811
    """고른 모델을 풀었다가 다시 골라 견적서를 만든다."""
    box = desk.locator("#list .pick input[value]:checked")
    box.click()
    desk.locator(f"#list .pick input[value='{desk.locator('#list tr', has_text='고칠 보드').get_attribute('data-id')}']").click()
    desk.locator("#quoteModels").click(force=True)


# 단추를 다시 계산하는 화면에서 이어서 하는 일
GOING_ON = {"새 키트": retype, "모델로 견적서": rechoose}


@pytest.mark.parametrize("name", GOING_ON)
def test_locked_while_waiting(desk, db, name):  # noqa: F811
    """답을 기다리는 동안 값을 고치거나 다시 골라도 또 보내지 않는다. 거절되면 다시 보낼 수 있다."""
    save = SAVES[name]
    sent = []
    desk.on("request", lambda request: request.method == "POST" and request.url.endswith(f"/{save.url}") and sent.append(request.url))
    late = send(desk, save)
    GOING_ON[name](desk)
    settle(desk)
    assert len(sent) == 1
    late.fulfill(status=400, json={"message": REFUSED})
    told(desk, REFUSED)
    GOING_ON[name](desk)
    expect(desk).to_have_url(f"{desk.base}/{save.after}")
    assert len(sent) == 2 and db.execute(save.done).fetchone()[0]


def test_contact_is_added_once(desk, db):  # noqa: F811
    """주소가 없는 담당자는 서버가 같은 사람인지 모른다. 추가는 됐고 다시 읽지 못했으면 다시 눌러도 하나다."""
    visit(desk, "customers/1")
    desk.locator("#newContact").click()
    dialog = desk.locator("#customerDialog")
    dialog.locator("[name=name]").fill("김담당")
    desk.route("**/products", lambda route: route.fulfill(**ANSWERS["글"]))
    dialog.locator("[type=submit]").click()
    told(desk, UNREAD)
    desk.unroute_all()
    expect(dialog.locator("[type=submit]")).to_be_disabled()
    dialog.locator("[name=name]").press("Enter")
    settle(desk)
    assert db.execute("SELECT name FROM customer_contact").fetchall() == [("김담당",)]


def test_copy_stays_locked(desk, db):  # noqa: F811
    """복사했는데 열지 못해 잠긴 단추는 이어서 저장하고 완료하다 거절돼도 다시 켜지지 않는다."""
    save_rows(db, [row(model="보드", pcs=100, price=1000)], eid=2)
    finish_reanalysis(db, 2)
    visit(desk, "quote/2")
    desk.route("**/products", lambda route: route.fulfill(**ANSWERS["글"]))
    copy = desk.locator("[data-act=copy]")
    copy.click()
    expect(copy).to_be_disabled()
    told(desk, "견적서를 만들었습니다. 견적서 목록을 새로고침해 확인해 주세요.")
    desk.unroute_all()
    desk.route("**/estimate-sheet", lambda route: route.fulfill(status=400, json={"message": REFUSED}))
    type_cell(desk, "바꾼 보드")
    desk.locator("[data-act=complete]").click()
    told(desk, REFUSED)
    expect(desk.locator("[data-act=complete]")).to_be_enabled()
    expect(copy).to_be_disabled()


@pytest.mark.parametrize("name", SAVES)
def test_saved_but_unread(desk, db, name):  # noqa: F811
    """저장은 됐고 자료를 다시 읽지 못했으면 저장된 것을 알린다. 새로 만든 것은 다시 눌러도 하나이고, 복구된 뒤 새로고침하면 보인다."""
    save = SAVES[name]
    save.prepare(db)
    visit(desk, save.route)
    sent = watch(desk, save)
    # 새 발주는 올리기 전에도 자료를 읽으므로 저장을 보낸 뒤의 읽기만 막는다.
    desk.route("**/products", lambda route: route.fulfill(**ANSWERS["글"]) if route.request.method == "GET" and sent else route.fallback())
    save.act(desk)
    made = {"요청 등록": "견적요청을 등록했습니다. 제품 분석", "제품 등록": "제품을 등록했습니다. 제품", "새 키트": "키트를 만들었습니다. 키트", "새 발주": "발주를 올렸습니다. 수주"}
    if name == "견적서 생성":
        told(desk, "견적의뢰를 저장했습니다. 새로고침해 확인해 주세요.")
    elif name in ("견적서 표", "기록 삭제"):
        told(desk, "저장했습니다." if name == "견적서 표" else "삭제했습니다. 새로고침해 목록을 확인해 주세요.")
    elif name == "요청 등록":
        told(desk, "견적요청 초안 #2를 등록했습니다.")
    elif save.made and name != "품목 등록":
        told(desk, made.get(name, "견적서를 만들었습니다. 견적서") + " 목록을 새로고침해 확인해 주세요.")
    else:
        told(desk, UNREAD)
    settle(desk)
    assert len(sent) == 1 and db.execute(save.done).fetchone()[0]
    if save.made and name != "요청 등록":
        press(desk)
        settle(desk)
        assert len(sent) == 1
    if name == "새 발주":
        expect(desk.locator("#orderForm footer button")).to_be_disabled()
    desk.unroute_all()
    # 복구된 뒤 새로고침하지 않고 이어서 해도 하나다.
    if name in GOING_ON:
        GOING_ON[name](desk)
        settle(desk)
        assert len(sent) == 1
    desk.reload()
    expect(desk.locator("#app h1, .mailbar").first).to_be_visible()
    if save.after.startswith("#") and not save.made:
        visit(desk, save.route if name != "기록 삭제" else "mail")
    assert db.execute(save.done).fetchone()[0]


@pytest.mark.parametrize("answer", ["까닭 있는 503", "409"])
@pytest.mark.parametrize("name", ["견적서 생성", "분석 완료", "견적서 취소", "키트 고치기", "제품 사양"])
def test_reason_is_kept(desk, db, name, answer):  # noqa: F811
    """서버가 까닭을 적어 거절했으면 자료를 다시 읽지 못해도 그 까닭을 그대로 보인다."""
    save = CHANGES.get(name) or SAVES[name]
    save.prepare(db)
    visit(desk, save.route)
    sent = watch(desk, save)
    desk.route("**/products", lambda route: route.fulfill(**ANSWERS["글"]) if route.request.method == "GET" else route.fallback())
    desk.route(f"**/{save.url}", lambda route: route.fulfill(status=409 if answer == "409" else 503, json={"message": REFUSED}))
    save.act(desk)
    told(desk, REFUSED)
    settle(desk)
    assert len(sent) == 1 and not {STOPPED, UNREAD, "새로고침해 견적서 상태를 확인해 주세요."} & {*desk.asked}


@pytest.mark.parametrize("name", CHANGES)
def test_other_changes(desk, db, name):  # noqa: F811
    """상태와 담당자를 바꾸는 것도 같다. 까닭 없는 503이면 결과를 모른다고 하고, 바꾼 뒤 다시 읽지 못했으면 저장됐다고 한다."""
    save = CHANGES[name]
    save.prepare(db)
    for answer in ANSWERS.values():
        visit(desk, save.route)
        sent = watch(desk, save)
        desk.asked.clear()
        desk.route(f"**/{save.url}", lambda route: route.fulfill(**answer))  # noqa: B023
        save.act(desk)
        told(desk, STOPPED)
        assert len(sent) == 1 and not db.execute(save.done).fetchone()[0]
        desk.unroute_all()
    visit(desk, save.route)
    desk.asked.clear()
    desk.route("**/products", lambda route: route.fulfill(**ANSWERS["글"]))
    save.act(desk)
    told(desk, UNREAD)
    assert db.execute(save.done).fetchone()[0]


def test_stored_but_not_completed(desk, db):  # noqa: F811
    """[저장하고 완료]에서 저장은 되고 완료의 답이 503이면 저장한 것만 알리고, 완료하지 못했다고 단정하지 않는다."""
    save_rows(db, [row(model="보드", pcs=100, kit=10, price=1000)], eid=2)
    finish_reanalysis(db, 2)
    price_id, = db.execute("SELECT id FROM quote_price WHERE quote_id=2").fetchone()
    visit(desk, "quote/2")
    type_cell(desk, "1200", "price")
    desk.route("**/estimate-status", lambda route: route.fulfill(**ANSWERS["글"]))
    with desk.expect_response("**/estimate-sheet") as saved:
        desk.locator("[data-act=complete]").click()
    assert saved.value.request.post_data_json["return_rows"] is True
    assert saved.value.status == 200
    assert saved.value.json()["rows"][0]["price_id"] == price_id
    told(desk, "저장했습니다. " + STOPPED)
    assert db.execute("SELECT sheet#>>'{rows,0,cells,price}' FROM estimate WHERE id=2").fetchone() == ("1200",)
    assert not db.execute("SELECT 1 FROM estimate_revision").fetchone()
