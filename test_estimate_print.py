"""견적서 보기와 PDF. 저장한 견적서와 리비전을 A4 가로 쪽으로 나누어 보인다."""
import re

import pytest

import app

expect = pytest.importorskip("playwright.sync_api").expect

from test_estimate import change, row, save  # noqa: E402
from test_product_dialog import page  # noqa: E402,F401

pytestmark = pytest.mark.browser
both = pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
COMBO = ["array", "kit_size", "kit"]


@pytest.fixture
def paper(page, web, db):  # noqa: F811
    """견적서 1은 견적요청 없이 고객사 1로 만든 빈 견적서다."""
    app.create_estimate(db, {"customer": 1})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def visit(route, ready="#papers .paper"):
        page.goto("about:blank")
        page.goto(f"{web}/#print/{route}")
        expect(page.locator(ready).first).to_be_visible()

    page.visit = visit
    yield page
    assert not errors


def pdf_pages(paper):
    data = paper.pdf(prefer_css_page_size=True)
    sizes = re.findall(rb"/MediaBox \[0 0 (\d+)[.\d]* (\d+)", data)
    assert set(sizes) == {(b"841", b"594")}  # A4 가로
    return len(re.findall(rb"/Type\s*/Page\b", data))


def check_pages(paper, rows):
    """몇 쪽이든 지키는 것. 줄은 빠짐없이 한 번씩 나오고 첫 쪽에만 머리와 합계, 마지막 쪽에만 조건 표가 있다. 쪽 수를 돌려준다."""
    pages = paper.evaluate("""()=>[...document.querySelectorAll('#papers>.paper')].map(p=>({
        lines:[...p.querySelectorAll('[data-line]')].map(tr=>+tr.dataset.line),
        tall:p.getBoundingClientRect().height,wide:p.scrollWidth-p.clientWidth,
        below:p.getBoundingClientRect().bottom-Math.max(...[...p.querySelectorAll('table')].map(t=>t.getBoundingClientRect().bottom)),
        head:p.querySelectorAll('h3,.sheetHead,.sheetTotal').length,terms:p.querySelectorAll('.sheetTerms').length,
        titles:p.querySelectorAll('.sheetItems thead').length,items:p.querySelectorAll('.sheetItems').length,
        no:p.querySelector('.pageNo')?.textContent}))""")
    count = len(pages)
    assert [line for shown in pages for line in shown["lines"]] == list(range(len(rows)))
    assert [shown["head"] for shown in pages] == [3] + [0] * (count - 1)
    assert [shown["terms"] for shown in pages] == [0] * (count - 1) + [1]
    assert all(shown["titles"] == shown["items"] == bool(shown["lines"]) for shown in pages) or not rows
    assert [shown["no"] for shown in pages] == ([None] if count == 1 else [f"{n} / {count}" for n in range(1, count + 1)])
    # 넘친 쪽은 종이보다 길어진다. 아래 여백까지 표가 내려가지 않는다.
    assert len({round(shown["tall"]) for shown in pages}) == 1 and all(shown["wide"] <= 0 and shown["below"] > 20 for shown in pages)
    where = {line: n for n, shown in enumerate(pages) for line in shown["lines"]}
    for r, line in enumerate(rows):
        if line["merged"]:
            assert where[r] == where[r - 1], f"{r + 1}번 줄이 위 줄과 다른 쪽에 있다"
    return count


@both
def test_one_page(paper, db):
    rows = [row(model="제어 <b>보드</b>", array="2*3", pcs=1200, price=1000, pcs_size="100*80", cu_inner="1oz", note="첫 줄\n둘째 줄"),
            row(model="통신", pcs=200, price=170, combo=1, own="2*1", kit_size="180*40"),
            row(COMBO, model="센서", pcs=100, price=7, combo=1, own="무"),
            row(model="운송비", amount=30000, manual=["amount"], fee=True, memo="양식에 넣지 않는 메모")]
    save(db, rows, date="2027-01-02", company="검사 <전자>", person="합성 담당", contact="01000000000", valid_days="15", notice="빨간 안내\n둘째 줄")
    number, = db.execute("SELECT number FROM estimate").fetchone()
    paper.visit(1)
    assert paper.title() == "견적서_검사 <전자>_2027-01-02"
    bar = paper.locator(".printBar")
    expect(bar.locator("b")).to_have_text(number)
    expect(bar.locator("em")).to_have_text("작성중")
    sheet = paper.locator(".paper")
    expect(sheet).to_have_count(1)
    for key, text in (("date", "2027-01-02"), ("company", "검사 <전자>"), ("person", "합성 담당"), ("contact", "010-0000-0000"),
                      ("notice", "빨간 안내\n둘째 줄"), ("valid", "작성일로부터 15일")):
        expect(sheet.locator(f"[data-head={key}]")).to_have_text(text)
    # 1200×1000 + 200×170 + 100×7 + 30000
    expect(sheet.locator(".sheetTotal td")).to_have_text(["일백이십육만사천칠백", "₩1,264,700"])
    lines = sheet.locator(".sheetItems tbody tr")
    expect(lines).to_have_count(10)
    expect(lines.nth(0).locator("td")).to_have_text(
        ["1", "제어 <b>보드</b>", "", "", "", "", "1oz", "", "", "", "", "2*3", "100*80", "", "1,200", "200", "1,000", "1,200,000", "첫 줄\n둘째 줄"])
    expect(lines.nth(1).locator("[data-key=model]")).to_have_text("통신(KIT당 2 PCS)")
    expect(lines.nth(1).locator("[data-key=array]")).to_have_attribute("rowspan", "2")
    expect(lines.nth(1).locator("[data-key=array]")).to_have_text("2종조합")
    expect(lines.nth(2).locator("[data-key=kit]")).to_have_count(0)
    # 조합은 한 번만 세고 비용 줄도 번호가 있다.
    expect(lines.locator("td:first-child")).to_have_text(["1", "2", "", "3"] + [""] * 6)
    expect(lines.nth(3).locator("[data-key=type]")).to_have_text("비용")
    text = sheet.inner_text()
    assert number not in text and "양식에 넣지 않는 메모" not in text
    assert check_pages(paper, rows) == pdf_pages(paper) == 1
    paper.emulate_media(media="print")
    expect(bar).to_be_hidden()
    expect(sheet).to_be_visible()
    paper.emulate_media(media="screen")
    paper.evaluate("window.print=()=>{document.title='인쇄함'}")
    bar.locator("button").click()
    assert paper.title() == "인쇄함"
    # 다른 화면으로 가면 제목과 종이 방향이 돌아온다.
    paper.evaluate("location.hash='estimates'")
    expect(paper.locator("#app h1")).to_contain_text("견적서 목록")
    assert not paper.title().startswith("견적서_")
    assert "landscape" not in paper.locator("#app").inner_html()


def pairs(values, sign="/"):
    return [*values, *(first + sign + second for first in values for second in values if first != second)]


FINISHES = ["HASL", "무연납", "금도금", "OSP", "TIN"]
# 화면에서 고르거나 흔히 적는 값. 두 값을 붙여 적는 칸은 붙인 것까지 본다.
VALUES = {
    "type": ["신규", "반복", "수정"], "material": ["FR-4", "High-TG", "할로겐", "로저스", "테프론"], "layers": ["2", "16"], "thickness": ["1.6", "0.25", "1.55"],
    "cu_inner": ["Hoz", "1oz", "2oz"], "cu_outer": ["1/3oz", "Hoz", "1oz", "3oz"], "psr": pairs(["GREEN", "유광검정", "무광검정", "파랑"]),
    "silk": [*pairs(["흰색", "검정", "노랑"]), "WHITE", "BLACK"], "finish": [*FINISHES, *(name + "+단자금" for name in FINISHES)], "array": ["무", "1*2", "10*10"],
    "pcs_size": ["50*40", "120.5*80", "250*300"], "kit_size": ["50*40", "120.5*80", "250*300"], "pcs": ["1,000", "100,000"], "kit": ["1,000", "100,000"],
    "price": ["1,200", "125,000", "1,250,000"], "amount": ["1,200,000", "12,500,000", "125,000,000"]}


def value_rows():
    """VALUES를 칸마다 위에서부터 채운 줄. 금액은 적은 값 그대로 찍는다."""
    lines = [{key: values[n] for key, values in VALUES.items() if n < len(values)} for n in range(max(map(len, VALUES.values())))]
    for line in lines:
        line.setdefault("pcs", "1")
        line.setdefault("price", "1")
    return [row((), ["amount"] if "amount" in line else (), model=f"보드 {n}", **line) for n, line in enumerate(lines)]


def test_where_values_break(paper, db):
    """붙인 값은 / 와 + 뒤에서만 줄을 바꾸게 표시한다. 너비는 글꼴마다 달라 여기서는 표시와 너비의 합만 본다. 적힌 글과 화면의 표는 그대로다."""
    typed = "<GREEN&/빈칸없이아주길게적은값이라칸을넘을수있는값"
    save(db, [*value_rows(), row(model="보드/가+나", pcs=1, price=1, psr=typed, note="특이/사항")])
    change(db, "complete")
    paper.visit(1)
    widths = paper.locator(".paper").first.locator(".sheetItems col").evaluate_all("cols => cols.map(col => parseFloat(col.style.width))")
    assert len(widths) == 19 and round(sum(widths), 6) == 100
    for key, sign in (("psr", "/"), ("silk", "/"), ("finish", "+")):
        cells = paper.locator(f".paper [data-key={key}]:not(:empty)")
        texts = [*VALUES[key], *([typed] if key == "psr" else [])]
        expect(cells).to_have_text(texts)
        assert cells.evaluate_all("cells => cells.map(cell => [...cell.childNodes].map(node => node.data ?? node.tagName))") == [
            text.replace(sign, sign + "\n").replace("\n", "\nWBR\n").split("\n") for text in texts]
        assert set(cells.evaluate_all("cells => cells.map(cell => getComputedStyle(cell).wordBreak)")) == {"keep-all"}
    # 직접 적은 긴 값은 칸을 넘지 않는다. 모델명과 특이사항은 어디서나 나뉜다.
    assert paper.locator(".paper [data-key=psr]", has_text="빈칸없이").evaluate("cell => cell.scrollWidth <= cell.clientWidth")
    words = paper.locator(".paper .words:not(:empty)")
    assert set(words.evaluate_all("cells => cells.map(cell => getComputedStyle(cell).wordBreak + cell.children.length)")) == {"normal0"}
    paper.evaluate("location.hash='estimates/1'")
    expect(paper.locator(".paper")).to_have_count(0)
    expect(paper.locator(".sheetItems [data-key=psr]").first).to_have_text("GREEN")
    assert paper.locator(".sheetItems [data-key=psr]").first.evaluate("cell => getComputedStyle(cell).wordBreak") == "normal"
    expect(paper.locator(".sheetItems :is([data-key=psr],[data-key=silk],[data-key=finish]) wbr")).to_have_count(0)


def test_values_fit(paper, db):
    """맑은 고딕으로 인쇄하면 고를 수 있는 값, 1억 원대의 금액, 조합의 ARRAY, 표의 머리글이 낱말 가운데에서 나뉘지 않는다."""
    if not paper.evaluate("""() => new FontFace('probe','local("Malgun Gothic")').load().then(() => true, () => false)"""):
        pytest.skip("맑은 고딕이 없어 칸의 너비를 확인하지 못했다. 글꼴이 있는 곳에서 돌린다.")
    save(db, [*value_rows(), *(row(COMBO if n else (), model=f"조합 {n}", pcs=10, price=1, combo=1, own="무") for n in range(12))])
    address = paper.url.split("#")[0]
    # 화면의 배율이 1이면 글자를 화소에 맞춰 넓히는 환경이 있다. 종이에는 그런 맞춤이 없으므로 배율을 높여 잰다.
    sharp = paper.context.browser.new_page(device_scale_factor=2)
    sharp.goto(f"{address}#print/1")
    expect(sharp.locator("#papers .paper").first).to_be_visible()
    sharp.emulate_media(media="print")
    expect(sharp.locator(".paper [data-key=array]", has_text="12종조합")).to_have_count(1)
    assert sharp.evaluate("""() => [...document.querySelectorAll('.paper .sheetItems :is(thead th,tbody td:not(.words))')].filter(cell => {
      const cut=[...cell.childNodes].filter(node => node.nodeType===3).some(node => {
        const range=document.createRange()
        range.selectNodeContents(node)
        return new Set([...range.getClientRects()].map(box => Math.round(box.top))).size>1
      })
      return cut||cell.scrollWidth>cell.clientWidth
    }).map(cell => cell.textContent)""") == []


def test_empty_values(paper, db):
    """단가가 없으면 합계를 비우고, 유효기간을 적지 않기로 하면 그 칸도 비운다."""
    for head, valid in (({"valid_days": "3"}, "작성일로부터 3일"), ({"valid_days": "3", "valid_off": True}, ""), ({"valid_days": "", "valid_off": False}, "")):
        save(db, [row(model="보드", pcs=3)], date="", contact="합성 연락처", **head)
        paper.visit(1)
        expect(paper.locator("[data-head=valid]")).to_have_text(valid)
    expect(paper.locator(".sheetTotal td")).to_have_text(["", "₩"])
    expect(paper.locator("[data-head=contact]")).to_have_text("합성 연락처")
    assert paper.title() == "견적서_테스트 전자"
    save(db, [])
    paper.visit(1)
    expect(paper.locator(".sheetItems tbody tr")).to_have_count(10)
    assert check_pages(paper, []) == 1


@both
def test_many_pages(paper, db):
    """60줄. 두세 줄씩 조합하거나 단가를 병합해 어느 쪽 끝에도 이어진 줄이 걸리게 한다."""
    rows = []
    for tag in range(1, 13):
        rows += [row(COMBO if i else (), model=f"조합 {tag}-{i}", pcs=10, price=3, combo=tag, own="무") for i in range(3)]
        rows += [row(["price", "amount"] if i else (), model=f"병합 {tag}-{i}", array="무", pcs=10, **({} if i else {"price": 5})) for i in range(2)]
    save(db, rows)
    paper.visit(1)
    count = check_pages(paper, rows)
    assert count > 1 and pdf_pages(paper) == count
    expect(paper.locator(".sheetTotal td").nth(1)).to_have_text("₩1,680")  # 12 × (3 × 30 + 50)
    # 한 쪽보다 긴 조합은 나누고, 이어진 쪽에서 병합한 칸을 비워 둔다.
    long = [row(COMBO if i else (), model=f"조합 {i}", pcs=10, combo=1, own="무") for i in range(60)]
    save(db, long)
    paper.visit(1)
    count = check_pages(paper, [{"merged": []}] * 60)
    assert count > 1 and pdf_pages(paper) == count
    shared = paper.locator(".sheetItems tbody [data-key=array]")
    expect(shared).to_have_text(["60종조합"] + [""] * (paper.locator(".sheetItems").count() - 1))


def test_every_length(paper, db):
    """한 쪽에서 두 쪽으로, 두 쪽에서 세 쪽으로 넘어가는 줄 수에서도 넘치거나 빠지지 않는다."""
    counts = []
    for length in range(12, 46):
        rows = [row(model=f"보드 {n}", pcs=1, price=1) for n in range(length)]
        save(db, rows)
        paper.visit(1)
        counts.append(check_pages(paper, rows))
        assert paper.locator(".sheetItems tbody tr").count() == length
    assert counts == sorted(counts) and {1, 2, 3} <= set(counts)


@both
def test_revisions(paper, db):
    save(db, [row(model="처음", pcs=1, price=100)], company="처음 회사")
    change(db, "complete")
    change(db, "revise")
    save(db, [row(model="고친 것", pcs=1, price=200)], company="고친 회사")
    number, = db.execute("SELECT number FROM estimate").fetchone()
    for route, title, state, model, total in (("1/1", number + " 리비전 1", None, "처음", "₩100"), ("1", number, "작성중", "고친 것", "₩200")):
        paper.visit(route)
        expect(paper.locator(".printBar b")).to_have_text(title)
        expect(paper.locator(".printBar em")).to_have_text([state] if state else [])
        expect(paper.locator(".sheetItems [data-key=model]").first).to_have_text(model)
        expect(paper.locator(".sheetTotal td").nth(1)).to_have_text(total)
        assert paper.title().startswith(f"견적서_{model.split()[0]} 회사_")
        # 완료하지 않은 견적서라는 안내는 화면에만 있고 종이에는 없다.
        note = paper.locator(".printBar .note")
        expect(note).to_have_text(["아직 완료하지 않은 견적서입니다. 고객에게 보내기 전에 완료해 주세요."] if state else [])
        expect(paper.locator("#papers")).not_to_contain_text("완료하지 않은")
        if state:
            paper.emulate_media(media="print")
            expect(note).to_be_hidden()
            paper.emulate_media(media="screen")


def test_not_found(paper, db, kit_estimate):
    """없는 번호와 리비전, 표가 없는 이전 키트 견적서는 찾을 수 없다고 알린다."""
    for route in ("99", "1/1", "글", str(kit_estimate)):
        paper.visit(route, ready="#app .empty")
        expect(paper.locator("#app .empty")).to_contain_text("견적서를 찾을 수 없습니다.")
        expect(paper.locator("#papers")).to_have_count(0)
    paper.locator("#app .empty a").click()
    expect(paper.locator("#app h1")).to_contain_text("견적서 목록")
