"""사양 탭 화면 검사. 수주 대기 모델을 찾고 걸러 사양서 양식에 넣는다."""

import pytest

import app

expect = pytest.importorskip("playwright.sync_api").expect

from test_product_dialog import page  # noqa: E402,F401

SPEC = {"material": "FR-4", "layers": 4, "thickness": 1.6, "cu_inner": "1", "cu_outer": "1", "psr_top": "GREEN", "psr_bottom": "GREEN",
        "silk_top": "WHITE", "silk_bottom": "WHITE", "finish": "금도금", "array_cols": 3, "array_rows": 2}
UNKNOWN = {"array_cols": None, "array_rows": None}


def order(db, customer, *models):
    """(제품명, 수량, 납기, 다른 사양)으로 대기 모델을 올린다."""
    with db.transaction():
        return app.create_order(db, {"customer": customer, "memo": "", "mails": [], "models": [
            {"id": None, "product": None, "type": "신규", "spec": {**SPEC, "name": name, **spec}, "quantity": quantity, "due_date": due, "changed": False}
            for name, quantity, due, spec in models]})


@pytest.fixture
def sheet(page, web, db):  # noqa: F811
    order(db, 1, ("제어 보드", 100, "2027-02-10", {}), ("전원 보드", 61, None, {**UNKNOWN, "array_none": True, "finish": "무연납"}),
          ("<b>긴</b> 14층", 9, "2027-03-01", {"layers": 14, "thickness": 11.6, "psr_top": "green", "psr_bottom": "green"}))
    order(db, 2, ("센서 보드", 1000, "2027-01-20", {**UNKNOWN, "layers": 2, "thickness": 1, "material": None}),
          ("투입한 보드", 5, "2027-01-01", {}), ("취소한 보드", 5, "2027-01-01", {}))
    db.execute("UPDATE order_model SET status='투입' WHERE spec->>'name'='투입한 보드'")
    db.execute("UPDATE order_model SET status='취소',cancel_reason='중복' WHERE spec->>'name'='취소한 보드'")
    db.execute("""UPDATE order_model SET spec=spec||'{"thickness":"1.60","cu_outer":"1 "}' WHERE spec->>'name'='전원 보드'""")
    # 이전 발주에서 옮긴 모델은 수량이 없을 수 있다.
    db.execute("UPDATE order_model SET quantity=NULL WHERE spec->>'layers'='14'")
    page.goto("about:blank")
    page.goto(f"{web}/#specs")
    page.locator(".bring").click()
    return page


def names(page):  # noqa: F811
    return page.locator(".waitingModels tbody b").all_inner_texts()


def choices(page, key):  # noqa: F811
    return page.locator(f".waitingModels [name={key}] option").all_inner_texts()


def field(page, key, line=None):  # noqa: F811
    return page.locator(f'.specHead [data-key="{key}"]' if line is None else f'.specModels [data-line="{line}"] [data-key="{key}"]')


def pick(page, *models):  # noqa: F811
    for name in models:
        page.locator(".waitingModels tbody tr", has_text=name).locator("input").check()
    page.locator("#finder .add").click()


def test_menu(page, web):  # noqa: F811
    links = page.locator("nav a").all_inner_texts()
    assert [text.split()[0] for text in links[-5:]] == ["견적서", "수주", "사양", "고객사", "제품"]
    page.goto(f"{web}/#kits")
    expect(page.locator("h1")).to_contain_text("키트")


def test_find_and_filter(sheet):
    words = sheet.locator("#finder [name=words]")
    # 납기가 이른 순이고 미정은 뒤에 둔다. 투입하거나 취소한 모델은 없다.
    assert names(sheet) == ["센서 보드", "제어 보드", "<b>긴</b> 14층", "전원 보드"]
    for text, found in (("4층", ["제어 보드", "<b>긴</b> 14층", "전원 보드"]), ("4층 1.6", ["제어 보드", "전원 보드"]), ("1.6 금도금", ["제어 보드"]),
                        ("보드 so-", ["센서 보드", "제어 보드", "전원 보드"]), ("다른 고객", ["센서 보드"]), ("없는말", [])):
        words.fill(text)
        assert names(sheet) == found, text
    expect(sheet.locator(".waitingModels tbody")).to_have_text("조건에 맞는 모델이 없습니다.")
    words.fill("")
    # 1.6과 1.60, 대소문자만 다른 값은 하나로 세고 크기 순으로 보인다. 2층 이하는 내층이 없다.
    assert choices(sheet, "thickness") == ["전체", "1 mm (1)", "1.6 mm (2)", "11.6 mm (1)"]
    assert choices(sheet, "cu_outer") == ["전체", "1oz (4)"]
    assert choices(sheet, "cu_inner") == ["전체", "1oz (3)", "없음 (1)"]
    assert choices(sheet, "psr") == ["전체", "GREEN (4)"]
    assert choices(sheet, "material") == ["전체", "FR-4 (3)", "미입력 (1)"]
    # 칸마다 다른 칸의 필터에 맞는 값만 남는다.
    sheet.locator("[name=thickness]").select_option("1.6 mm (2)")
    assert names(sheet) == ["제어 보드", "전원 보드"]
    expect(sheet.locator("[name=thickness]")).to_be_focused()
    assert choices(sheet, "layers") == ["전체", "4층 (2)"]
    assert choices(sheet, "finish") == ["전체", "금도금 (1)", "무연납 (1)"]
    assert len(choices(sheet, "thickness")) == 4
    sheet.locator("[name=finish]").select_option("무연납 (1)")
    assert names(sheet) == ["전원 보드"]
    words.fill("센서")
    assert names(sheet) == []
    assert "무연납 (0)" in choices(sheet, "finish")
    words.fill("")
    sheet.locator(".clear").click()
    assert len(names(sheet)) == 4
    expect(sheet.locator(".clear")).to_be_disabled()
    sheet.locator("[name=material]").select_option("미입력 (1)")
    assert names(sheet) == ["센서 보드"]


def test_same_specs_and_hidden_choice(sheet):
    same, add = sheet.locator(".same"), sheet.locator("#finder .add")
    expect(same).to_be_disabled()
    expect(add).to_be_disabled()
    # 줄의 어디를 눌러도 고른다. 가려져도 고른 것은 남는다.
    sheet.locator(".waitingModels tbody td", has_text="무연납").click()
    sheet.locator("#finder [name=words]").fill("센서")
    sheet.locator(".waitingModels [name=all]").check()
    expect(add).to_have_text("사양서에 넣기 (2)")
    expect(sheet.locator("#finder [role=status]")).to_contain_text("1개는 지금 조건에 맞지 않아")
    sheet.locator("#finder [name=words]").fill("")
    # 처음 고른 모델의 층수, 두께, 내층, 외층으로 거른다.
    same.click()
    assert names(sheet) == ["제어 보드", "전원 보드"]
    add.click()
    expect(field(sheet, "name", 0)).to_have_text("전원 보드")
    expect(field(sheet, "name", 1)).to_have_text("센서 보드")
    # 사양서에 넣은 모델이 있으면 그 첫 줄을 기준으로 한다.
    sheet.locator(".bring").click()
    same.click()
    assert names(sheet) == ["제어 보드", "전원 보드"]
    expect(sheet.locator(".waitingModels tbody tr", has_text="전원 보드")).to_contain_text("들어 있음")
    expect(sheet.locator(".waitingModels tbody input")).to_have_count(1)


def test_fill_and_edit(sheet):
    pick(sheet, "제어 보드", "전원 보드")
    for key, value in {"layers": "4", "thickness": "1.6", "cu_inner": "1oz", "cu_outer": "1oz", "company": "테스트 전자", "due": "2027-02-10", "panels": ""}.items():
        expect(field(sheet, key)).to_have_text(value)
    # KIT는 수량을 배열 개수로 나누어 올리고 배열이 없으면 수량과 같다.
    assert [field(sheet, "kit", line).inner_text() for line in (0, 1)] == ["17", "61"]
    expect(sheet.locator(".specNotes")).to_be_empty()
    field(sheet, "thickness").fill("1.55")
    field(sheet, "panels").fill("12")
    field(sheet, "quantity", 0).fill("1,201")
    expect(field(sheet, "kit", 0)).to_have_text("201")
    field(sheet, "kit", 1).fill("70")
    field(sheet, "quantity", 1).fill("65")
    expect(field(sheet, "kit", 1)).to_have_text("70")
    # 모델을 더하면 고친 칸은 그대로 두고 나머지는 다시 채운다. 다른 사양은 알리기만 한다.
    sheet.locator(".bring").click()
    pick(sheet, "센서 보드", "14층")
    for key, value in {"thickness": "1.55", "panels": "12", "layers": "4", "company": "테스트 전자, 다른 고객", "due": "2027-01-20"}.items():
        expect(field(sheet, key)).to_have_text(value)
    assert [field(sheet, "kit", line).inner_text() for line in range(4)] == ["201", "70", "", ""]
    expect(field(sheet, "name", 3)).to_have_text("<b>긴</b> 14층")
    assert sheet.locator(".specNotes .note div").all_inner_texts() == [
        "재질이 다릅니다: FR-4 제어 보드 외 2개 / 미입력 센서 보드",
        "층수가 다릅니다: 4층 제어 보드 외 1개 / 2층 센서 보드 / 14층 <b>긴</b> 14층",
        "두께가 다릅니다: 1.6 mm 제어 보드 외 1개 / 1 mm 센서 보드 / 11.6 mm <b>긴</b> 14층",
        "내층이 다릅니다: 1oz 제어 보드 외 2개 / 없음 센서 보드"]
    # 줄을 빼면 다시 계산한다. 고친 줄은 묻는다.
    messages = []
    sheet.on("dialog", lambda dialog: (messages.append(dialog.message), dialog.accept()))
    sheet.locator('[data-line="0"] .drop').click()
    assert "고친 값" in messages[0]
    sheet.locator('[data-line="1"] .drop').click()
    assert len(messages) == 1
    expect(field(sheet, "company")).to_have_text("테스트 전자")
    expect(field(sheet, "due")).to_have_text("2027-03-01")
    expect(sheet.locator("nav #waiting")).to_have_text("4")
    # 저장하지 않은 채로 나가면 묻는다.
    sheet.locator("nav #orderNav").click()
    expect(sheet.locator("h1")).to_contain_text("수주 목록")
    assert "저장하지 않은" in messages[-1]


def test_setup_values_and_keys(sheet):
    """회사마다 다른 값은 sheetSetup만 채우면 양식에 나온다."""
    sheet.keyboard.press("Escape")
    expect(field(sheet, "print")).to_have_attribute("contenteditable", "plaintext-only")
    sheet.evaluate("""()=>{
        Object.assign(sheetSetup,{prints:['첫째','둘째'],method:'방식',special:'주의\\n둘째 줄',gap:specs=>specs.length,loss:layers=>layers&&layers*2})
        render()
    }""")
    sheet.locator(".bring").click()
    pick(sheet, "제어 보드", "전원 보드")
    for key, value in {"method": "방식", "gap": "2", "loss_width": "8", "loss_height": "8"}.items():
        expect(field(sheet, key)).to_have_text(value)
    assert field(sheet, "special").inner_text() == "주의\n둘째 줄"
    printing = sheet.locator(".specHead .print")
    expect(printing).to_have_class("print usual")
    field(sheet, "print").select_option("둘째")
    expect(printing).to_have_class("print")
    # Enter는 다음 칸으로 가고 특이사항에서는 줄을 바꾼다. 붙여 넣은 줄바꿈은 한 칸으로 줄인다.
    field(sheet, "cut").click()
    sheet.keyboard.type("4")
    sheet.keyboard.press("Enter")
    expect(field(sheet, "per_panel")).to_be_focused()
    sheet.keyboard.insert_text("10\n20")
    sheet.keyboard.press("Shift+Enter")
    expect(field(sheet, "cut")).to_be_focused()
    assert field(sheet, "per_panel").inner_text() == "10 20"
    field(sheet, "special").click()
    sheet.keyboard.press("Control+a")
    sheet.keyboard.type("가")
    sheet.keyboard.press("Enter")
    sheet.keyboard.type("나")
    field(sheet, "link").click()
    assert field(sheet, "special").inner_text() == "가\n나"
