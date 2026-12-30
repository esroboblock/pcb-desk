"""견적서 보기와 PDF. 저장한 견적서와 리비전을 A4 가로 쪽으로 나누어 보인다."""
import re
from contextlib import contextmanager
from itertools import product
from pathlib import Path

import pytest

import app
from conftest import has_malgun

expect = pytest.importorskip("playwright.sync_api").expect

from test_estimate import change, finish_reanalysis, row, save  # noqa: E402
from test_product_dialog import page  # noqa: E402,F401

pytestmark = pytest.mark.browser
both = pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
COMBO = ["array", "kit_size", "kit"]


@pytest.fixture
def paper(page, web, db):  # noqa: F811
    """인쇄할 견적서는 견적요청 없이 고객사 1로 만든 빈 견적서다."""
    page.eid = app.create_estimate(db, {"customer": 1})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def visit(route, ready="#papers .paper"):
        page.goto("about:blank")
        if ready.startswith("#papers") and "/" not in str(route):
            route = f"{route}/1"
        page.goto(f"{web}/#quote-print/{route}")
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
    assert max(shown["tall"] for shown in pages) - min(shown["tall"] for shown in pages) < 1 and all(shown["wide"] <= 0 and shown["below"] > 20 for shown in pages)
    where = {line: n for n, shown in enumerate(pages) for line in shown["lines"]}
    for r, line in enumerate(rows):
        if line["merged"]:
            assert where[r] == where[r - 1], f"{r + 1}번 줄이 위 줄과 다른 쪽에 있다"
    return count

def published_example(db, rows, *, eid, **head):
    """페이지 나눔은 단가를 모르는 과거 발행본도 처리한다. 미발행 양식을 출력 경로에 넘기지 않는다."""
    save(db, rows, eid=eid, **head)
    db.execute("""UPDATE quote SET number=coalesce(number,'OLD-'||id) WHERE id=%s""", (eid,))
    db.execute("""INSERT INTO quote_revision(quote_id,revision,sheet)
                  SELECT id,1,sheet FROM quote WHERE id=%s
                  ON CONFLICT(quote_id,revision) DO UPDATE SET sheet=excluded.sheet""", (eid,))


@both
def test_one_page(paper, db):
    rows = [row(model="제어 <b>보드</b>", array="2*3", pcs=1200, price=1000, pcs_size="100*80", cu_inner="1oz", note="첫 줄\n둘째 줄"),
            row(model="통신", pcs=200, price=170, combo=1, own="2*1", kit_size="180*40"),
            row(COMBO, model="센서", pcs=100, price=7, combo=1, own="무"),
            row(model="운송비", amount=30000, manual=["amount"], fee=True, memo="양식에 넣지 않는 메모")]
    published_example(db, rows, eid=paper.eid, date="2027-01-02", company="검사 <전자>", person="합성 담당", contact="01000000000", valid_days="15", notice="빨간 안내\n둘째 줄")
    number, = db.execute("SELECT number FROM quote WHERE id=%s", (paper.eid,)).fetchone()
    paper.visit(paper.eid)
    assert paper.title() == "견적서_검사 <전자>_2027-01-02"
    bar = paper.locator(".printBar")
    expect(bar.locator("b")).to_have_text(number+" R1")
    expect(bar.locator("em")).to_have_count(0)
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
    bar.locator("button").first.click()
    expect(paper).to_have_title("인쇄함")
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
    published_example(db, [*value_rows(), row(model="보드/가+나", pcs=1, price=1, psr=typed, note="특이/사항")], eid=paper.eid)
    paper.visit(paper.eid)
    widths = paper.locator(".paper").first.locator(".sheetItems col").evaluate_all("cols => cols.map(col => parseFloat(col.style.width))")
    assert len(widths) == 19 and abs(sum(widths) - 100) < .001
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
    paper.evaluate(f"location.hash='quote/{paper.eid}'")
    expect(paper.locator(".paper")).to_have_count(0)
    expect(paper.locator(".sheetItems [data-key=psr]").first).to_have_text("GREEN")
    assert paper.locator(".sheetItems [data-key=psr]").first.evaluate("cell => getComputedStyle(cell).wordBreak") == "normal"
    expect(paper.locator(".sheetItems :is([data-key=psr],[data-key=silk],[data-key=finish]) wbr")).to_have_count(0)


def test_values_fit(paper, db):
    """맑은 고딕으로 인쇄하면 고를 수 있는 값, 1억 원대의 금액, 조합의 ARRAY, 표의 머리글이 낱말 가운데에서 나뉘지 않는다."""
    if not has_malgun(paper):
        pytest.skip("맑은 고딕이 없어 칸의 너비를 확인하지 못했다. 글꼴이 있는 곳에서 돌린다.")
    published_example(db, [*value_rows(), *(row(COMBO if n else (), model=f"조합 {n}", pcs=10, price=1, combo=1, own="무") for n in range(12))], eid=paper.eid)
    address = paper.url.split("#")[0]
    # 화면의 배율이 1이면 글자를 화소에 맞춰 넓히는 환경이 있다. 종이에는 그런 맞춤이 없으므로 배율을 높여 잰다.
    sharp = paper.context.browser.new_page(device_scale_factor=2)
    sharp.goto(f"{address}#quote-print/{paper.eid}")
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


# 모델명과 크기 칸을 좁히기 전의 너비(%)
FORMER = [3, 12, 3.5, 4.5, 3.5, 3.5, 3.5, 3.5, 4, 4.5, 5.5, 5.5, 7, 7, 4.5, 4.5, 5.5, 7, 7.5]


@contextmanager
def drawn_with(paper, widths):
    """칸을 다시 나누지 않고 sheet.js에 적힌 너비 하나로만 그린다. widths가 비었으면 나누는 것만 뺀다. 쪽 수와 줄 나눔을 견줄 때 쓴다."""
    source = Path("frontend/estimates/sheet.js").read_text()
    mark, line = ("function sheetPages(host,sheet){\n", f"return drawPages(host,sheet,{widths}).count") if widths else ("function sharedWidths(table){\n", "return []")
    assert source.count(mark) == 1
    paper.route("**/estimates/sheet.js*", lambda route: route.fulfill(content_type="text/javascript", body=source.replace(mark, f"{mark}  {line}\n")))
    yield
    paper.unroute("**/estimates/sheet.js*")


def shown(paper, db, rows):
    """저장하고 인쇄 화면을 연다. 미리보기의 쪽 수와 PDF의 쪽 수가 같은지 보고, 쪽 수와 칸의 너비(%)를 돌려준다."""
    published_example(db, rows, eid=paper.eid)
    paper.visit(paper.eid)
    pages = check_pages(paper, rows)
    assert pages == pdf_pages(paper)
    tables = paper.locator(".paper .sheetItems").evaluate_all("tables => tables.map(table => [...table.querySelectorAll('col')].map(col => parseFloat(col.style.width)))")
    assert all(widths == tables[0] for widths in tables) and (tables[0] == FORMER or abs(sum(tables[0]) - 100) < .001)
    return pages, tables[0]


def lines(paper, where):
    return paper.locator(where).evaluate_all("""cells => cells.map(cell => {
      const range=document.createRange()
      range.selectNodeContents(cell)
      return new Set([...range.getClientRects()].filter(box => box.width).map(box => Math.round(box.top))).size
    })""")


def most_rows(paper, db):
    """값이 모두 한 줄이면 한 장에 들어가는 가장 많은 줄. 12줄은 어느 글꼴에서나 들어간다."""
    return next(n for n in range(12, 40) if shown(paper, db, [row(model="보드", pcs=1, price=1)] * (n + 1))[0] == 2)


def narrowed_values(paper, db):
    """좁힌 칸마다 전의 너비에는 들어가고 지금 너비에는 들어가지 않는 값. 글꼴이 달라도 같은 것을 보게 화면에서 재어 만든다.
    1화소 남짓만 좁힌 칸은 그런 값이 없는 글꼴이 있어 만들 수 있을 때만 넣는다."""
    rooms = []
    for widths in ("printWidths", "formerWidths"):
        with drawn_with(paper, widths):
            shown(paper, db, [row(model="보드", pcs=1, price=1)])
            rooms.append(paper.locator(".sheetItems tbody tr").first.locator("td").evaluate_all("""cells => cells.map(cell => {
              cell.innerHTML='<div></div>'
              return [cell.dataset.key,cell.firstChild.getBoundingClientRect().width]
            })"""))
    values = dict(paper.evaluate("""rooms => {
      const probe=document.createElement('i')
      probe.style='font:12px '+getComputedStyle(document.querySelector('.paper')).fontFamily+';position:absolute;white-space:nowrap'
      document.body.append(probe)
      const wide=text=>(probe.textContent=text,probe.getBoundingClientRect().width)
      // 줄이 바뀔 자리가 없는 글자만 쓴다. 글자마다 재어 합이 두 너비 사이에 드는 것을 찾고, 고른 글을 다시 재어 확인한다. 경계에 붙은 것은 브라우저가 어림해 줄이 달라질 수 있어 쓰지 않는다.
      const letters=[...'MA1ri'].map(letter=>[letter,wide(letter.repeat(20))/20])
      function find(now,before,text,sum,[[letter,size],...rest]){
        for(let n=Math.floor((before-sum)/size);n>=0;n--){
          const longer=text+letter.repeat(n),total=sum+size*n
          if(total>now&&wide(longer)>now&&wide(longer)<=before)return longer
          const found=rest.length?find(now,before,longer,total,rest):''
          if(found)return found
        }
        return ''
      }
      const found=rooms.map(([key,now,before])=>[key,find(now+.1,before-.1,'',0,letters)])
      probe.remove()
      return found
    }""", [[key, now, before] for (key, now), (_, before) in zip(*rooms) if key and now < before]))
    needed = {"model", "type", "layers", "cu_inner", "finish", "pcs_size", "kit_size"}
    assert needed <= {key for key, value in values.items() if value}, values
    return {key: value for key, value in values.items() if value}


def test_narrow_columns_stay_on_one_page(paper, db):
    """칸을 좁히기 전에 한 줄이던 값은 그 칸을 다시 넓혀 한 줄로 둔다. 그래서 한 장이던 견적서는 그대로 한 장이다."""
    for key, count in product(("pcs_size", "kit_size"), (10, 12)):
        rows = [row(model=f"PCB-{n}", pcs=n, price=1000, **{key: "120.5*80.5"}) for n in range(1, count + 1)]
        pages, widths = shown(paper, db, rows)
        assert pages == 1 and widths != FORMER, (key, count)
    most, revealed = most_rows(paper, db), []
    for key, value in narrowed_values(paper, db).items():
        rows = [row(**{"model": "보드", key: value}, pcs=1, price=1)] * most
        cells = f".paper [data-key={key}]:not(:empty)"
        with drawn_with(paper, "formerWidths"):
            assert shown(paper, db, rows)[0] == 1 and set(lines(paper, cells)) == {1}, key
        with drawn_with(paper, "printWidths"):
            first, base = shown(paper, db, rows)
            assert set(lines(paper, cells)) == {2}, key
        pages, widths = shown(paper, db, rows)
        assert pages == 1 and widths != FORMER, key
        # 두 줄이어도 한 장에 들어가는 글꼴이면 너비를 바꾸지 않는다.
        assert widths == base if first == 1 else set(lines(paper, cells)) == {1}, key
        revealed += [key] if first > 1 else []
    assert revealed


def test_room_goes_to_long_values(paper, db):
    """한 장을 넘칠 때만 값보다 넓은 칸에서 남는 자리를 나눈다. 값의 칸부터 한 줄이 될 만큼 주고 모델명과 특이사항에는 남는 만큼 준다."""
    base, most, narrowed = shown(paper, db, [])[1], most_rows(paper, db), narrowed_values(paper, db)
    name, size = narrowed["model"], {"pcs_size": narrowed["pcs_size"]}
    # 한 장에 들어가면 이름과 크기가 두 줄이어도 너비를 바꾸지 않는다.
    assert shown(paper, db, [row(model=name, pcs=1, price=1, **size)] * 4) == (1, base)
    assert set(lines(paper, ".paper :is([data-key=model],[data-key=pcs_size]):not(:empty)")) == {2}
    pages, widths = shown(paper, db, [row(model=name, pcs=1, price=1, **size)] * most)
    assert pages == 1 and set(lines(paper, ".paper .sheetItems tbody td:not(:empty)")) == {1}
    assert widths[1] > base[1] and widths[12] > base[12] and all(now <= before for c, (now, before) in enumerate(zip(widths, base)) if c not in (1, 12))
    # 줄을 나누어 적은 특이사항은 그대로 나뉘고 가장 긴 줄만큼만 받는다.
    longest = shown(paper, db, [row(model=name, pcs=1, price=1, note="임피던스 50옴 관리함")] * most)[1]
    noted = shown(paper, db, [row(model=name, pcs=1, price=1, note="납기 전에 연락\n임피던스 50옴 관리함")] * most)[1]
    assert noted == longest and noted[-1] > base[-1] and set(lines(paper, ".paper [data-key=note]:not(:empty)")) == {2}
    # 한 줄이 될 만큼 줄 수 없는 값에는 주지 않고 모델명에 준다.
    long = "가나다라마바사아자차카타파하" * 7
    _, widths = shown(paper, db, [row(model=name, pcs=1, price=1, material=long)] * most)
    assert widths[3] <= base[3] and widths[1] > base[1]
    # 여러 장이거나 조합과 병합한 칸이 있어도 다른 칸의 줄은 늘지 않고 머리글도 칸을 넘지 않는다.
    rows = [*value_rows(), *(row(COMBO if n % 3 else (), pcs=10, price=1, combo=n // 3 + 1, own="무") for n in range(12))]
    for index, line in enumerate(rows):
        line["cells"].update(model=f"가나다라 12V 전원 제어 보드 REV2 ({index}차)", note="임피던스 50옴 관리, 납기 전에 연락")
    others = ".paper .sheetItems :is(tbody td:not([data-key=model],[data-key=note]),#papers .paper:first-child th)"
    with drawn_with(paper, "printWidths"):
        shown(paper, db, rows)
        before = lines(paper, others)
    _, widths = shown(paper, db, rows)
    now = lines(paper, others)
    assert widths != base and len(now) == len(before) > 300 and all(a <= b for a, b in zip(now, before))
    assert paper.locator(".paper th").evaluate_all("cells => cells.every(cell => cell.scrollWidth <= cell.clientWidth)")


def test_never_more_pages(paper, db):
    """줄이 낮아지면 나뉘던 조합이 통째로 다음 쪽으로 넘어갈 수 있다. 그래도 처음 너비나 칸을 좁히기 전의 너비로 그린 때보다 쪽이 늘지 않는다."""
    name = "가나다라 12V 전원 제어 보드 REV2 (2차)"
    wide = {"model": name, "note": "임피던스 50옴 관리, 납기 전에 연락", "psr": "유광검정/무광검정", "silk": "흰색/검정", "finish": "무연납+단자금"}
    choices = ("printWidths", "formerWidths", *(f"drawPages(host,sheet,printWidths).shared[{n}]" for n in (0, 1)))
    counts = []
    for cells, length in ((wide, 9), (wide, 13), (wide, 18), *(({"model": name * 2, "material": "FR-4 High-TG 할로겐 프리 자재"}, n) for n in (10, 13))):
        published_example(db, [row(COMBO if n else (), pcs=1, price=1, combo=1, own="무", **{**cells,"model":str(n)+cells.get("model","")}) for n in range(length)], eid=paper.eid)
        paper.visit(paper.eid)
        pages = paper.locator(".paper").count()
        assert pages == pdf_pages(paper)
        drawn = []
        for widths in choices:
            with drawn_with(paper, widths):
                paper.visit(paper.eid)
                drawn.append(paper.locator(".paper").count())
        counts.append((pages, *drawn))
    assert all(pages == min(drawn) for pages, *drawn in counts), counts
    # 어느 너비가 나은지는 글꼴에 달렸다. 맑은 고딕에서는 다시 나눈 것과 모델명부터 준 것이 나은 자료가 하나씩은 있다.
    if has_malgun(paper):
        assert any(pages < min(first, former) for pages, first, former, *_ in counts) and any(pages < short for pages, _, _, short, _ in counts), counts
    # 다시 나누어도 쪽이 줄지 않으면 전의 너비로 그린다. 쪽 수가 같으면 처음 너비를 쓴다.
    most = most_rows(paper, db)
    crowded = [[row(**{"model": "보드", key: value}, pcs=1, price=1)] * most for key, value in narrowed_values(paper, db).items()]
    with drawn_with(paper, "printWidths"):
        crowded = next(rows for rows in crowded if shown(paper, db, rows)[0] > 1)
    with drawn_with(paper, None):
        assert shown(paper, db, crowded) == (1, FORMER)
        pages, widths = shown(paper, db, [row(model="보드", pcs=1, price=1)] * (most + 1))
        assert pages == 2 and widths != FORMER


def test_empty_values(paper, db):
    """단가가 없으면 합계를 비우고, 유효기간을 적지 않기로 하면 그 칸도 비운다."""
    for head, valid in (({"valid_days": "3"}, "작성일로부터 3일"), ({"valid_days": "3", "valid_off": True}, ""), ({"valid_days": "", "valid_off": False}, "")):
        published_example(db, [row(model="보드", pcs=3)], eid=paper.eid, date="", contact="합성 연락처", **head)
        paper.visit(paper.eid)
        expect(paper.locator("[data-head=valid]")).to_have_text(valid)
    expect(paper.locator(".sheetTotal td")).to_have_text(["", "₩"])
    expect(paper.locator("[data-head=contact]")).to_have_text("합성 연락처")
    assert paper.title() == "견적서_테스트 전자"
    published_example(db, [], eid=paper.eid)
    paper.visit(paper.eid)
    expect(paper.locator(".sheetItems tbody tr")).to_have_count(10)
    assert check_pages(paper, []) == 1


@both
def test_many_pages(paper, db):
    """60줄. 두세 줄씩 조합하거나 단가를 병합해 어느 쪽 끝에도 이어진 줄이 걸리게 한다."""
    rows = []
    for tag in range(1, 13):
        rows += [row(COMBO if i else (), model=f"조합 {tag}-{i}", pcs=10, price=3, combo=tag, own="무") for i in range(3)]
        rows += [row([*COMBO, "price", "amount"] if i else (), model=f"병합 {tag}-{i}", combo=tag+12, own="무", pcs=10, **({} if i else {"price": 5})) for i in range(2)]
    published_example(db, rows, eid=paper.eid)
    paper.visit(paper.eid)
    count = check_pages(paper, rows)
    assert count > 1 and pdf_pages(paper) == count
    expect(paper.locator(".sheetTotal td").nth(1)).to_have_text("₩1,680")  # 12 × (3 × 30 + 50)
    # 한 쪽보다 긴 조합은 나누고, 이어진 쪽에서 병합한 칸을 비워 둔다.
    long = [row(COMBO if i else (), model=f"조합 {i}", pcs=10, combo=1, own="무") for i in range(60)]
    published_example(db, long, eid=paper.eid)
    paper.visit(paper.eid)
    count = check_pages(paper, [{"merged": []}] * 60)
    assert count > 1 and pdf_pages(paper) == count
    shared = paper.locator(".sheetItems tbody [data-key=array]")
    expect(shared).to_have_text(["60종조합"] + [""] * (paper.locator(".sheetItems").count() - 1))


def test_every_length(paper, db):
    """한 쪽에서 두 쪽으로, 두 쪽에서 세 쪽으로 넘어가는 줄 수에서도 넘치거나 빠지지 않는다."""
    counts = []
    for length in range(12, 46):
        rows = [row(model=f"보드 {n}", pcs=1, price=1) for n in range(length)]
        published_example(db, rows, eid=paper.eid)
        paper.visit(paper.eid)
        counts.append(check_pages(paper, rows))
        assert paper.locator(".sheetItems tbody tr").count() == length
    assert counts == sorted(counts) and {1, 2, 3} <= set(counts)


@both
def test_revisions(paper, db):
    save(db, [row(model="처음", pcs=1, price=100)], eid=paper.eid, company="처음 회사")
    finish_reanalysis(db, paper.eid)
    change(db, "complete", paper.eid)
    change(db, "revise", paper.eid)
    save(db, [row(model="고친 것", pcs=1, price=200)], eid=paper.eid, company="고친 회사")
    number, = db.execute("SELECT number FROM quote WHERE id=%s", (paper.eid,)).fetchone()
    # 초안만 바뀌었으므로 직접 주소로 열어도 발행본 R1만 출력한다.
    for route in (f"{paper.eid}/1", str(paper.eid)):
        paper.visit(route)
        expect(paper.locator(".printBar b")).to_have_text(number+" R1")
        expect(paper.locator(".sheetItems [data-key=model]").first).to_have_text("처음")
        expect(paper.locator(".sheetTotal td").nth(1)).to_have_text("₩100")
        assert paper.title().startswith("견적서_처음 회사_")
    paper.visit(f"{paper.eid}/2", ready="#app .empty")
    expect(paper.locator("#papers")).to_have_count(0)


def test_not_found(paper, db, kit_estimate):
    """없는 번호와 리비전, 표가 없는 이전 키트 견적서는 찾을 수 없다고 알린다."""
    for route in ("99", f"{paper.eid}/1", "글", str(kit_estimate)):
        paper.visit(route, ready="#app .empty")
        expect(paper.locator("#app .empty")).to_contain_text("견적서를 찾을 수 없습니다.")
        expect(paper.locator("#papers")).to_have_count(0)
    paper.locator("#app .empty a").click()
    expect(paper.locator("#app h1")).to_contain_text("견적서 목록")


@both
def test_published_legacy_price_print_survives_new_prices(paper, db):
    """이관 전 비조합 병합 단가가 있는 R1의 내용과 모양은 새 가격으로 R2를 발행해도 그대로다."""
    from psycopg.types.json import Jsonb

    legacy = [
        row(manual=["kit", "amount"], model="구형 A", kit=100, price=5000, amount=500000),
        row(["price", "amount"], manual=["kit"], model="구형 B", kit=100),
    ]
    save(db, [row(model="구형 A", pcs=100, price=5000)], eid=paper.eid)
    finish_reanalysis(db, paper.eid)
    change(db, "complete", paper.eid)
    # 이미 발행했던 문서의 구조를 재현한다. 옛 발행본에는 가격 행 ID가 없다.
    db.execute("""UPDATE quote_revision SET publication=NULL,sheet=jsonb_build_object('head',sheet->'head','rows',%s::jsonb)
                  WHERE quote_id=%s AND revision=1""", (Jsonb(legacy), paper.eid))

    def printed():
        paper.visit(f"{paper.eid}/1")
        assert check_pages(paper, legacy) == pdf_pages(paper) == 1
        expect(paper.locator(".sheetTotal td").nth(1)).to_have_text("₩500,000")
        expect(paper.locator(".sheetItems tbody [data-key=price]")).to_have_attribute("rowspan", "2")
        return paper.locator("#papers").screenshot()

    first = printed()
    change(db, "revise", paper.eid)
    latest = save(db, [row(model="수정", pcs=n, price=300) for n in (100, 500, 1000)], eid=paper.eid)
    assert len({line["price_id"] for line in latest}) == 3
    finish_reanalysis(db, paper.eid)
    change(db, "complete", paper.eid)
    paper.visit(f"{paper.eid}/2")
    expect(paper.locator(".sheetTotal td").nth(1)).to_have_text("₩480,000")
    assert printed() == first
