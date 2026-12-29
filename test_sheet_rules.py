"""견적서 표의 계산이 서버(sheet.py)와 화면(sheet.js)에서 같은지 같은 표를 넣어 견준다.

서버는 자동으로 계산하는 칸을 받지 않고 다시 계산하므로, 둘이 다르면 저장한 뒤 값이 바뀐다."""
import random
from copy import deepcopy

import pytest

from backend.estimates import sheet

pytest.importorskip("playwright.sync_api")

from test_estimate import combo_rows, row  # noqa: E402
from test_product_dialog import page  # noqa: E402,F401

pytestmark = pytest.mark.browser

COMBO = ["array", "kit_size", "kit"]
PRICE = ["price", "amount"]
SAFE = 9007199254740991  # 화면이 정수로 정확히 다루는 가장 큰 수


def fee(**cells):
    return row(manual=["amount"] if "amount" in cells else [], fee=True, **cells)


TABLES = {
    "빈 표": [],
    "빈 줄 사이의 줄": [row(), row(model="가", pcs=1, price=2), row(), row(memo="확인"), row()],
    "수량과 단가": [row(array="2*3", pcs=201, price=1000), row(array="무", pcs=3, price=5), row(pcs=12, price=5)],
    "KIT만 적은 줄": [row(array="무", kit=200, price=1000, manual=["kit"]), row(array="2*3", kit=7, price=10, manual=["kit"])],
    "수량과 KIT를 함께 적은 줄": [row(array="2*3", pcs=12, kit=9, price=3, manual=["kit"])],
    "빈칸": [row(array="2*3", pcs=12), row(array="2*3", price=12), row(model="가"), row(kit_size="1*1")],
    "콤마, 원, 단위": [row(array="무", pcs="1,200 EA", price="₩1,000원"), row(array="무", pcs="30개", price="1 000"),
                  row(array="무", pcs="30pcs", price="1,0,0,0")],
    "읽지 못하는 글": [row(array="무", pcs="1,20", price=5), row(array="무", pcs="약 10", price=5), row(array="무", pcs=3, price="별도 협의"),
                 row(array="가로 2", pcs=3, price=5), row(array="무", pcs="1.5", price=5), row(array="무", pcs=3, price="-5")],
    "소수로 적은 ARRAY": [row(array="2.0*3.00", pcs=13, price=5), row(array="2.5*3", pcs=13, price=5), row(array="2 × 3", pcs=13),
                     row(array="2X3", pcs=13), row(array="2*3*4", pcs=13)],
    "0": [row(array="0*3", pcs=10, price=5), row(array="무", pcs=0, price=5), row(array="무", pcs=10, price=0),
          row(array="무", kit="0", price=5, manual=["kit"])],
    "아주 큰 수": [row(array="무", pcs=SAFE, price="9" * 30), row(array="무", pcs=SAFE + 1, price=1), row(array="무", pcs=1, price="9" * 31),
               row(array="94906265*94906265", pcs=SAFE), row(array="94906267*94906267", pcs=SAFE), row(array="1*2", pcs=SAFE)],
    "앞에 0을 붙인 수": [row(array="02*03", pcs="007", price="0050")],
    "직접 적은 공급가액": [row(pcs=201, price=1000, amount=190000, manual=["amount"]), row(amount="협의", manual=["amount"]),
                   row(array="무", pcs=3, kit=99, price=5, amount=1)],
    "별도 비용": [row(array="무", pcs=3, price=5), fee(model="운송비", amount=50000), fee(model="금형비"), fee(model="할인", amount="1,000원")],
    "조합": combo_rows(price=5000),
    "KIT를 직접 적은 조합": combo_rows(kit=120, kit_size="180*40", price=10, manual=["kit"]),
    "ARRAY를 직접 적은 조합": combo_rows(array="합판", manual=["array"]),
    "개수를 모르는 조합": [combo_rows()[0], row(COMBO, model="통신", pcs=100, combo=1, own="미정")],
    "단가를 병합한 조합": [combo_rows(price=5000)[0], row(COMBO + PRICE, model="통신", pcs=100, combo=1, own="1*1")],
    "이어진 두 조합": combo_rows(price=1) + [{**line, "combo": 2} for line in combo_rows(price=2)],
    "단가 병합": [row(array="무", pcs=10, price=7), row(PRICE, array="2*1", pcs=20), row(PRICE, array="무", kit=10, manual=["kit"])],
    "KIT 수가 다른 단가 병합": [row(array="무", pcs=10, price=7), row(PRICE, array="무", pcs=20)],
    "KIT 수를 모르는 단가 병합": [row(pcs=10, price=7), row(PRICE, pcs=10)],
    "공급가액만 병합": [row(pcs=10, price=7), row(["amount"], pcs=20, price=1), row(["amount"], pcs=20), row(pcs=1, price=1)],
    "KIT만 병합": [row(array="무", pcs=10, price=3), row(["kit"], array="2*1", pcs=50, price=2), row(["kit"], array="2*1", price=2)],
    "PCS만 병합": [row(pcs=100, price=10), row(["pcs"], manual=["kit"], kit=20, price=50)],
    "PCS와 공급가액 병합": [row(pcs=100, price=10), row(["pcs", "amount"], manual=["kit"], kit=20, price=50)],
    "가려진 PCS만 있고 KIT 없음": [row(pcs=100, price=10), row(["pcs"], manual=["amount"], price=50, amount=1000)],
    "공통 단가에 KIT 없음": [row(pcs=100, price=10, amount=1000, manual=["amount"]), row(PRICE, pcs=10)],
    "수량을 병합한 줄": [row(array="무", pcs=10, price=3), row(["pcs"], array="무", price=2)],
}

# 화면이 받아 두는 모양 그대로다. 앞뒤 공백은 적을 때 떼므로 넣지 않는다. 셈이 되는 값을 더 자주 고른다.
COUNTS = ("1", "2", "7", "10", "100", "250", "1,000", "200개", "30 EA") * 4 + ("5pcs", "007", "12,34", "0", "약 10", "1.5", str(SAFE), str(SAFE + 1))
ARRAYS = ("무", "1*1", "2*3", "2 × 3", "4x5", "2X5") * 4 + ("3.0*2.0", "2.5*2", "0*3", "가로 2", "2*3*4", "94906267*94906267")
MONEY = ("0", "7", "1000", "1,000", "₩1,000", "1,000원", "12 000") * 4 + ("별도 협의", "1.5", "-5", "9" * 30, "9" * 31)


def random_table(rand):
    """서버가 받는 모양으로 줄을 만든다. 조합은 두 줄 이상 이어지고 KIT 크기, 수량, ARRAY를 함께 쓴다."""
    rows, combo, count = [], 0, rand.randint(1, 14)
    while len(rows) < count:
        kind = rand.random()
        if kind < .1:
            rows.append(row())
        elif kind < .2:
            rows.append(fee(model="비용", **({"amount": rand.choice(MONEY)} if rand.random() < .7 else {})))
        elif kind < .45:
            combo += 1
            for i in range(rand.randint(2, 4)):
                rows.append(random_line(rand, rows, set(COMBO) if i else set(), combo=combo, own=rand.choice(ARRAYS)))
        else:
            rows.append(random_line(rand, rows, None))
    return rows


def random_line(rand, rows, shared, **combo):
    # 별도 비용이나 빈 줄, 첫 줄 아래로는 병합하지 않는다. 조합의 첫 줄은 위와 함께 쓰는 칸이 없다.
    above = rows[-1] if rows else None
    merged = set(shared or ())
    if above and not above.get("fee") and above["cells"]:
        if shared is None and "combo" not in above and rand.random() < .25:
            merged.add("kit")
        if rand.random() < .15:
            merged.add("pcs")
        if rand.random() < .3:
            merged |= set(PRICE) if rand.random() < .7 else {"amount"}
    cells, manual = {"model": "보드"}, []
    for key, choices, chance in (("array", ARRAYS, 0 if combo else .85), ("pcs", COUNTS, .85), ("price", MONEY, .9)):
        if key not in merged and rand.random() < chance:
            cells[key] = rand.choice(choices)
    for key, choices in (("array", ("합판",) if combo else ()), ("kit", COUNTS), ("amount", MONEY)):
        if choices and key not in merged and rand.random() < .15:
            cells[key] = rand.choice(choices)
            manual.append(key)
    return row([key for key in sheet.COLUMNS if key in merged], manual, **cells, **combo)


def on_server(rows):
    rows = sheet.read_rows(deepcopy(rows))
    amounts = sheet.spread(rows, "amount")
    return {"cells": [[line["cells"].get(key, "") for key in ("array", "kit", "amount")] for line in rows],
            "total": str(sum(amounts[start] or 0 for start, _ in sheet.blocks(rows, "amount"))),
            "empty": amounts.count(None), "missing": sheet.missing(rows)}


def on_screen(page, tables):  # noqa: F811
    """화면은 빈 줄까지 놓고 계산한 다음 빈 줄을 빼고 보낸다. 화면의 규칙을 가져오는 방법은 여기에만 적는다."""
    return page.evaluate("""async tables=>{
        const rules=await import(new URL('./frontend/estimates/sheet.js',location.href))
        return tables.map(rows=>{
            rules.calculateSheet(rows)
            rows=rows.filter((row,r)=>!rules.isBlank(row,rows[r+1]))
            const {total,missing}=rules.sheetSums(rows)
            return {cells:rows.map(row=>['array','kit','amount'].map(key=>row.cells[key]??'')),
                total:String(total),empty:missing,missing:rules.missingOf(rows)}
        })
    }""", tables)


def compare(page, tables):  # noqa: F811
    server = [on_server(rows) for rows in tables.values()]
    screen = on_screen(page, list(tables.values()))
    different = [(name, rows, {key: (ours[key], theirs[key]) for key in ours if ours[key] != theirs[key]})
                 for (name, rows), ours, theirs in zip(tables.items(), server, screen, strict=True) if ours != theirs]
    assert not different, f"{len(different)}개가 다르다. 처음 셋의 (서버, 화면): {different[:3]}"
    return server


def test_same_rules(page):  # noqa: F811
    results = dict(zip(TABLES, compare(page, TABLES)))
    # 둘이 함께 틀리지 않았는지 몇 개는 손으로 셈한 값과 견준다.
    assert results["조합"] == {"cells": [["2종조합", "100", "1000000"], ["", "", ""]], "total": "1000000", "empty": 1, "missing": ["2번 줄 단가"]}
    assert results["단가를 병합한 조합"]["cells"][0] == ["2종조합", "100", "500000"]
    assert results["KIT 수가 다른 단가 병합"]["missing"] == ["1번 줄 수량", "2번 줄 수량"]
    for name, amounts in (("PCS만 병합", ["1000", "1000"]), ("PCS와 공급가액 병합", ["2000", ""])):
        assert [cells[2] for cells in results[name]["cells"]] == amounts
        assert results[name]["total"] == "2000" and not results[name]["missing"]
    assert results["가려진 PCS만 있고 KIT 없음"]["missing"] == ["2번 줄 수량"]
    assert results["공통 단가에 KIT 없음"]["missing"] == ["1번 줄 수량", "2번 줄 수량"]
    assert results["빈 줄 사이의 줄"]["missing"] == ["2번 줄 수량"]
    assert results["별도 비용"]["total"] == str(15 + 50000 + 1000)


def test_same_rules_in_random_tables(page):  # noqa: F811
    rand = random.Random(68)
    results = compare(page, {f"무작위 {n}": random_table(rand) for n in range(200)})
    # 대부분 빈칸이면 견준 것이 없으므로 셈한 줄이 충분한지 본다.
    cells = [cell for result in results for cell in result["cells"]]
    assert len(cells) > 1000
    assert all(sum(bool(cell[i]) for cell in cells) > least for i, least in enumerate((400, 300, 400)))
    assert sum(not result["missing"] for result in results) > 10
