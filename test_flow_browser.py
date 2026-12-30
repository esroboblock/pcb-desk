"""받은 메일 하나가 견적요청, 견적서, 발주, 사양서를 거쳐 공정까지 가는 흐름. 화면에서만 누르고 적으며 앞의 내용이 다음 문서에 그대로 이어지는지 본다."""
from datetime import datetime, timezone

import pytest

import mail_sync
from backend.processes import service as processes

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import type_cell  # noqa: E402
from test_product_dialog import page, review_items  # noqa: E402,F401

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_from_mail_to_process(page, web, db):  # noqa: F811
    errors, asked = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.accept()))
    page.set_default_timeout(8000)
    now = datetime.now(timezone.utc)
    with db.transaction():
        mid = mail_sync.register(db, source="sample", account="sales", folder="Inbox", uid="flow", sent=False, sender="문의자",
                                 sender_address="buyer@example.test", recipients=["sales@example.test"], title="흐름 보드 견적",
                                 body="100개 부탁드립니다.", sent_at=now, received_at=now, files=[("도면.txt", b"drawing")])

    # 메일 → 견적요청
    page.goto("about:blank")
    page.goto(f"{web}/#mail/{mid}")
    page.locator("#customer").select_option(label="테스트 전자")
    page.locator("#register").click()
    page.locator('#app a[href="#quote/2"]').click()
    expect(page).to_have_url(f"{web}/#quote/2")
    page.locator("#products .newProduct").click()
    dialog = page.locator("#productDialog")
    for name, value in dict(name="흐름 보드", material="FR-4", layers="4", thickness="1.6", width="50", height="40").items():
        dialog.locator(f"[name={name}]").fill(value)
    dialog.locator("[name=array_none]").check()
    dialog.locator("[type=submit]").click()
    expect(dialog.locator("form [role=status]")).to_have_text("등록되었습니다.")
    dialog.get_by_role("button", name="취소").click()

    # 견적요청 → 견적서
    review_items(page)
    page.locator("#issue").click()
    expect(page).to_have_url(f"{web}/#quote/2")
    expect(page.locator("#estimateState")).to_contain_text("견적 대기")
    page.locator("[data-act=start]").click()
    expect(page.locator("#estimateState")).to_contain_text("작성 중")
    expect(page.locator(".grid [data-key=model]").first).to_have_text("흐름 보드")
    for key, value in (("pcs", "100"), ("price", "1500")):
        type_cell(page, value, key)
    page.locator("#sheetForm [type=submit]").click()
    expect(page.locator("#sheetForm footer [role=status]")).to_have_text("저장했습니다.")
    page.locator("[data-act=complete]").click()
    expect(page.locator("#estimateState em")).to_have_text("발행 완료")

    # 견적서 → 발주
    page.locator('.linkedOrders a[href="#orders/new?quote=2"]').click()
    expect(page.locator("#orderForm [name=quantity]")).to_have_value("100")
    page.locator("#orderForm [name=due_date]").fill("2027-02-10")
    page.locator("#orderForm footer button").click()
    expect(page).to_have_url(f"{web}/#orders/1")
    expect(page.locator("#orderForm .state em")).to_have_text("대기")

    # 발주 → 사양서
    page.locator("#specNav").click()
    page.locator("#newSpec").click()
    page.locator(".bring").click()
    page.locator(".waitingModels tbody tr", has_text="흐름 보드").locator("input").check()
    page.locator("#finder .add").click()
    page.locator(".save").click()
    # 저장한 사양서를 그릴 때까지 기다린다. 다시 읽는 중에 떠나면 공정 화면이 두 번 그려져 그사이 친 번호가 사라진다.
    expect(page.locator("h1")).to_contain_text("초안 #")
    page.get_by_text("발행 · 투입", exact=True).click()
    expect(page.locator("h1")).to_contain_text("사양서 W-")
    expect(page).to_have_url(f"{web}/#specs/1")

    # 사양서 → 공정
    number, = db.execute("SELECT number FROM spec_sheet").fetchone()
    page.locator("#processNav").click()
    first = next(iter(processes.PROCESSES))
    page.locator(".scanPanel select").select_option(first)
    page.keyboard.type(number)
    page.keyboard.press("Enter")
    expect(page.locator(f'.board [data-process="{first}"] li.latest a')).to_have_text(number)
    expect(page.locator(".foundSheet .specPaper")).to_contain_text("흐름 보드")

    # 처음 적은 사양과 수량이 끝까지 같은 문서로 이어졌다.
    page.goto(f"{web}/#mail/{mid}")
    expect(page.locator('.linkedWork a[href="#quote/2"]')).to_be_visible()
    spec, quantity, due, status, estimate, sheet, customer = db.execute(
        """SELECT m.spec,m.quantity,m.due_date::text,m.status,m.estimate_id,sheet_id,o.customer_id
           FROM order_model m JOIN sales_order o ON o.id=m.order_id""").fetchone()
    assert {key: spec[key] for key in ("name", "material", "layers")} == {"name": "흐름 보드", "material": "FR-4", "layers": 4}
    assert (quantity, due, status, estimate, sheet, customer) == (100, "2027-02-10", "투입", 2, 1, 1)
    assert db.execute("SELECT quote_id FROM estimate").fetchone() == (2,)
    assert db.execute("SELECT area,action FROM business_history ORDER BY id").fetchall() == [
        (area, action) for area, names in [
            ("mail", "collect"), ("quotes", "receive"), ("customers", "contact_add"), ("products", "create"), ("quotes", "item_add item_review"), ("estimates", "create"), ("quotes", "handoff"), ("estimates", "start sheet complete"),
            ("orders", "create model_add"), ("specifications", "create"), ("orders", "model_release"), ("specifications", "issue"), ("processes", "enter"),
        ] for action in names.split()]
    assert not errors and asked == ['발행하면 이 내용이 R1로 남고 고칠 수 없습니다. 발행할까요?', "발행하고 모델을 투입할까요?"]


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_from_order_mail_to_spec_sheet(page, web, db):  # noqa: F811
    """받은 발주 메일의 신규 모델이 제품 분석을 거쳐 견적서와 사양서에 들어가는 흐름."""
    errors, asked = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.accept()))
    page.set_default_timeout(8000)
    mid, = db.execute("INSERT INTO mail(sender,title,body) VALUES ('발주자','흐름 보드 발주','300개 부탁드립니다.') RETURNING id").fetchone()

    # 메일 → 발주. 신규는 이름과 수량만 적는다.
    page.goto("about:blank")
    page.goto(f"{web}/#mail/{mid}")
    page.locator("#customer").select_option(label="테스트 전자")
    page.locator("#receive").click()
    page.locator("#orderForm .newProduct").click()
    dialog = page.locator("#productDialog")
    dialog.locator("[name=name]").fill("흐름 보드")
    dialog.locator("[type=submit]").click()
    page.locator("#orderForm [name=quantity]").fill("300")
    page.locator("#orderForm footer button").click()
    expect(page).to_have_url(f"{web}/#orders/1")
    expect(page.locator("#orderForm .state em")).to_have_text("분석")
    expect(page.locator("#quoteOrder")).to_be_disabled()

    # 발주 → 제품 분석. 처음 값을 확인하고 빠진 사양을 적어 마친다.
    page.locator('#products a[href="#quotes/o1"]').click()
    page.locator('[data-open="1"]').click()
    for name, value in dict(layers="4", cu_outer="1", width="50", height="40").items():
        dialog.locator(f"[name={name}]").fill(value)
    dialog.locator("[type=submit]").click()
    expect(page.locator("#products [role=status]")).to_have_text("제품을 저장했습니다.")
    page.locator('[data-finish="1"]').click()
    expect(page.locator("#products tbody em")).to_have_text("대기")

    # 제품 분석 → 견적서. 만들어도 모델의 상태는 그대로다.
    page.locator("#quoteOrder").click()
    expect(page).to_have_url(f"{web}/#quote/2")
    expect(page.locator(".grid [data-key=model]").first).to_have_text("흐름 보드")
    type_cell(page, "1500", "price")
    page.locator("#sheetForm [type=submit]").click()
    expect(page.locator("#sheetForm footer [role=status]")).to_have_text("저장했습니다.")
    page.locator("[data-act=complete]").click()
    expect(page.locator("#estimateState em")).to_have_text("발행 완료")
    page.goto(f"{web}/#mail/{mid}")
    expect(page.locator('.linkedWork a[href^="#quote/"]')).to_have_attribute("href", "#quote/2")

    # 발주 → 사양서
    page.locator("#specNav").click()
    page.locator("#newSpec").click()
    page.locator(".bring").click()
    page.locator(".waitingModels tbody tr", has_text="흐름 보드").locator("input").check()
    page.locator("#finder .add").click()
    page.locator(".save").click()
    expect(page.locator("h1")).to_contain_text("초안 #")
    page.get_by_text("발행 · 투입", exact=True).click()
    expect(page.locator("h1")).to_contain_text("사양서 W-")
    spec, *rest = db.execute("SELECT spec,quantity,type,status,analysis,sheet_id FROM order_model").fetchone()
    assert {key: spec[key] for key in ("name", "material", "layers", "thickness", "cu_outer", "width")} == {
        "name": "흐름 보드", "material": "FR-4", "layers": 4, "thickness": 1.6, "cu_outer": "1", "width": 50}
    assert rest == [300, "신규", "투입", "완료", 1]
    assert [action for action, in db.execute("SELECT action FROM business_history WHERE target_kind='sales_order' ORDER BY id")] == [
        "create", "mail_link", "model_add", "model_edit", "model_analyze", "model_release"]
    assert not errors and len(asked) == 2 and asked[0].startswith("발행하면")
