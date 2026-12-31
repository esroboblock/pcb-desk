"""사양 탭 화면 검사. 수주 대기 모델을 찾고 걸러 사양서 양식에 넣는다."""

import re
import zlib

import pytest
from psycopg.types.json import Jsonb

import app
import identity
from backend.processes import service as process
from conftest import desk_value, finish_analysis, has_malgun

expect = pytest.importorskip("playwright.sync_api").expect

from browser_permissions import serve  # noqa: E402
from test_product_dialog import give_reason, page  # noqa: E402,F401

pytestmark = pytest.mark.browser

SPEC = {"material": "FR-4", "layers": 4, "thickness": 1.6, "cu_inner": "1", "cu_outer": "1", "psr_top": "GREEN", "psr_bottom": "GREEN",
        "silk_top": "WHITE", "silk_bottom": "WHITE", "finish": "금도금", "array_cols": 3, "array_rows": 2}
UNKNOWN = {"array_cols": None, "array_rows": None}


def order(db, customer, *models):
    """(제품명, 수량, 납기, 다른 사양)으로 신규 모델을 올리고 분석을 마쳐 대기로 둔다."""
    with db.transaction():
        oid = app.create_order(db, {"customer": customer, "memo": "", "mails": [], "models": [
            {"id": None, "product": None, "type": "신규", "spec": {**SPEC, "name": name, **spec}, "quantity": quantity, "due_date": due, "changed": False}
            for name, quantity, due, spec in models]})
        finish_analysis(db)
    return oid


@pytest.fixture
def sheet(page, web, db):  # noqa: F811
    order(db, 1, ("제어 보드", 100, "2027-02-10", {}), ("전원 보드", 61, None, {**UNKNOWN, "array_none": True, "finish": "무연납"}),
          ("<b>긴</b> 14층", 9, "2027-03-01", {"layers": 14, "thickness": 11.6, "psr_top": "green", "psr_bottom": "green"}))
    order(db, 2, ("센서 보드", 1000, "2027-01-20", {**UNKNOWN, "layers": 2, "thickness": 1, "material": None}),
          ("투입한 보드", 5, "2027-01-01", {}), ("취소한 보드", 5, "2027-01-01", {}))
    db.execute("UPDATE order_model SET status='투입' WHERE spec->>'name'='투입한 보드'")
    db.execute("UPDATE order_model SET status='취소',cancel_reason='중복' WHERE spec->>'name'='취소한 보드'")
    db.execute("""UPDATE order_model SET spec=spec||'{"thickness":"1.60","cu_outer":"1 "}' WHERE spec->>'name'='전원 보드'""")
    page.goto("about:blank")
    page.goto(f"{web}/#specs/new")
    page.locator(".bring").click()
    # 창을 열며 보낸 읽기가 끝난 뒤에 돌려준다. 늦으면 검사가 붙잡으려는 요청 대신 그것이 붙잡힌다.
    desk_value(page, "desk=>desk.lastRead")
    page.base = web
    return page


def wait_for(page, held):  # noqa: F811
    """붙잡을 요청이 올 때까지 기다린다."""
    for _ in range(500):
        if held:
            return
        page.wait_for_timeout(10)
    raise AssertionError("요청이 오지 않았습니다.")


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
    # 다른 사람이 쓰고 있는지 서버가 답한 뒤에 창이 닫힌다.
    expect(page.locator("#finder")).to_be_hidden()


def test_menu(page, web):  # noqa: F811
    links = page.locator("nav a").all_inner_texts()
    assert [text.split()[0] for text in links[-6:]] == ["견적서", "수주", "사양", "공정", "고객사", "제품"]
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
    assert [field(sheet, "kit", line).inner_text() for line in range(4)] == ["201", "70", "", "2"]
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
    desk_value(sheet, """async desk=>{
        const {sheetSetup}=await import(new URL('./frontend/specifications/view.js',document.baseURI))
        Object.assign(sheetSetup,{prints:['첫째','둘째'],method:'방식',special:'주의\\n둘째 줄',gap:specs=>specs.length,loss:layers=>layers&&layers*2})
        desk.render()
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


def bring(page, *models):  # noqa: F811
    page.locator(".bring").click()
    pick(page, *models)


def with_notes(page, db, **notes):  # noqa: F811
    """특이사항이 있는 모델로 새 사양서를 다시 연다."""
    for name, note in notes.items():
        db.execute("UPDATE order_model SET spec=spec||%s WHERE spec->>'name'=%s", (Jsonb({"note": note}), name.replace("_", " ")))
    page.goto("about:blank")
    page.goto(f"{page.base}/#specs/new")


def test_notes(sheet, db):
    """넣은 모델의 특이사항이 양식에 들어간다. 모두 같으면 내용만, 아니면 모델명과 함께 적는다. 고친 글은 두고 빠진 것을 알린다."""
    first, other = "임피던스 50옴 <관리> & 검사\n둘째 줄", "금도금 두께 확인"
    special, told = field(sheet, "special"), sheet.locator(".specNotes .note div", has_text="특이사항")
    sheet.on("dialog", lambda dialog: dialog.accept())
    with_notes(sheet, db, 제어_보드=first, 전원_보드=first, 센서_보드=other)
    for name, text in (("제어 보드", first), ("전원 보드", first), ("센서 보드", f"제어 보드, 전원 보드: {first}\n센서 보드: {other}"),
                       ("14층", f"제어 보드, 전원 보드: {first}\n센서 보드: {other}")):
        bring(sheet, name)
        assert special.inner_text() == text
    # 빼면 그 모델의 것도 빠지고, 특이사항이 없는 모델이 섞여 있으면 하나여도 이름을 붙인다.
    for line, text in ((2, f"제어 보드, 전원 보드: {first}"), (1, f"제어 보드: {first}")):
        sheet.locator(f'[data-line="{line}"] .drop').click()
        assert special.inner_text() == text
    expect(told).to_have_count(0)
    # 고친 글은 모델을 넣거나 빼도 그대로이고, 들어 있지 않은 것은 어느 모델의 것인지 알린다. 빈칸의 수와 빈 줄만 다르면 알리지 않는다.
    special.fill("따로 적은 말\n임피던스  50옴 <관리> & 검사\n\n둘째 줄")
    expect(told).to_have_count(1)
    # 칸을 떠나며 빈 줄이 정리되면 표가 움직이므로 먼저 떠난다.
    special.blur()
    sheet.locator('[data-line="1"] .drop').click()
    expect(told).to_have_count(0)
    typed = special.inner_text()
    bring(sheet, "전원 보드")
    expect(told).to_have_count(0)
    # 특이사항이 다른 모델을 더하면 이름 없이 적은 줄이 어느 모델의 것인지 알 수 없다. 알림의 글을 그대로 옮겨 적으면 알리지 않는다.
    bring(sheet, "센서 보드")
    assert special.inner_text() == typed
    notice = "특이사항에 이 내용이 그대로 있지 않습니다: "
    expect(told).to_have_count(2)
    assert told.all_inner_texts() == [f"{notice}제어 보드, 전원 보드: {first}", f"{notice}센서 보드: {other}"]
    special.fill("급함\n" + "\n".join(text.removeprefix(notice) for text in told.all_inner_texts()))
    expect(told).to_have_count(0)
    sheet.locator('[data-line="1"] .drop').click()
    special.fill("")
    expect(told).to_have_count(2)
    # 저절로 적히는 글과 같게 되돌리면 다시 모델을 따라간다.
    special.fill(f"제어 보드: {first}\n센서 보드: {other}")
    expect(told).to_have_count(0)
    sheet.locator('[data-line="1"] .drop').click()
    assert special.inner_text() == first


def test_similar_notes(sheet, db):
    """다른 수치나 다른 모델의 특이사항이 비슷하게 적혀 있어도 있는 것으로 보지 않는다. 적은 글은 바꾸지 않는다."""
    told = sheet.locator(".specNotes .note div", has_text="특이사항")
    special = field(sheet, "special")
    with_notes(sheet, db, 제어_보드="150옴 관리", 전원_보드="50옴 관리", 센서_보드="앞줄\n50옴 관리")
    bring(sheet, "제어 보드")
    special.fill("제어 보드: 150옴 관리 (필수)")
    bring(sheet, "전원 보드")
    expect(told).to_have_text([f"특이사항에 이 내용이 그대로 있지 않습니다: {name} 보드: {note} 관리" for name, note in (("제어", "150옴"), ("전원", "50옴"))])
    assert special.inner_text() == "제어 보드: 150옴 관리 (필수)"
    bring(sheet, "센서 보드")
    for typed, missing in (
        # 특이사항이 서로 다르므로 이름표가 없는 줄은 누구의 것도 아니고, 있으면 거기 적힌 모델의 것이다.
        ("150옴 관리\n앞줄\n50옴 관리", ["제어", "전원", "센서"]), ("전원 보드: 50옴 관리 안 함\n제어 보드: 150옴 관리", ["전원", "센서"]), ("급함\n제어 보드: 150옴 관리\n전원 보드:50옴  관리\n센서 보드: 앞줄\n50옴 관리", []),
        ("센서 보드: 앞줄\n50옴 관리\n제어 보드: 150옴 관리", ["전원"]), ("제어 보드, 전원 보드: 150옴 관리\n센서 보드: 앞줄\n50옴 관리", ["전원"]),
        ("제어 보드, 센서 보드: 50옴 관리\n전원 보드: 50옴 관리", ["제어", "센서"]), ("다른 보드: 150옴 관리", ["제어", "전원", "센서"]),
        ("전원 보드: 150옴 관리\n제어 보드: 50옴 관리", ["제어", "전원", "센서"]), ("센서 보드: 앞줄\n제어 보드: 150옴 관리\n전원 보드: 50옴 관리", ["센서"]),
    ):
        special.fill(typed)
        expect(told).to_have_count(len(missing))
        assert [re.search(": (.+) 보드: ", text)[1] for text in told.all_text_contents()] == missing, typed


def test_same_names(sheet, db):
    """이름이 같은 모델의 특이사항이 다르면 모델 표의 줄 번호로 가른다. 화면과 저장한 뒤의 인쇄에서 번호와 글이 맞고, 바꿔 적으면 알린다."""
    for customer, note in ((1, "150옴 관리"), (2, "50옴 관리")):
        order(db, customer, ("CTRL", 100, "2027-02-10", {"note": note}))
    special, told, numbers = field(sheet, "special"), sheet.locator(".specNotes .note div", has_text="특이사항"), """page => [...document.querySelectorAll('.specModels tbody td:first-child')].map(cell => {
      const {content,counterIncrement}=getComputedStyle(cell,'::before')
      return content==='none'?'':content+cell.innerText.trim()
    })"""
    sheet.on("dialog", lambda dialog: dialog.accept())
    with_notes(sheet, db)
    both, swapped = "1번 CTRL: 150옴 관리\n2번 CTRL: 50옴 관리", "1번 CTRL: 50옴 관리\n2번 CTRL: 150옴 관리"
    sheet.locator(".bring").click()
    rows = sheet.locator(".waitingModels tbody tr", has_text="CTRL")
    rows.first.locator("input").check()
    sheet.locator("#finder .add").click()
    # 모델이 하나면 번호가 없다.
    expect(special).to_have_text("150옴 관리")
    assert sheet.evaluate(numbers) == [""]
    bring(sheet, "CTRL")
    assert special.inner_text() == both and field(sheet, "name", 1).inner_text() == "CTRL"
    assert sheet.evaluate(numbers) == ["counter(line)CTRL"] * 2
    expect(told).to_have_count(0)

    def missing(typed):
        special.fill(typed)
        return [re.search("않습니다: (.+)", text)[1] for text in told.all_text_contents()]

    # 번호가 없거나 다른 번호면 그 줄의 것이 아니다.
    lines = both.split("\n")
    for typed, expected in ((swapped, lines), ("CTRL: 150옴 관리\nCTRL: 50옴 관리", lines), ("150옴 관리\n50옴 관리", lines),
                            ("3번 CTRL: 50옴 관리\n1번 CTRL: 150옴 관리", lines[1:]), ("2번 CTRL: 50옴 관리\n1번 CTRL: 150옴 관리\n급함", [])):
        assert missing(typed) == expected, typed
    # 고친 글은 줄을 빼도 그대로이고 번호가 밀린 것을 알린다. 고치지 않았으면 다시 채운다.
    typed = special.inner_text()
    sheet.locator('[data-line="0"] .drop').click()
    assert special.inner_text() == typed
    expect(told).to_have_text(["특이사항에 이 내용이 그대로 있지 않습니다: 50옴 관리"])
    assert missing("50옴 관리") == []
    bring(sheet, "CTRL")
    bring(sheet, "전원 보드")
    assert special.inner_text() == "1번 CTRL: 50옴 관리\n2번 CTRL: 150옴 관리"
    # 저장하고 다시 열어도, 인쇄한 종이에서도 같은 번호다. 열기만 해서는 고친 것이 되지 않는다.
    sheet.locator(".save").click()
    expect(sheet.locator("h1")).to_contain_text("사양서 초안 #")
    head, kept = db.execute("SELECT head,rows FROM spec_sheet").fetchone()
    assert head["cells"]["special"] == swapped and [row["cells"]["name"] for row in kept] == ["CTRL", "CTRL", "전원 보드"]
    sheet.reload()
    expect(field(sheet, "special")).to_have_text(swapped)
    expect(sheet.locator(".save")).to_be_disabled()
    expect(sheet.locator(".specTools [role=status]")).to_be_empty()
    expect(told).to_have_count(0)
    publish(sheet)
    with sheet.expect_popup() as opened:
        sheet.locator(".view").click()
    paper = opened.value
    expect(paper.locator(".specHead")).to_contain_text("1번 CTRL: 50옴 관리")
    # 종이는 미리보기의 답을 받은 뒤에 보인다. 번호는 칸의 글보다 나중에 찍히므로 이름 뒤에 읽힌다.
    expect(paper.locator("#papers")).to_be_visible()
    printed = pdf_text(paper.pdf(prefer_css_page_size=True))
    assert re.search(r"CTRL1CTRL2.*3$", printed), printed


def test_changed_names(sheet, db):
    """이름표는 표에 지금 적힌 제품명이다. 제품명을 고치면 저절로 적힌 특이사항이 따라가고, 직접 고친 글은 두고 알린다."""
    order(db, 1, *((f"CTRL-{n}", 100, "2027-02-10", {"note": note}) for n, note in ((1, "150옴 관리"), (2, "50옴 관리"))))
    with_notes(sheet, db)
    special, told = field(sheet, "special"), sheet.locator(".specNotes .note div", has_text="특이사항")
    sheet.on("dialog", lambda dialog: dialog.accept())
    bring(sheet, "CTRL-1", "CTRL-2")
    assert special.inner_text() == "CTRL-1: 150옴 관리\nCTRL-2: 50옴 관리"
    for line in (0, 1):
        field(sheet, "name", line).press("End")
        for _ in range(2):
            sheet.keyboard.press("Backspace")
        expect(field(sheet, "name", line)).to_be_focused()
    both = "1번 CTRL: 150옴 관리\n2번 CTRL: 50옴 관리"
    assert special.inner_text() == both
    field(sheet, "name", 0).fill("")
    assert special.inner_text() == "1번: 150옴 관리\nCTRL: 50옴 관리"
    expect(told).to_have_count(0)
    # 직접 고친 글은 그대로 두고, 알림의 줄을 옮겨 적으면 알리지 않는다.
    typed = special.inner_text() + "\n급함"
    special.fill(typed)
    expect(told).to_have_count(0)
    field(sheet, "name", 0).fill("CTRL")
    assert special.inner_text() == typed
    notice = "특이사항에 이 내용이 그대로 있지 않습니다: "
    assert told.all_inner_texts() == [notice + line for line in both.split("\n")]
    special.fill(both)
    expect(told).to_have_count(0)
    sheet.locator(".save").click()
    expect(sheet.locator("h1")).to_contain_text("사양서 초안 #")
    sheet.reload()
    expect(field(sheet, "name", 1)).to_have_text("CTRL")
    assert special.inner_text() == both
    expect(sheet.locator(".save")).to_be_disabled()
    expect(told).to_have_count(0)
    publish(sheet)
    with sheet.expect_popup() as opened:
        sheet.locator(".view").click()
    expect(opened.value.locator(".specHead")).to_contain_text("2번 CTRL: 50옴 관리")
    expect(opened.value.locator("#papers")).to_be_visible()
    printed = pdf_text(opened.value.pdf(prefer_css_page_size=True))
    assert re.search(r"1\S* CTRL: 150.*2\S* CTRL: 50.*CTRL1CTRL2$", printed), printed
    # 공정에 들어간 사양서에서는 모델과 제조 조건을 고치지 못한다.
    number, = db.execute("SELECT number FROM spec_sheet").fetchone()
    assert sheet.request.post(f"{sheet.base}/process-scan", data={"text": number, "process": "P1"}).status == 200
    sheet.reload()
    expect(sheet.locator(".bring")).to_be_disabled()
    expect(sheet.locator(".save")).to_be_disabled()
    expect(sheet.locator(".specPaper [contenteditable]")).to_have_count(0)
    db.execute("UPDATE spec_sheet SET head=head#-'{cells,special}'")
    opened.value.reload()
    expect(opened.value.locator(".specHead")).to_contain_text("2번 CTRL: 50옴 관리")


def test_same_names_with_others(sheet, db):
    """이름이 같은 모델이 모두 같은 특이사항이면 번호를 붙이지 않고, 하나만 없어도 붙인다."""
    order(db, 1, *(("CTRL", 100, due, {"note": "50옴 관리"}) for due in ("2027-02-10", "2027-02-11", "2027-02-12")))
    with_notes(sheet, db, 전원_보드="50옴 관리")
    special, told = field(sheet, "special"), sheet.locator(".specNotes .note div", has_text="특이사항")
    bring(sheet, "제어 보드")
    sheet.locator(".bring").click()
    for line in sheet.locator(".waitingModels tbody tr", has_text="CTRL").all():
        line.locator("input").check()
    sheet.locator("#finder .add").click()
    expect(sheet.locator("tr[data-line]")).to_have_count(4)
    assert special.inner_text() == "CTRL: 50옴 관리"
    # 특이사항을 지운 줄이 섞이면 그 이름만 번호로 가르고 다른 이름과는 함께 묶는다.
    db.execute("UPDATE order_model SET spec=spec-'note' WHERE spec->>'name'='CTRL' AND due_date='2027-02-11'")
    with_notes(sheet, db)
    bring(sheet, "전원 보드")
    sheet.locator(".bring").click()
    for line in sheet.locator(".waitingModels tbody tr", has_text="CTRL").all():
        line.locator("input").check()
    sheet.locator("#finder .add").click()
    expect(sheet.locator("tr[data-line]")).to_have_count(4)
    assert special.inner_text() == "전원 보드, 2번 CTRL, 4번 CTRL: 50옴 관리"
    special.press_sequentially(" ")
    expect(told).to_have_count(0)


def test_cleared_sizes(sheet, db):
    """직접 지운 크기와 ARRAY는 고친 값이라 줄을 빼기 전에 묻는다. 크기 칸이 생기기 전에 저장한 줄만 묻지 않는다."""
    asked, accept = [], []
    sheet.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.accept() if accept else dialog.dismiss()))
    lines, drop = sheet.locator("tr[data-line]"), lambda line: sheet.locator(f'[data-line="{line}"] .drop').click()
    pick(sheet, "제어 보드", "전원 보드", "센서 보드")
    assert field(sheet, "array", 0).inner_text() == "3*2"
    field(sheet, "array", 0).fill("")
    drop(0)
    sheet.locator(".save").click()
    expect(sheet.locator("h1")).to_contain_text("사양서 초안 #")
    # 둘째 줄은 예전에 저장한 줄이고, 첫 줄은 ARRAY만 지우고 저장한 줄이다.
    db.execute("""UPDATE spec_sheet SET rows=jsonb_set(rows#-'{1,cells,pcs_size}'#-'{1,cells,array}'#-'{1,cells,kit_size}','{0,cells,kit_size}','"160*90"')""")
    db.execute("""UPDATE order_model SET spec=spec||'{"kit_width":160,"kit_height":90}'""")
    sheet.reload()
    expect(lines).to_have_count(3)
    drop(0)
    expect(field(sheet, "array", 0)).to_be_empty()
    expect(lines).to_have_count(3)
    assert len(asked) == 2 and all("‘제어 보드’ 줄에 고친 값이 있습니다." in message for message in asked)
    drop(1)
    expect(lines).to_have_count(2)
    assert len(asked) == 2
    accept.append(True)
    drop(0)
    expect(lines).to_have_count(1)
    assert len(asked) == 3


def test_long_notes_and_old_sheets(sheet, db, monkeypatch):
    """가장 긴 특이사항이 있는 모델 둘도 저장된다. 이 칸들이 없을 때 저장한 사양서는 그대로 두고 특이사항만 알린다."""
    note = "가" * 299 + "끝"
    db.execute("""UPDATE order_model SET spec=spec||'{"width":50,"height":40.5,"kit_width":160,"kit_height":90}'""")
    with_notes(sheet, db, 제어_보드=note, 전원_보드="나" * 300)
    bring(sheet, "제어 보드", "전원 보드", "센서 보드")
    sizes = [[field(sheet, key, line).inner_text() for key in ("pcs_size", "array", "kit_size")] for line in range(3)]
    assert sizes == [["50*40.5", "3*2", "160*90"], ["", "무", "160*90"], ["50*40.5", "", "160*90"]]
    field(sheet, "array", 2).fill("1*1")
    sheet.locator(".save").click()
    expect(sheet.locator("h1")).to_contain_text("사양서 초안 #")
    head, rows = db.execute("SELECT head,rows FROM spec_sheet").fetchone()
    assert head["cells"]["special"] == f"제어 보드: {note}\n전원 보드: {'나' * 300}" and "special" not in head["manual"]
    assert [[row["cells"].get(key) for key in ("pcs_size", "array", "kit_size")] for row in rows] == [["50*40.5", "3*2", "160*90"], [None, "무", "160*90"], ["50*40.5", "1*1", "160*90"]]
    sheet.reload()
    expect(sheet.locator(".save")).to_be_disabled()
    expect(sheet.locator(".specNotes")).not_to_contain_text("특이사항")
    # 이 칸들이 생기기 전의 사양서
    db.execute("UPDATE spec_sheet SET head=head#-'{cells,special}',rows=(SELECT jsonb_agg(row#-'{cells,pcs_size}'#-'{cells,array}'#-'{cells,kit_size}') FROM jsonb_array_elements(rows) row)")
    with monkeypatch.context() as reader:
        reader.setattr(identity, "DEFAULT_USER", identity.Actor(identity.DEFAULT_USER.actor_id, "사용자", set()))
        sheet.reload()
        expect(sheet.locator(".specTools [role=status]")).to_contain_text("조회 전용입니다.")
        expect(sheet.locator(".specNotes")).not_to_contain_text("특이사항")
    sheet.reload()
    expect(sheet.locator(".specNotes")).to_contain_text("특이사항에 이 내용이 그대로 있지 않습니다: 제어 보드: 가가")
    for cell in (field(sheet, "special"), *(field(sheet, key, 0) for key in ("pcs_size", "array", "kit_size"))):
        expect(cell).to_be_empty()
    expect(sheet.locator(".save")).to_be_disabled()
    expect(sheet.locator(".specTools [role=status]")).to_be_empty()
    # 빈 크기는 고친 값이 아니므로 묻지 않고 뺀다.
    asked = []
    sheet.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.accept()))
    sheet.locator('[data-line="1"] .drop').click()
    expect(sheet.locator("tr[data-line]")).to_have_count(2)
    assert not asked and field(sheet, "special").inner_text() == f"제어 보드: {note}"


def test_typed_kit(sheet):
    """손으로 고친 KIT는 수량을 치는 도중에 계산값과 같아져도 그대로다. 고치지 않은 KIT는 따라 바뀐다."""
    pick(sheet, "제어 보드", "<b>긴</b> 14층")
    field(sheet, "kit", 0).fill("20")
    for line, kit in ((0, "20"), (1, "200")):
        field(sheet, "quantity", line).click()
        sheet.keyboard.press("Control+a")
        for letter in "1200":
            sheet.keyboard.type(letter)
        expect(field(sheet, "kit", line)).to_have_text(kit)


@pytest.mark.parametrize("width", [1366, 600])
def test_cells_not_under_tools(sheet, width):
    """위로 옮겨 가도 적는 칸이 도구 줄 뒤에 숨지 않는다. 좁아서 도구 줄이 두 줄이어도 같다."""
    pick(sheet, "제어 보드", "센서 보드", "전원 보드", "<b>긴</b> 14층")
    sheet.set_viewport_size({"width": width, "height": 500})
    hidden = """() => {
        const tools = document.querySelector('.specTools'), box = document.activeElement
        return !tools.contains(box) && box.getBoundingClientRect().top < tools.getBoundingClientRect().bottom ? box.dataset.key || box.className : ''
    }"""
    for key in ("Shift+Enter", "Shift+Tab"):
        field(sheet, "due", 3).focus()
        sheet.evaluate("scrollTo(0, 99999)")
        covered = []
        for _ in range(60):
            sheet.keyboard.press(key)
            covered.append(sheet.evaluate(hidden))
        assert not any(covered), covered


def test_finder_fits(sheet, db):
    """대기 모델이 많고 화면이 낮아도 단추 줄은 창 안에 보이고 목록만 줄어든다."""
    order(db, 1, *((f"많은 보드 {n}", 10, "2027-04-01", {}) for n in range(20)))
    sheet.reload()
    sheet.locator(".bring").click()
    expect(sheet.locator(".waitingModels tbody tr")).to_have_count(24)
    sheet.locator(".waitingModels tbody input").first.check()
    for width, height in ((1366, 768), (1366, 650), (1366, 620), (1280, 600), (1500, 780), (1500, 1000)):
        sheet.set_viewport_size({"width": width, "height": height})
        seen, room = sheet.evaluate("""() => {
            const add = document.querySelector('#finder .add'), box = add.getBoundingClientRect(), x = box.left + box.width / 2
            return [[box.top + 2, box.bottom - 2].every(y => document.elementFromPoint(x, y) === add), document.querySelector('#finder .found').clientHeight]
        }""")
        assert seen and room > 120, (width, height, seen, room)
    sheet.locator("#finder .add").click()
    expect(sheet.locator("tr[data-line]")).to_have_count(1)


def test_finder_rereads(sheet, db):
    """불러오기 창은 열 때 다시 읽어 그 뒤에 올라온 모델도 보인다. 고른 것과 필터는 남고, 읽지 못하면 있던 목록을 쓴다."""
    held, status = [], sheet.locator("#finder [role=status]")
    sheet.keyboard.press("Escape")
    sheet.route("**/products", lambda route: held.append(route), times=1)
    order(db, 2, ("뒤에 올린 보드", 7, "2027-01-02", {}), ("뒤에 올린 얇은 보드", 7, "2027-01-02", {"thickness": 0.8}))
    sheet.locator(".bring").click()
    assert names(sheet) == ["센서 보드", "제어 보드", "<b>긴</b> 14층", "전원 보드"]
    sheet.locator("[name=thickness]").select_option("1.6 mm (2)")
    for name in ("제어 보드", "전원 보드"):
        sheet.locator(".waitingModels tbody tr", has_text=name).locator("input").check()
    wait_for(sheet, held)
    db.execute("UPDATE order_model SET status='투입' WHERE spec->>'name'='제어 보드'")
    held[0].continue_()
    expect(sheet.locator(".waitingModels tbody b")).to_have_text(["뒤에 올린 보드", "전원 보드"])
    expect(sheet.locator("[name=thickness] option:checked")).to_have_text("1.6 mm (2)")
    expect(status).to_have_text("고른 모델 가운데 1개는 그사이 대기 모델이 아니게 되었거나 다른 사람이 쓰고 있어 뺐습니다.")
    expect(sheet.locator(".waitingModels tr:has(:checked) b")).to_have_text(["전원 보드"])
    expect(sheet.locator(".waitingModels tbody tr:has(:checked) input")).to_be_focused()
    sheet.locator("#finder .add").click()
    expect(field(sheet, "name", 0)).to_have_text("전원 보드")
    order(db, 2, ("못 읽은 보드", 7, "2027-01-02", {}))
    sheet.route("**/products", lambda route: route.abort(), times=1)
    with sheet.expect_event("requestfailed"):
        sheet.locator(".bring").click()
    assert len(names(sheet)) == 5 and "못 읽은 보드" not in names(sheet)


def publish(page):
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_text("발행 · 투입", exact=True).click()
    expect(page.locator("h1")).to_contain_text("사양서 W-")


def test_save_edit_and_delete(sheet, db):
    save, status = sheet.locator(".save"), sheet.locator(".specTools [role=status]")
    pick(sheet, "제어 보드", "센서 보드")
    field(sheet, "special").fill("한 줄\n둘째 줄")
    field(sheet, "layers").fill("6")
    save.click()
    expect(sheet.locator("h1")).to_contain_text("초안 #1")
    expect(save).to_be_disabled()
    assert db.execute("SELECT count(*) FROM spec_claim").fetchone() == (2,)
    # 고친 칸은 다시 연 뒤에도 모델을 빼고 넣을 때 그대로 둔다. 뺐다가 저장하기 전에는 다시 넣을 수 있다.
    sheet.reload()
    assert field(sheet, "special").inner_text() == "한 줄\n둘째 줄"
    sheet.locator('[data-line="0"] .drop').click()
    expect(field(sheet, "layers")).to_have_text("6")
    expect(field(sheet, "thickness")).to_have_text("1")
    expect(status).to_contain_text("저장되지 않은")
    sheet.locator(".bring").click()
    assert "제어 보드" in names(sheet)
    pick(sheet, "전원 보드")
    save.click()
    expect(status).to_have_text("저장했습니다.")
    publish(sheet)
    number, = db.execute("SELECT number FROM spec_sheet").fetchone()
    assert db.execute("SELECT spec->>'name' FROM order_model WHERE sheet_id=1 ORDER BY id").fetchall() == [("전원 보드",), ("센서 보드",)]
    assert db.execute("SELECT status FROM order_model WHERE spec->>'name'='제어 보드'").fetchone() == ("대기",)
    # 수주 목록에서 사양서 번호로 찾아 사양서로 간다. 사양서에 든 모델은 수주에서 되돌리지 못한다.
    messages = []
    sheet.on("dialog", lambda dialog: (messages.append(dialog.message), dialog.accept()))
    sheet.locator("#orderNav").click()
    sheet.locator(".search input").fill(number)
    expect(sheet.locator(".models tr[data-id]")).to_have_count(2)
    sheet.locator(".models .more").first.click()
    sheet.get_by_role("menuitem", name="대기로 되돌리기").click()
    sheet.wait_for_timeout(300)
    assert number in messages[-1]
    sheet.locator(".models .specToggle").first.click()
    sheet.locator(".specRow a", has_text=number).click()
    # 수주 삭제도 막고 사양서를 삭제하면 모두 대기로 돌아간다.
    assert app.delete_record(db, "orders", 1, 3)[0] == 409
    expect(sheet.locator(".save")).to_be_disabled()
    assert app.delete_record(db, "specs", 1, 0)[0] == 409
    assert db.execute("SELECT count(*) FROM spec_sheet").fetchone() == (1,)


def test_refused_save_keeps_values(sheet, web, db):
    """오래 적어 '사용 중'이 풀린 사이 다른 화면이 먼저 넣거나 수량을 바꾼 모델은 거부하고, 적던 값은 남아 다시 불러올 수 있다."""
    pick(sheet, "제어 보드", "센서 보드", "전원 보드")
    db.execute("UPDATE order_model_hold SET until=now()")
    field(sheet, "panels").fill("12")
    other = sheet.context.browser.new_page()
    other.goto(f"{web}/#specs/new")
    other.locator(".bring").click()
    pick(other, "센서 보드")
    other.once("dialog", lambda dialog: dialog.accept())
    other.locator(".save").click()
    other.get_by_text("발행 · 투입", exact=True).click()
    expect(other.locator("h1")).to_contain_text("W-")
    db.execute("UPDATE order_model SET quantity=77 WHERE spec->>'name'='전원 보드'")
    status, save = sheet.locator(".specTools [role=status]"), sheet.locator(".save")
    save.click()
    expect(status).to_contain_text("‘센서 보드’ 모델은 사양서 W-")
    expect(status).to_contain_text("‘전원 보드’ 모델은 불러온 뒤에")
    expect(field(sheet, "panels")).to_have_text("12")
    assert db.execute("SELECT count(*) FROM spec_sheet").fetchone() == (1,)
    sheet.locator('[data-line="1"] .drop').click()
    sheet.locator('[data-line="1"] .drop').click()
    sheet.locator(".bring").click()
    assert "센서 보드" not in names(sheet)
    pick(sheet, "전원 보드")
    expect(field(sheet, "quantity", 1)).to_have_text("77")
    save.click()
    expect(sheet.locator("h1")).to_contain_text("초안 #2")
    expect(field(sheet, "panels")).to_have_text("12")


def test_models_in_use(sheet, web, db):
    """한 화면에서 넣은 모델은 다른 화면에 '사용 중'으로 나온다. 함께 고르면 먼저 넣은 쪽만 되고, 빼거나 떠나거나 닫으면 바로 풀린다."""
    pick(sheet, "제어 보드", "센서 보드")
    other = sheet.context.browser.new_page()
    other.goto(f"{web}/#specs/new")
    other.locator(".bring").click()
    row = lambda name: other.locator(".waitingModels tbody tr", has_text=name)  # noqa: E731
    expect(row("제어 보드")).to_contain_text("사용 중 · 기본 사용자")
    expect(row("제어 보드").locator("input")).to_have_count(0)
    # 고른 뒤 [사양서에 넣기]를 누르기 전에 먼저 넣은 사람이 있으면 되는 것만 넣는다.
    for name in ("전원 보드", "긴"):
        row(name).locator("input").check()
    sheet.locator(".bring").click()
    pick(sheet, "전원 보드")
    expect(field(sheet, "name", 2)).to_have_text("전원 보드")
    other.locator("#finder .add").click()
    expect(other.locator(".specTools [role=status]")).to_have_text("‘전원 보드’ 모델은 다른 사양서에 넣는 중이라 넣지 않았습니다. (사용 중 · 기본 사용자)")
    expect(other.locator(".specModels tbody tr")).to_have_count(1)
    expect(field(other, "name", 0)).to_contain_text("14층")
    # 빼면 풀리고, 뺀 화면에서도 다시 고를 수 있다.
    sheet.locator('[data-line="1"] .drop').click()
    sheet.locator(".bring").click()
    expect(sheet.locator(".waitingModels tbody tr", has_text="센서 보드").locator("input")).to_have_count(1)
    sheet.keyboard.press("Escape")
    other.locator(".bring").click()
    pick(other, "센서 보드")
    expect(field(other, "name", 1)).to_have_text("센서 보드")
    # 적은 것을 버리고 떠나면 풀린다.
    sheet.once("dialog", lambda dialog: dialog.accept())
    sheet.locator("nav a", has_text="공정").click()
    expect(sheet.locator("h1")).to_have_text("공정")
    other.locator(".bring").click()
    pick(other, "제어 보드")
    expect(field(other, "name", 2)).to_have_text("제어 보드")
    other.on("dialog", lambda dialog: dialog.accept())
    other.goto("about:blank")
    for _ in range(100):
        if db.execute("SELECT count(*) FROM order_model_hold").fetchone() == (0,):
            break
        sheet.wait_for_timeout(20)
    assert db.execute("SELECT count(*) FROM order_model_hold").fetchone() == (0,)


def test_taken_while_writing(sheet, db):
    """1분마다 다시 알리다 그사이 넘어간 모델을 알면 그 줄에 알린다. 적은 값은 남고, 통신이 끊긴 것은 넘어간 것으로 보지 않는다."""
    from test_late_reply import settle  # 그 파일이 이 파일을 부른다.

    sheet.clock.install()
    sheet.reload()
    sheet.locator(".bring").click()
    pick(sheet, "제어 보드")
    field(sheet, "panels").fill("12")
    notes, until = sheet.locator(".specNotes"), "SELECT until FROM order_model_hold"
    before = db.execute(until).fetchone()
    with sheet.expect_response("**/spec-holds"):
        sheet.clock.run_for(60000)
    assert db.execute(until).fetchone() > before
    sheet.route("**/spec-holds", lambda route: route.abort(), times=1)
    with sheet.expect_event("requestfailed"):
        sheet.clock.run_for(60000)
    expect(notes).to_be_empty()
    db.execute("UPDATE order_model_hold SET screen='screen-other',actor_id='lee',holder='이담당'")
    with sheet.expect_response("**/spec-holds"):
        sheet.clock.run_for(60000)
    expect(notes).to_have_text("‘제어 보드’ 모델은 그사이 다른 사양서에 넣는 중입니다. (사용 중 · 이담당) 적은 값은 남아 있고 저장할 때 다시 확인합니다.")
    expect(sheet.locator(".specModels tr.taken")).to_have_count(1)
    sheet.locator(".save").click()
    expect(sheet.locator(".specTools [role=status]")).to_contain_text("‘제어 보드’ 모델은 다른 사양서에 넣는 중입니다. (사용 중 · 이담당)")
    expect(field(sheet, "panels")).to_have_text("12")
    # 넘어간 것을 안 뒤에 확인하지 못하면 알린 것을 지우지 않고, 다음에 확인되면 지운다.
    sheet.route("**/spec-holds", lambda route: route.fulfill(status=503), times=1)
    with sheet.expect_response("**/spec-holds"):
        sheet.clock.run_for(60000)
    settle(sheet)
    expect(notes).to_contain_text("사용 중 · 이담당")
    expect(sheet.locator(".specModels tr.taken")).to_have_count(1)
    db.execute("UPDATE order_model_hold SET until=now()")
    with sheet.expect_response("**/spec-holds"):
        sheet.clock.run_for(60000)
    expect(notes).to_be_empty()
    expect(sheet.locator(".specModels tr.taken")).to_have_count(0)
    sheet.locator(".save").click()
    expect(sheet.locator("h1")).to_contain_text("사양서 초안 #")
    expect(field(sheet, "panels")).to_have_text("12")
    assert db.execute("SELECT count(*) FROM order_model_hold").fetchone() == (0,)


@pytest.mark.parametrize("broken", [lambda route: route.fulfill(status=503), lambda route: route.abort()], ids=["503", "끊김"])
def test_unsure_if_in_use(sheet, db, broken):
    """쓰고 있는 사람이 있는지 확인하지 못하면 넣지 않는다. 고른 것과 필터가 남아 다시 누르면 들어간다."""
    layers = sheet.locator(".waitingModels [name=layers]")
    layers.select_option(index=1)
    rows, chosen = names(sheet), layers.input_value()
    sheet.locator(".waitingModels tbody input").first.check()
    sheet.route("**/spec-holds", broken, times=1)
    add, status = sheet.locator("#finder .add"), sheet.locator("#finder [role=status]")
    add.click()
    expect(status).to_have_text("사용 중인 모델인지 확인하지 못했습니다. 다시 눌러 주세요.")
    expect(add).to_be_focused()
    expect(add).to_have_text("사양서에 넣기 (1)")
    expect(layers).to_have_value(chosen)
    assert names(sheet) == rows and db.execute("SELECT count(*) FROM order_model_hold").fetchone() == (0,)
    expect(sheet.locator(".specModels [data-line]")).to_have_count(0)
    add.click()
    expect(sheet.locator("#finder")).to_be_hidden()
    expect(field(sheet, "name", 0)).to_have_text(rows[0])


def test_type_the_number(sheet, db):
    """저장하기 전에 작지번호를 적을 수 있다. 이미 있으면 그 사양서의 링크를 보이고 적은 값을 남긴다. 저장한 번호가 양식과 인쇄, 복사에 나온다."""
    number, save, status = field(sheet, "number"), sheet.locator(".save"), sheet.locator(".specTools [role=status]")
    db.execute("INSERT INTO spec_number VALUES ('TEST-1')")
    db.execute("""INSERT INTO spec_sheet(number,made,head,rows) VALUES ('TEST-1','2026-12-01','{"cells":{},"manual":[]}','[]')""")
    pick(sheet, "제어 보드")
    number.fill("test-1")
    # 모델을 더 불러와도 적은 번호는 그대로다.
    sheet.locator(".bring").click()
    pick(sheet, "센서 보드")
    expect(number).to_have_text("test-1")
    field(sheet, "panels").fill("12")
    save.click()
    expect(sheet.locator("h1")).to_contain_text("초안 #")
    sheet.on("dialog", lambda dialog: dialog.accept())
    sheet.get_by_text("발행 · 투입", exact=True).click()
    expect(status).to_contain_text("‘TEST-1’ 번호의 사양서가 이미 있습니다.")
    expect(status.locator("a")).to_have_attribute("href", "#specs/1")
    expect(number).to_have_text("TEST-1")
    expect(field(sheet, "panels")).to_have_text("12")
    number.fill("test-2")
    save.click()
    expect(status).to_have_text("저장했습니다.")
    sheet.get_by_text("발행 · 투입", exact=True).click()
    expect(sheet.locator("h1")).to_have_text("사양서 TEST-2")
    expect(sheet.locator(".specHead .number")).to_have_text("TEST-2")
    expect(number).to_have_count(0)
    assert "TEST-2" in pasted(sheet)[1]
    with sheet.expect_popup() as shown:
        sheet.locator(".view").click()
    expect(shown.value.locator(".specHead .number")).to_have_text("TEST-2")


@pytest.mark.parametrize("saving", ["새 사양서", "있던 사양서"])
@pytest.mark.parametrize("answer", ["저장", "거절"])
def test_late_save(sheet, web, db, saving, answer):
    """저장의 답이 오기 전에 다른 화면으로 갔으면 답이 와도 그 화면과 거기에 고치던 값을 건드리지 않는다."""
    asked, held, reads = [], [], []
    sheet.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.accept()))
    pick(sheet, "제어 보드")
    if saving == "있던 사양서":
        sheet.locator(".save").click()
        expect(sheet.locator("h1")).to_contain_text("사양서 초안 #")
        # 다른 사람이 먼저 고쳤으면 거절된다.
        if answer == "거절":
            db.execute("UPDATE spec_sheet SET version=version+1")
    elif answer == "거절":
        db.execute("UPDATE order_model SET quantity=77 WHERE spec->>'name'='제어 보드'")
    field(sheet, "panels").fill("12")
    sheet.route("**/specs", lambda route: held.append(route), times=1)
    status = sheet.locator(".specTools [role=status]").element_handle()
    sheet.locator(".save").click()
    wait_for(sheet, held)
    before = status.text_content()
    # 답을 기다리는 사이 수주로 가서 수량을 고친다.
    sheet.evaluate("location.hash='#orders/2'")
    quantity = sheet.locator("#orderForm [name=quantity]:enabled").first
    quantity.fill("777")
    asked.clear()
    sheet.on("request", lambda request: reads.append(request.url))
    held[0].continue_()
    # 떠난 화면의 안내는 답을 모두 처리한 뒤에 바뀐다.
    sheet.wait_for_function("([status,before])=>status.textContent!==before", arg=[status, before])
    assert sheet.evaluate("location.hash") == "#orders/2"
    expect(quantity).to_have_value("777")
    assert (asked, reads) == ([], [])
    # 고치던 값의 보호도 그대로다. 화면을 옮기면 저장한 결과가 보인다.
    sheet.evaluate("location.hash='#orders/1'")
    row = sheet.locator("#orderForm tbody tr", has_text="제어 보드").first
    expect(row).to_be_visible()
    assert asked == ["저장하지 않은 내용이 있습니다. 저장하지 않고 나갈까요?"]
    saved = db.execute("SELECT head->'cells'->>'panels' FROM spec_sheet").fetchall()
    if answer == "저장":
        assert saved == [("12",)]
    else:
        assert saved in ([], [(None,)])
    expect(row).to_contain_text("대기")
    sheet.evaluate(f"location.hash='#specs/{1 if saved else 'new'}'")
    expect(sheet.locator("h1")).to_have_text(re.compile("사양서 초안 #" if saved else "^사양서$"))
    expect(field(sheet, "panels")).to_have_text("12" if answer == "저장" else "")


@pytest.mark.parametrize("saving", ["새 사양서", "있던 사양서"])
def test_locked_after_save(sheet, db, saving):
    """저장한 뒤 새 화면을 그릴 때까지는 적을 수 없다. 다시 읽지 못하면 저장했다고 알리고 잠가 둔다."""
    status, save, bring = sheet.locator(".specTools [role=status]"), sheet.locator(".save"), sheet.locator(".bring")
    locked = "document.querySelector('.specPaper').inert"
    pick(sheet, "제어 보드")
    if saving == "있던 사양서":
        save.click()
        expect(sheet.locator("h1")).to_contain_text("사양서 초안 #")
        field(sheet, "panels").fill("12")
    held = []
    sheet.route("**/products", lambda route: held.append(route), times=1)
    save.click()
    wait_for(sheet, held)
    assert sheet.evaluate(locked)
    expect(save).to_be_disabled()
    expect(bring).to_be_disabled()
    held[0].continue_()
    expect(sheet.locator("h1")).to_contain_text("사양서 초안 #")
    expect(bring).to_be_enabled()
    assert not sheet.evaluate(locked) and sheet.evaluate("location.hash") == "#specs/1"
    # 저장은 됐는데 다시 읽기만 실패한다.
    if saving == "새 사양서":
        sheet.evaluate("location.hash='#specs/new'")
        expect(sheet.locator("h1")).to_have_text("사양서")
        bring.click()
        pick(sheet, "센서 보드")
    field(sheet, "panels").fill("13")
    sheet.route("**/products", lambda route: route.abort())
    save.click()
    expect(status).to_have_text("저장했습니다. 새로고침해 주세요.")
    assert sheet.evaluate(locked)
    expect(save).to_be_disabled()
    sheet.unroute("**/products")
    sheet.reload()
    expect(sheet.locator("h1")).to_contain_text("초안 #2" if saving == "새 사양서" else "초안 #1")
    expect(field(sheet, "panels")).to_have_text("13")


def test_draft_cannot_open_paper(sheet, db):
    pick(sheet, "제어 보드")
    sheet.locator(".save").click()
    expect(sheet.locator("h1")).to_contain_text("초안 #")
    field(sheet, "panels").fill("12")
    expect(sheet.locator(".view")).to_be_disabled()
    sheet.get_by_text("발행 · 투입", exact=True).click()
    expect(sheet.locator(".specTools [role=status]")).to_contain_text("먼저 저장")
    expect(field(sheet, "panels")).to_have_text("12")
    assert db.execute("SELECT number FROM spec_sheet").fetchone() == (None,)


@pytest.mark.parametrize("page_of,button,address,changed", [
    ("#orders", "[data-model]", "order-status", "투입"),
    ("#quotes", "[data-state]", "quote-status", "취소"),
    ("#estimates", "[data-estimate]", "estimate-status", "취소")])
def test_late_status_change(sheet, db, page_of, button, address, changed):
    """상태를 바꾼 답이 늦게 와도 그사이 옮겨 간 사양 탭에 넣은 모델과 적은 값은 그대로다."""
    if page_of == "#estimates":
        app.create_estimate(db, {"customer": 1})
    held = []
    sheet.goto("about:blank")
    sheet.goto(f"{sheet.base}/{page_of}")
    sheet.route(f"**/{address}", lambda route: held.append(route), times=1)
    if page_of == "#orders":
        sheet.locator("tr[data-id]", has_text="전원 보드").locator(button).click()
    else:
        sheet.locator(button).first.click()
    sheet.get_by_role("menuitem", name=changed).click()
    if page_of != "#orders":
        give_reason(sheet)
    wait_for(sheet, held)
    sheet.evaluate("location.hash='#specs/new'")
    sheet.locator(".bring").click()
    pick(sheet, "제어 보드")
    field(sheet, "panels").fill("33")
    draws = desk_value(sheet, "desk=>desk.lastDraw")
    with sheet.expect_response("**/products"):
        held[0].continue_()
    # 읽은 자료를 다 쓸 때까지 기다린다.
    desk_value(sheet, "async desk=>{await desk.lastRead;await new Promise(done=>setTimeout(done))}")
    assert desk_value(sheet, "desk=>desk.lastDraw") == draws
    expect(sheet.locator("tr[data-line]")).to_have_count(1)
    expect(field(sheet, "panels")).to_have_text("33")
    expect(field(sheet, "panels")).to_be_focused()
    # 바뀐 상태는 불러오기와 다음 화면에 보인다.
    if page_of == "#orders":
        sheet.locator(".bring").click()
        assert "전원 보드" not in names(sheet)
        sheet.keyboard.press("Escape")
    sheet.on("dialog", lambda dialog: dialog.accept())
    sheet.evaluate(f"location.hash='{page_of}'")
    expect(sheet.locator(".state em", has_text=changed).first).to_be_visible()


def test_unknown_save(sheet, db):
    """서버는 저장했는데 중간에서 까닭 없는 5xx를 주면 저장하지 못했다고 하지 않는다."""
    def lost(route):
        route.fetch()
        route.fulfill(status=504, body="<html>")

    pick(sheet, "제어 보드")
    sheet.route("**/specs", lost, times=1)
    sheet.locator(".save").click()
    expect(sheet.locator(".specTools [role=status]")).to_have_text("저장 결과를 확인하지 못했습니다. 사양서 목록을 새 탭에서 확인해 주세요.")
    assert db.execute("SELECT count(*) FROM spec_sheet").fetchone() == (1,)


def test_list(sheet, db):
    """사양 탭은 등록한 사양서의 목록이다. 찾고, 상태로 거르고, 상세와 새 사양서로 오간다."""
    pick(sheet, "제어 보드", "전원 보드")
    sheet.locator(".save").click()
    publish(sheet)
    expect(sheet.locator("h1")).to_contain_text("사양서 W-")
    number = db.execute("SELECT number FROM spec_sheet").fetchone()[0]
    sheet.get_by_role("link", name="← 사양서 목록").click()
    sheet.locator("#newSpec").click()
    expect(sheet).to_have_url(re.compile("#specs/new$"))
    sheet.locator(".bring").click()
    pick(sheet, "센서 보드")
    sheet.locator(".save").click()
    publish(sheet)
    process.scan(db, {"text": number[:-1] + "2", "process": "P1"}, record=app.record)
    sheet.locator("#specNav").click()
    expect(sheet.locator("h1")).to_have_text("사양서 목록 2")
    rows = sheet.locator("#list tr")
    made, entered = db.execute("SELECT made::text,(SELECT to_char(entered AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD HH24:MI') FROM process_place) FROM spec_sheet LIMIT 1").fetchone()
    expect(rows.nth(1).locator("td")).to_have_text([number[:-1] + "2", "다른 고객", "센서 보드", "2층 · 1 mm", "2027-01-20", made, f"{process.PROCESSES['P1']} {entered}", "진행…"])
    expect(rows.nth(2).locator("td")).to_have_text([number, "테스트 전자", "제어 보드 외 1개", "4층 · 1.6 mm", "2027-02-10", made, "—", "등록…"])
    search = sheet.locator(".search input")
    for words, found in (("0001", 1), ("전원", 1), ("다른 고객", 1), ("so-", 2), ("없는 말", 0)):
        search.fill(words)
        expect(sheet.locator("#list td:first-child")).to_have_count(found)
    search.fill("")
    sheet.locator(".filter", has_text="진행").click()
    expect(sheet.locator("#list td:first-child")).to_have_text([number[:-1] + "2"])


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_recall(sheet, web, db):
    """사유를 적어 회수하면 모델이 대기로 돌아가고, 양식은 남아 발주를 지워도 보인다. 종이에는 회수한 것임이 보인다."""
    pick(sheet, "센서 보드")
    field(sheet, "panels").fill("12")
    sheet.locator(".save").click()
    publish(sheet)
    expect(sheet.locator("h1")).to_contain_text("사양서 W-")
    process.scan(db, {"text": db.execute("SELECT number FROM spec_sheet").fetchone()[0], "process": "P1"}, record=app.record)
    sheet.reload()
    expect(sheet.locator(".specPlace")).to_contain_text("진행")
    late = sheet.context.browser.new_page()
    late.goto(f"{web}/#specs/1")
    expect(late.locator(".save")).to_be_disabled()
    sheet.locator("[data-spec]").click()
    sheet.get_by_role("menuitem", name="회수").click()
    dialog = sheet.locator("#cancelDialog")
    expect(dialog).to_contain_text("넣은 모델 1개가 수주 대기로 돌아갑니다. 회수는 되돌릴 수 없고, 현장에 있는 종이는 따로 거두어야 합니다.")
    expect(dialog.locator("label")).to_have_text("회수 사유")
    dialog.locator("textarea").fill("<b>고객</b> 취소")
    dialog.get_by_role("button", name="사양서 회수").click()
    expect(sheet.locator(".specPlace")).to_contain_text("멈춘 공정 " + process.PROCESSES["P1"])
    assert db.execute("SELECT status,sheet_id FROM order_model WHERE spec->>'name'='센서 보드'").fetchone() == ("대기", None)
    why = sheet.locator('[data-why="spec/1"]')
    expect(why).to_be_focused()
    why.click()
    expect(dialog.locator("p:visible")).to_have_text("<b>고객</b> 취소")
    sheet.keyboard.press("Escape")
    expect(sheet.locator("[data-spec],[data-key]")).to_have_count(0)
    expect(sheet.locator(".specOrders")).to_contain_text("대기 1")
    # 먼저 열어 둔 화면의 저장은 거절되고 적은 값은 남는다.
    expect(late.locator(".save")).to_be_disabled()
    db.execute("DELETE FROM order_model WHERE order_id=2")
    db.execute("DELETE FROM sales_order WHERE id=2")
    sheet.goto("about:blank")
    sheet.goto(f"{web}/#specs?state=회수")
    expect(sheet.locator("#list td:nth-child(n+7)")).to_have_text([process.PROCESSES["P1"] + " 에서 멈춤", "회수"])
    sheet.locator("#list td a").click()
    expect(sheet.locator(".specModels td").first).to_have_text("센서 보드")
    expect(sheet.locator(".save")).to_be_disabled()
    sheet.goto("about:blank")
    sheet.goto(f"{web}/#specs/1/print")
    expect(sheet.locator("#papers .recallMark")).to_contain_text("회수")
    # 현장에 남은 종이를 찾거나 찍어도 알린다.
    sheet.goto("about:blank")
    sheet.goto(f"{web}/#process")
    for button, note in (("찾기", "회수한 사양서입니다. 공정에 넣지 마세요."), ("기록", "회수한 사양서입니다. 공정에 넣지 마세요. (회수한 시각")):
        if button == "기록":
            sheet.locator(".scanPanel select").select_option("P2")
        sheet.locator(".scanForm input").fill(db.execute("SELECT number FROM spec_sheet").fetchone()[0])
        sheet.locator(".scanForm button", has_text=button).click()
        expect(sheet.locator(".scanResult > div")).to_contain_text(note)
    assert db.execute("SELECT count(*) FROM process_place").fetchone() == (0,)


def test_permissions(sheet, db):
    """조회만 하는 사용자는 양식을 고치지 못하고 보기만 한다. 사양서 권한만 있어도 저장과 삭제가 된다."""
    pick(sheet, "제어 보드", "센서 보드")
    sheet.locator(".save").click()
    expect(sheet.locator("h1")).to_contain_text("초안 #")
    status, save, bring = sheet.locator(".specTools [role=status]"), sheet.locator(".save"), sheet.locator(".bring")
    seen = lambda: db.execute("SELECT version,head->'cells'->>'panels',(SELECT count(*) FROM business_history) FROM spec_sheet").fetchone()  # noqa: E731
    rights = {"specifications"}
    with serve("/", "독자", identity.ALL_PERMISSIONS - {"specifications"}) as reader, serve("/", "편집자", rights) as editor:
        for page in ("#specs/new", "#specs/1"):  # noqa: F402
            sheet.goto("about:blank")
            sheet.goto(reader + page)
            expect(status).to_contain_text("조회 전용입니다.")
            expect(sheet.locator(".specPaper")).to_be_visible()
            expect(sheet.locator(".specPaper :is([contenteditable], [data-key], select, button)")).to_have_count(0)
            expect(bring).to_be_disabled()
            expect(save).to_be_disabled()
        expect(sheet.locator(".specModels td").first).to_have_text("제어 보드")
        expect(sheet.locator("[data-spec]")).to_have_count(0)
        sheet.get_by_role("link", name="← 사양서 목록").click()
        expect(sheet.locator("#newSpec")).to_be_disabled()
        expect(sheet.locator("#list td")).to_have_count(8)
        expect(sheet.locator("[data-spec]")).to_have_count(0)
        sheet.locator("#list td a").first.click()
        sheet.get_by_role("button", name="사양서 삭제 영향 조회").click()
        expect(sheet.locator("#deleteDialog")).to_be_visible()
        expect(sheet.locator(".confirmDelete")).to_have_count(0)
        sheet.keyboard.press("Escape")
        expect(sheet.locator(".view")).to_be_disabled()
        with sheet.expect_response("**/specs") as refused:
            sheet.evaluate("""fetch('./specs',{method:'POST',body:JSON.stringify({sheet:1,version:1,action:'issue'})})""")
        assert refused.value.status == 403
        before = seen()

        sheet.goto(editor + "#specs/1")
        field(sheet, "panels").fill("12")
        # 열어 둔 사이 권한이 없어지면 저장하지 않고, 적은 값은 남아 권한이 돌아온 뒤 저장한다.
        rights.clear()
        save.click()
        expect(status).to_contain_text("권한이 없습니다")
        expect(field(sheet, "panels")).to_have_text("12")
        assert seen() == before
        rights.add("specifications")
        save.click()
        expect(status).to_have_text("저장했습니다.")
        assert seen() == (before[0] + 1, "12", before[2] + 1)
        remove, messages = sheet.get_by_role("button", name="사양서 삭제"), []
        sheet.on("dialog", lambda dialog: (messages.append(dialog.message), dialog.accept()))
        remove.click()
        rights.clear()
        with sheet.expect_event("dialog"):
            sheet.locator(".confirmDelete").click()
        expect(sheet.locator("#deleteDialog")).to_be_hidden()
        assert "권한이 없습니다" in messages[0] and seen() == (before[0] + 1, "12", before[2] + 1)
        rights.add("specifications")
        remove.click()
        sheet.locator(".confirmDelete").click()
        expect(sheet.locator("h1")).to_have_text("사양서 목록 0")
    assert db.execute("SELECT count(*) FROM spec_sheet").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM order_model WHERE sheet_id IS NOT NULL").fetchone() == (0,)


def pasted(page):  # noqa: F811
    """[내역 복사]로 넣은 것을 붙여 넣어 읽는다. 줄마다 (글자, 엑셀 서식) 36칸, 탭으로 나눈 글, 알린 글."""
    page.locator(".copyRows").click()
    said = page.locator(".specTools [role=status]").inner_text()
    page.evaluate("""() => {
        const box = document.body.appendChild(document.createElement('textarea'))
        box.addEventListener('paste', event => {
            event.preventDefault()
            window.took = [event.clipboardData.getData('text/html'), event.clipboardData.getData('text/plain')]
            box.remove()
        })
        box.focus()
    }""")
    page.keyboard.press("Control+V")
    rows, text = page.evaluate("""() => [[...new DOMParser().parseFromString(took[0], 'text/html').querySelectorAll('tr')].map(row =>
        [...row.cells].map(cell => [cell.textContent, cell.getAttribute('style').match(/mso-number-format:'(.*?)'/)?.[1] || ''])), took[1]]""")
    return rows, text, said


def test_copy_rows(sheet, db):
    """화면에 보이는 값을 정해진 36칸으로 복사한다. 수로 읽힐 이름은 글자로 두고, 빈칸은 이름으로 알린다."""
    day = db.execute("SELECT to_char(created AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD') FROM order_model WHERE id=1").fetchone()[0]
    db.execute("INSERT INTO mail(id,sender,sender_address,title,body) OVERRIDING SYSTEM VALUE VALUES (50,'<b>김</b> 담당','Kim@example.test','발주','보드')")
    db.execute("INSERT INTO order_mail(order_id,mid) VALUES (1,50)")
    db.execute("""UPDATE order_model SET spec=spec||'{"width":50,"height":40,"kit_width":160,"kit_height":90.5,"note":"첫 줄\\n둘째","silk_bottom":null}' WHERE id=1""")
    db.execute("""UPDATE order_model SET spec=spec||'{"width":30,"height":20}' WHERE id=2""")
    db.execute("""UPDATE order_model SET spec=spec||'{"array_cols":1,"array_rows":1,"array_none":false,"psr_top":null,"psr_bottom":null}' WHERE id=4""")
    sheet.reload()
    expect(sheet.locator(".copyRows")).to_be_disabled()
    expect(sheet.locator(".copyRows + .bring")).to_be_visible()
    sheet.locator(".bring").click()
    pick(sheet, "제어 보드", "전원 보드", "센서 보드")
    field(sheet, "name", 0).fill("0012")
    field(sheet, "name", 2).fill("SEP-21")
    field(sheet, "quantity", 0).fill("1,300")
    field(sheet, "due", 1).fill("협의")
    field(sheet, "thickness").fill("1.55")
    field(sheet, "company").fill("고친 상호")
    # 내역 복사는 발행된 모델로만 한다.
    expect(sheet.locator(".copyRows")).to_be_disabled()
    sheet.once("dialog", lambda dialog: dialog.accept())
    sheet.locator('[data-line="2"] .drop').click()
    field(sheet, "thickness").fill("1.55")
    expect(sheet.locator(".copyRows")).to_be_disabled()
    # 고객사 이름도 발행 시점을 쓴다.
    # 담당자는 발주에 적힌 것이다. 보낸 주소로 저장한 담당자가 있어도 쓰지 않는다.
    db.execute("UPDATE sales_order SET party=party||'{\"person\":\"최 부장\"}' WHERE id=1")
    db.execute("INSERT INTO customer_contact(customer_id,name,address) VALUES (1,'김 과장','kim@example.test'), (2,'다른 담당','kim@example.test')")
    sheet.locator(".save").click()
    publish(sheet)
    rows, _, said = pasted(sheet)
    assert [row[6][0] for row in rows] == ["고친 상호"] * 2
    assert [(row[7][0], row[9][0], row[14][0]) for row in rows] == [("최 부장", db.execute("SELECT number FROM spec_sheet").fetchone()[0], "1.55")] * 2
    assert said == "2줄을 복사했습니다."
    # 발행한 뒤에 발주를 고쳐도 그대로다. 발행 자료가 없는 옛 사양서만 발주에 적힌 담당자, 보낸 사람 차례로 찾고 다른 고객사에 저장한 이름은 쓰지 않는다.
    for person, publication, shown in (("박 과장", "publication", "최 부장"), ("박 과장", "NULL", "박 과장"), ("", "NULL", "김 과장")):
        db.execute("UPDATE sales_order SET party=party||jsonb_build_object('person',%s::text) WHERE id=1", (person,))
        db.execute(f"UPDATE spec_sheet SET publication={publication}")
        sheet.reload()
        assert [row[7][0] for row in pasted(sheet)[0]] == [shown] * 2
    # 발행 전에는 내역 복사도 할 수 없다.
    sheet.goto(f"{sheet.base}/#specs/new")
    expect(sheet.locator(".copyRows")).to_be_disabled()


def test_copied_contact(sheet, db, monkeypatch):
    """담당자를 적지 않은 발주는 빈칸이다. 발행 자료가 없는 옛 사양서는 이은 메일이 없으면 모델을 불러온 견적서 리비전의 담당자다. 조회만 하는 사람도 복사한다."""
    eid = app.create_estimate(db, {"customer": 1})
    head = db.execute("SELECT sheet FROM quote WHERE id=%s", (eid,)).fetchone()[0]
    for revision, person in ((1, "앞 담당"), (2, "뒤 담당")):
        head["head"]["person"] = person
        db.execute("INSERT INTO quote_revision(quote_id,revision,sheet) VALUES (%s,%s,%s)", (eid, revision, Jsonb(head)))
    db.execute("UPDATE order_model SET estimate_id=%s,revision=1 WHERE id=1", (eid,))
    spec, quantity, due = db.execute("SELECT spec,quantity,due_date::text FROM order_model WHERE id=1").fetchone()
    with db.transaction():
        app.save_spec(db, {"head": {"cells": {"layers": "4"}, "manual": []}, "rows": [
            {"model": 1, "cells": {"name": "제어 보드"}, "seen": {"spec": spec, "quantity": quantity, "due_date": due}}]})
        app.save_spec(db, dict(sheet=1, version=1, action="issue"))
    monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor(identity.DEFAULT_USER.actor_id, "사용자", set()))
    for person in ("", "앞 담당"):
        sheet.goto("about:blank")
        sheet.goto(f"{sheet.base}/#specs/1")
        rows, _, _ = pasted(sheet)
        assert [rows[0][i][0] for i in (7, 10, 13)] == [person, "제어 보드", "4"]
        db.execute("UPDATE spec_sheet SET publication=NULL")


def pdf_text(data):
    """PDF에 찍힌 글. 글꼴마다 든 글자표(ToUnicode)로 코드를 글자로 바꾼다. 코드의 길이도 글꼴마다 다르다."""
    objects = {int(n): body for n, body in re.findall(rb"(?:^|\n)(\d+) 0 obj\s(.*?)\nendobj", data, re.S)}
    fonts, texts = {}, []

    def stream(key, body):
        owner = objects[int(re.search(rb"/%s (\d+) 0 R" % key, body)[1])]
        raw = re.search(rb"stream\r?\n(.*?)\r?\nendstream", owner, re.S)[1]
        return zlib.decompress(raw) if b"FlateDecode" in owner.split(b"stream", 1)[0] else raw

    def letters(font):
        cmap, table = stream(b"ToUnicode", objects[font]), {}
        for block in re.findall(rb"beginbfchar(.*?)endbfchar", cmap, re.S):
            table.update((int(code, 16), bytes.fromhex(text.decode()).decode("utf-16-be")) for code, text in re.findall(rb"<(\w+)>\s*<(\w+)>", block))
        for block in re.findall(rb"beginbfrange(.*?)endbfrange", cmap, re.S):
            for first, last, text in re.findall(rb"<(\w+)>\s*<(\w+)>\s*<(\w+)>", block):
                table.update((code, chr(int(text, 16) + code - int(first, 16))) for code in range(int(first, 16), int(last, 16) + 1))
        return len(re.search(rb"begincodespacerange\s*<(\w+)>", cmap)[1]), table

    for page in (body for body in objects.values() if re.search(rb"/Type\s*/Page\b", body)):
        named = dict(re.findall(rb"/(\w+) (\d+) 0 R", re.search(rb"/Font\s*<<(.*?)>>", page, re.S)[1]))
        for name, codes in re.findall(rb"/(\w+) [\d.]+ Tf|<([0-9A-Fa-f]+)>", stream(b"Contents", page)):
            if name:
                font = int(named[name])
                size, table = fonts[font] = fonts.get(font) or letters(font)
            else:
                texts += [table.get(int(codes[i:i + size], 16), "?") for i in range(0, len(codes), size)]
    return "".join(texts)


def test_full_page(sheet, db):
    """모든 칸을 채운 모델 30개가 맑은 고딕으로 한 장에 들어가고, 머리글과 흔한 값은 낱말 가운데에서 나뉘지 않는다."""
    if not has_malgun(sheet):
        pytest.skip("맑은 고딕이 없어 한 장에 들어가는지 확인하지 못했다. 글꼴이 있는 곳에서 돌린다.")
    sheet.keyboard.press("Escape")
    cells = {"name": "PCB-MAIN-REV2 (0412)", "pcs_size": "120.5*80.5", "array": "10*10", "kit_size": "250.5*300", "quantity": "100,000", "kit": "10,000", "cu_outer": "1/3oz",
             "psr_top": "무광검정", "psr_bottom": "GREEN", "silk_top": "WHITE", "silk_bottom": "BLACK", "finish": "무연납", "due": "2026-12-29"}
    db.execute("INSERT INTO spec_sheet(number,made,head,rows) VALUES ('W-1','2026-12-29',%s,%s)",
               (Jsonb({"cells": {}, "manual": []}), Jsonb([{"model": 1, "cells": cells}] * 30)))
    paper = sheet.context.browser.new_page(device_scale_factor=2)
    paper.goto(f"{sheet.base}/#specs/1/print")
    expect(paper.locator(".specModels tbody tr")).to_have_count(30)
    expect(paper.locator("#papers")).to_be_visible()
    assert len(re.findall(rb"/Type\s*/Page\b", paper.pdf(prefer_css_page_size=True))) == 1
    paper.emulate_media(media="print")
    # 낱말마다 한 줄인지 본다. 머리글은 두 줄까지 쓴다.
    assert paper.evaluate("""() => [...document.querySelectorAll('.specModels :is(th,tbody tr:first-child td)')].filter(cell => {
      const node=cell.firstChild
      return [...node.data.matchAll(/\\S+/g)].some(({index,0:word}) => {
        const range=document.createRange()
        range.setStart(node,index)
        range.setEnd(node,index+word.length)
        return new Set([...range.getClientRects()].map(box => Math.round(box.top))).size>1
      })||cell.scrollWidth>cell.clientWidth
    }).map(cell => cell.textContent)""") == []


def test_print(sheet, db):
    """고친 것을 저장한 뒤 새 탭에 A4 세로로 연다. 모델 30개는 한 장이고 더 많으면 잘리지 않고 이어진다."""
    view = sheet.locator(".view")
    expect(view).to_be_disabled()
    pick(sheet, "제어 보드", "<b>긴</b>")
    field(sheet, "special").fill("한 줄\n<i>둘째</i> 줄")
    field(sheet, "name", 0).fill("MAINBOARD-CONTROLLER-REV-C2_20261223_통신 모듈을 포함한 이름")
    sheet.locator(".save").click()
    publish(sheet)
    with sheet.expect_popup() as opened:
        view.click()
    paper = opened.value
    expect(paper.locator(".specHead")).to_contain_text("<i>둘째</i>")
    expect(paper.locator('.specModels td').first).to_have_text("MAINBOARD-CONTROLLER-REV-C2_20261223_통신 모듈을 포함한 이름")
    expect(paper.locator(".specPaper").locator("[contenteditable],select,button")).to_have_count(0)
    assert paper.title() == f"사양서_{db.execute('SELECT number FROM spec_sheet').fetchone()[0]}_테스트 전자"
    expect(paper.locator("#papers")).to_be_visible()

    def pages():
        data = paper.pdf(prefer_css_page_size=True)
        assert re.findall(rb"/MediaBox \[0 0 (\d+)[.\d]* (\d+)", data)[0] == (b"594", b"841")
        assert not paper.evaluate("""() => [...document.querySelectorAll('.specPaper :is(td,th)')]
            .filter(cell => cell.scrollWidth > cell.clientWidth + 1 || cell.scrollHeight > cell.clientHeight + 1).map(cell => cell.textContent)""")
        return len(re.findall(rb"/Type\s*/Page\b", data))

    assert pages() == 1
    # 양식 길이 회귀는 메타데이터가 없는 종전 발행본의 다양한 크기로 검사한다.
    db.execute("UPDATE spec_sheet SET publication=NULL")
    for count, expected in ((30, 1), (70, 2)):
        db.execute("""UPDATE spec_sheet SET head='{"cells":{},"manual":[]}',
                      rows=(SELECT jsonb_agg(jsonb_build_object('model',1,'cells',jsonb_build_object('name','보드 '||n))) FROM generate_series(1,%s) n)""", (count,))
        paper.reload()
        expect(paper.locator(".specModels tbody tr")).to_have_count(count)
        expect(paper.locator("#papers")).to_be_visible()
        assert pages() == expected
    # 특이사항이 한 장보다 길어도 빠지는 줄 없이 다음 장으로 이어진다. 한글 글꼴이 없는 곳에서도 읽을 수 있게 영문으로 적는다.
    printed = []
    for lines in (0, 60, 120):
        db.execute("UPDATE spec_sheet SET head=%s,rows=rows#>'{0}'||'[]'::jsonb", (Jsonb({"cells": {"special": "\n".join(["NOTE50"] * lines)}, "manual": []}),))
        paper.reload()
        expect(paper.locator(".specHead")).to_be_visible()
        printed.append((pdf_text(paper.pdf(prefer_css_page_size=True)).count("NOTE50"), pages()))
    counts, sheets = zip(*printed)
    assert counts == (0, 60, 120) and sheets[0] == 1 and sheets == tuple(sorted(sheets)) and sheets[2] > 1
    # 발행 후에는 버전이 달라져도 원본 출력만 제공한다.
    expect(sheet.locator(".save")).to_be_disabled()
    paper.close()


def test_qr(sheet, db):
    """저장한 사양서의 화면과 PDF에 작지번호만 담은 QR이 있다. PDF를 그림으로 바꿔 읽는다."""
    image = sheet.locator(".specPaper img")
    pick(sheet, "제어 보드")
    expect(image).to_have_count(0)
    sheet.locator(".save").click()
    publish(sheet)
    expect(sheet.locator("h1")).to_contain_text("사양서 W-")
    number = db.execute("SELECT number FROM spec_sheet").fetchone()[0]
    ready = "img => img.decode().then(() => true)"
    watch_print = "() => { window.print = () => { document.title = '인쇄함' } }"
    assert image.evaluate(ready)
    with sheet.expect_popup() as opened:
        sheet.locator(".view").click()
    paper = opened.value
    assert paper.locator(".specPaper img").evaluate(ready)
    paper.evaluate(watch_print)
    expect(paper.locator("#papers")).to_be_visible()
    data = paper.pdf(prefer_css_page_size=True)
    paper.locator(".printBar button").first.click()
    expect(paper).to_have_title("인쇄함")
    # QR을 받지 못했으면 인쇄하지 않고 알린다.
    paper.route("**/spec-qr/*", lambda route: route.abort())
    paper.reload()
    expect(paper.locator(".specPaper img")).to_have_count(1)
    paper.evaluate(watch_print)
    messages = []
    paper.on("dialog", lambda dialog: (messages.append(dialog.message), dialog.accept()))
    paper.locator(".printBar button").first.click()
    expect(paper.locator(".printBar button").first).to_be_enabled()
    paper.wait_for_function("()=>document.title!=='인쇄함'")
    expect(paper).not_to_have_title("인쇄함")
    sheet.wait_for_timeout(200)
    assert "QR을 불러오지 못했습니다" in messages[0]

    # 읽는 프로그램이 없으면 여기서 건너뛴다. pip install pypdfium2 pillow zxing-cpp
    pdfium, reader = pytest.importorskip("pypdfium2"), pytest.importorskip("zxingcpp")
    (found,) = reader.read_barcodes(pdfium.PdfDocument(data)[0].render(scale=200 / 72).to_pil())
    assert found.text == number
    # 여백을 뺀 무늬의 한 변이 15mm 이상이다.
    corner = found.position
    assert (corner.top_right.x - corner.top_left.x) / 200 * 25.4 >= 14.9


def test_long_names_wrap(sheet, db):
    db.execute("UPDATE order_model SET spec=spec||%s::jsonb WHERE spec->>'name'='제어 보드'", ('{"name": "' + "A1B2C3D4E5" * 9 + '"}',))
    sheet.set_viewport_size({"width": 1500, "height": 900})
    sheet.reload()
    sheet.locator(".bring").click()
    expect(sheet.locator(".waitingModels")).to_contain_text("A1B2C3")
    assert sheet.locator("#finder .found").evaluate("el => el.scrollWidth <= el.clientWidth")


def test_draft_issue_reprint(sheet, db):
    sheet.on("dialog", lambda dialog: dialog.accept())
    pick(sheet, "제어 보드")
    field(sheet, "special").fill("초안 검토")
    sheet.locator(".save").click()
    expect(sheet.locator("h1")).to_contain_text("초안 #")
    expect(sheet.locator(".view")).to_be_disabled()
    sheet.reload()
    expect(field(sheet, "special")).to_have_text("초안 검토")
    sheet.get_by_text("발행 · 투입", exact=True).click()
    expect(sheet.locator("h1")).to_contain_text("사양서 W-")
    for _ in range(2):
        with sheet.expect_popup() as opened:
            sheet.locator(".view").click()
        paper = opened.value
        expect(paper.locator("#papers")).to_be_visible()
        expect(paper.locator(".specHead")).to_contain_text("초안 검토")
        assert paper.pdf(prefer_css_page_size=True).startswith(b"%PDF")
        paper.close()


def test_external_editor_keeps_newer_input(sheet, monkeypatch, db):
    """서버 편집기는 현재 머리와 모델 값을 읽고 완료 직전까지 같은 화면일 때만 값을 적용한다."""
    from backend.common.publication import Extension, Registry

    def panel(document, value, button):
        cells = document["head"]["cells"]
        if button == "취소":
            return None
        if button == "금지":
            return {"fields": {"model": 999}}
        if button == "오류":
            raise RuntimeError
        return {"fields": {"panels": str(int(cells["panels"])+1)}, "value": {"layout": cells["special"]}}

    layout = Extension(fields=("panels",), buttons=("취소", "금지", "오류", "검토"),
                       editor=panel, validate=lambda document, own, issue: None)
    config = Registry(modules={"layout": layout}, required={"issue": ("layout",)})
    # 실제 시작 구성을 바꿔 다시 연다.
    original = app.create_app
    monkeypatch.setattr(app, "create_app", lambda *args, **kwargs: original(*args, **kwargs, documents={"spec": config}))
    with serve("/", "담당", {"specifications"}) as address:
        sheet.goto(address+"#specs/new")
        sheet.locator(".bring").click()
        pick(sheet, "제어 보드")
        field(sheet, "panels").fill("12")
        field(sheet, "special").fill("저장 전 배치")
        region = sheet.locator(".specTools fieldset")
        for action in ("취소", "금지", "오류"):
            with sheet.expect_response("**/editor/layout"):
                region.get_by_text(action, exact=True).click()
            expect(field(sheet, "panels")).to_have_text("12")
        pending = []
        sheet.route("**/editor/layout", lambda route: pending.append(route), times=1)
        region.get_by_text("검토", exact=True).click()
        wait_for(sheet, pending)
        field(sheet, "panels").fill("19")
        with sheet.expect_response("**/editor/layout"):
            pending[0].continue_()
        expect(field(sheet, "panels")).to_have_text("19")
        region.get_by_text("검토", exact=True).click()
        expect(field(sheet, "panels")).to_have_text("20")
        sheet.locator(".save").click()
        expect(sheet.locator("h1")).to_contain_text("초안 #")
        assert db.execute("SELECT extensions#>>'{layout,value,layout}' FROM spec_sheet").fetchone() == ("저장 전 배치",)
        publish(sheet)
        with sheet.expect_popup() as opened:
            sheet.locator(".view").click()
        expect(opened.value.locator("#papers")).to_be_visible()


def test_coordinates_only(sheet, db, monkeypatch):
    from backend.common.publication import Extension, Registry
    from test_late_reply import hold, settle

    def edit(document, own, button):
        if button != "취소":
            return {"value": {"points": [2 if button == "이동" else 1]}}

    module = Extension(editor=edit, buttons=("처음", "이동", "취소"), validate=lambda *args: None)
    original = app.create_app
    config = Registry(modules={"drawing": module})
    monkeypatch.setattr(app, "create_app", lambda *args, **kw: original(*args, **kw, documents={"spec": config}))
    with serve("/", "담당", {"specifications"}) as address:
        sheet.goto(address+"#specs/new")
        sheet.locator(".bring").click()
        pick(sheet, "제어 보드")
        tools = sheet.locator(".specTools")
        save = tools.locator(".save")

        def click(title):
            with sheet.expect_response("**/editor/drawing"):
                tools.get_by_text(title, exact=True).click()
            settle(sheet)

        save.click()
        expect(sheet.locator("h1")).to_contain_text("초안 #")
        db.execute("""UPDATE spec_sheet SET extensions=extensions||'{"other":{"version":3,"value":7}}'::jsonb""")
        sheet.reload()
        expect(save).to_be_disabled()
        click("취소")
        expect(save).to_be_disabled()
        pending = []
        sheet.route("**/editor/drawing", lambda route: pending.append(route), times=1)
        tools.get_by_text("이동", exact=True).click()
        wait_for(sheet, pending)
        click("취소")
        pending[0].continue_()
        settle(sheet)
        expect(save).to_be_disabled()
        click("처음")
        expect(save).to_be_enabled()
        click("이동")
        assert db.execute("SELECT extensions#>'{drawing,value,points}' FROM spec_sheet").fetchone() == (None,)
        sheet.route("**/specs", lambda route: route.fulfill(status=409, json={"message": "재시도 필요"}), times=1)
        save.click()
        expect(tools).to_contain_text("재시도 필요")
        expect(save).to_be_enabled()
        save.click()
        expect(save).to_be_disabled()
        expect(tools).to_contain_text("저장했습니다.")
        sheet.reload()
        expect(save).to_be_disabled()
        click("이동")
        expect(save).to_be_disabled()
        assert db.execute("SELECT extensions FROM spec_sheet").fetchone()[0] == {
            "drawing": {"version": 1, "value": {"points": [2]}}, "other": {"version": 3, "value": 7}}

        sheet.on("dialog", lambda dialog: dialog.accept())
        issue = tools.get_by_text("발행 · 투입", exact=True)
        move = tools.get_by_text("이동", exact=True)
        click("처음")
        for button in (save, issue):
            # 편집 응답이 저장·발행 요청과 재조회 사이에 늦게 돌아온다.
            edits = hold(sheet, "**/editor/drawing")
            writes = hold(sheet, "**/specs")
            move.click()
            wait_for(sheet, edits)
            button.click()
            wait_for(sheet, writes)
            expect(move).to_be_disabled(timeout=1000)
            expect(save).to_be_disabled()
            expect(issue).to_be_disabled()
            with sheet.expect_response("**/editor/drawing"):
                edits[0].continue_()
            settle(sheet)
            expect(save).to_be_disabled()
            if button is save:
                assert writes[0].request.post_data_json["extensions"] == {"drawing": {"points": [1]}}
                writes[0].continue_()
                expect(tools).to_contain_text("저장했습니다.")
            else:
                writes[0].fulfill(status=409, json={"message": "발행 재시도"})
                expect(tools).to_contain_text("발행 재시도")
                expect(move).to_be_enabled()
                expect(issue).to_be_enabled()
                expect(save).to_be_disabled()
                sent = []
                sheet.on("request", lambda req: sent.append(req) if req.method=="POST" and req.url.endswith("/specs") else None)
                sheet.route("**/products", lambda route: route.abort(), times=1)
                with sheet.expect_response("**/specs") as issued:
                    issue.click()
                assert issued.value.status == 204
                expect(tools).to_contain_text("발행했습니다.", timeout=2000)
                assert sheet.evaluate("document.querySelector('.specPaper').inert")
                for control in (issue, save, move, tools.get_by_text("초안 취소", exact=True)):
                    expect(control).to_be_disabled()
                tools.get_by_text("다시 조회", exact=True).click()
                expect(sheet.locator("h1")).to_contain_text("사양서 W-")
                assert len(sent) == 1
        assert db.execute("SELECT publication#>'{extensions,drawing,value,points}' FROM spec_sheet").fetchone() == ([1],)
