"""받은 메일 하나가 견적요청, 견적서, 발주, 사양서를 거쳐 공정까지 가는 흐름. 화면에서만 누르고 적으며 앞의 내용이 다음 문서에 그대로 이어지는지 본다."""
from datetime import datetime, timezone

import pytest

import mail_sync
from backend.processes import service as processes

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import type_cell  # noqa: E402
from test_product_dialog import page  # noqa: E402,F401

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
    page.locator('#app a[href="#quotes/2"]').click()
    expect(page).to_have_url(f"{web}/#quotes/2")
    page.locator("#products .newProduct").click()
    dialog = page.locator("#productDialog")
    for name, value in dict(name="흐름 보드", material="FR-4", layers="4", thickness="1.6", width="50", height="40").items():
        dialog.locator(f"[name={name}]").fill(value)
    dialog.locator("[name=array_none]").check()
    dialog.locator("[type=submit]").click()
    expect(dialog).to_be_hidden()

    # 견적요청 → 견적서
    page.locator("#issue").click()
    expect(page).to_have_url(f"{web}/#estimates/1")
    expect(page.locator(".grid [data-key=model]").first).to_have_text("흐름 보드")
    for key, value in (("pcs", "100"), ("price", "1500")):
        type_cell(page, value, key)
    page.locator("#sheetForm [type=submit]").click()
    expect(page.locator("#sheetForm footer [role=status]")).to_have_text("저장했습니다.")
    page.locator("[data-act=complete]").click()
    expect(page.locator("#estimateState em")).to_have_text("완료")

    # 견적서 → 발주
    page.locator('.linkedOrders a[href="#orders/new?estimate=1"]').click()
    expect(page.locator("#orderForm [name=quantity]")).to_have_value("100")
    page.locator("#orderForm [name=due_date]").fill("2027-02-10")
    page.locator("#orderForm footer button").click()
    expect(page).to_have_url(f"{web}/#orders/1")
    expect(page.locator("#orderForm .state em")).to_have_text("대기")

    # 발주 → 사양서
    page.locator("#specNav").click()
    page.locator(".bring").click()
    page.locator(".waitingModels tbody tr", has_text="흐름 보드").locator("input").check()
    page.locator("#finder .add").click()
    page.locator(".save").click()
    # 저장한 사양서를 그릴 때까지 기다린다. 다시 읽는 중에 떠나면 공정 화면이 두 번 그려져 그사이 친 번호가 사라진다.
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
    expect(page.locator(".linkedEstimates a")).to_have_count(0)
    expect(page.locator('#app a[href="#quotes/2"]')).to_be_visible()
    spec, quantity, due, status, estimate, sheet, customer = db.execute(
        """SELECT m.spec,m.quantity,m.due_date::text,m.status,m.estimate_id,sheet_id,o.customer_id
           FROM order_model m JOIN sales_order o ON o.id=m.order_id""").fetchone()
    assert {key: spec[key] for key in ("name", "material", "layers")} == {"name": "흐름 보드", "material": "FR-4", "layers": 4}
    assert (quantity, due, status, estimate, sheet, customer) == (100, "2027-02-10", "투입", 1, 1, 1)
    assert db.execute("SELECT quote_id FROM estimate").fetchone() == (2,)
    assert db.execute("SELECT area,action FROM business_history ORDER BY id").fetchall() == [
        (area, action) for area, names in [
            ("mail", "collect"), ("quotes", "receive"), ("products", "create"), ("quotes", "item_add"), ("estimates", "create sheet complete"),
            ("orders", "create model_add"), ("specifications", "create"), ("orders", "model_release"), ("processes", "enter"),
        ] for action in names.split()]
    assert not errors and asked == ['완료하면 지금 저장된 내용이 리비전 1로 남고 고칠 수 없습니다. 완료할까요?']
