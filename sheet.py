"""견적서 표의 값, 병합, 조합 규칙. 화면의 sheet.js도 같은 규칙으로 계산한다.

줄마다 적은 값(cells), 위 칸과 이어진 칸(merged), 자동 계산 대신 직접 적은 칸(manual)을 둔다.
조합한 줄은 같은 번호(combo)를 갖고 조합하기 전의 ARRAY를 own에 남긴다.
"""

import re
from datetime import date


class Invalid(ValueError):
    """입력값이 잘못된 이유를 화면에 그대로 보여 준다."""


COLUMNS = ("model", "type", "material", "layers", "thickness", "cu_inner", "cu_outer", "psr", "silk", "finish",
           "array", "pcs_size", "kit_size", "pcs", "kit", "price", "amount", "note")
COMBO_COLUMNS = ("array", "kit_size", "kit")  # 조합한 줄이 함께 쓰는 칸
FEE_COLUMNS = ("model", "amount")  # 별도 비용 행에서 적는 칸
HEAD = ("date", "company", "person", "contact", "valid_days", "notice")
FORMATS = {"size": ("9", "10", "11", "12", "14", "16", "18"),
           "color": ("red", "orange", "green", "blue", "gray"),
           "align": ("left", "center", "right")}
MAX_ROWS = 300
MAX_TEXT = 300
MAX_HEAD = 200


def number(text):
    """숫자로 적은 칸의 값. 빈칸이나 숫자가 아닌 글은 None이다."""
    text = re.sub(r"[\s,₩원]", "", text)
    return int(text) if re.fullmatch(r"[0-9]{1,30}", text) else None


def pcs_per_kit(array):
    """KIT 하나에 들어가는 개수. ARRAY가 비었거나 개수로 읽을 수 없으면 None이다."""
    if array.strip() == "무":
        return 1
    size = re.fullmatch(r"\s*([0-9]{1,6})\s*[*×xX]\s*([0-9]{1,6})\s*", array)
    return int(size[1]) * int(size[2]) or None if size else None


def text(row, key):
    return row["cells"].get(key, "")


def is_manual(row, key):
    return key in row.get("manual", ())


def is_merged(row, key):
    return key in row.get("merged", ())


def blocks(rows, key):
    """위아래로 병합한 칸마다 첫 줄과 끝 다음 줄의 위치를 돌려준다. 병합하지 않은 칸은 한 줄짜리다."""
    start = 0
    for i in range(1, len(rows) + 1):
        if i == len(rows) or not is_merged(rows[i], key):
            yield start, i
            start = i


def combo_blocks(rows):
    start = 0
    for i in range(1, len(rows) + 1):
        if i == len(rows) or rows[i].get("combo") != rows[start].get("combo"):
            if rows[start].get("combo"):
                yield start, i
            start = i


def array_of(row):
    return row.get("own", "") if row.get("combo") else text(row, "array")


def kits_needed(row):
    pcs, per = number(text(row, "pcs")), pcs_per_kit(array_of(row))
    return None if pcs is None or per is None else -(-pcs // per)


def spread(rows, key):
    """병합으로 덮인 줄에도 맨 위 칸의 숫자를 채워 줄마다 돌려준다."""
    values = []
    for start, end in blocks(rows, key):
        values += [number(text(rows[start], key))] * (end - start)
    return values


def put(row, key, value):
    if value is None:
        row["cells"].pop(key, None)
    else:
        row["cells"][key] = str(value)


def calculate(rows):
    """직접 적지 않은 ARRAY(조합), KIT, 공급가액을 채운다."""
    if not rows:
        return
    for start, end in combo_blocks(rows):
        if not is_manual(rows[start], "array"):
            put(rows[start], "array", f"{end - start}종조합")
    for start, end in blocks(rows, "kit"):
        if not is_manual(rows[start], "kit"):
            needs = [kits_needed(row) for row in rows[start:end]]
            put(rows[start], "kit", None if None in needs else max(needs))
    kits = spread(rows, "kit")
    sums = {}
    for start, end in blocks(rows, "price"):
        price = number(text(rows[start], "price"))
        if end - start > 1:
            # 단가를 병합하면 KIT 수에 한 번만 곱한다. 줄마다 KIT 수가 다르면 어느 수량인지 정할 수 없다.
            quantity = kits[start] if len(set(kits[start:end])) == 1 else None
        else:
            quantity = number(text(rows[start], "pcs")) if text(rows[start], "pcs") else kits[start]
        sums[start] = None if price is None or quantity is None else price * quantity
    for start, end in blocks(rows, "amount"):
        if not is_manual(rows[start], "amount"):
            parts = [sums[i] for i in range(start, end) if i in sums]
            put(rows[start], "amount", None if None in parts else sum(parts))


def missing(rows):
    """수주할 수 없는 이유를 '2번 줄 단가'처럼 줄 번호와 함께 돌려준다."""
    found = []
    values = zip(rows, *(spread(rows, key) for key in ("pcs", "kit", "price", "amount")))
    for i, (row, pcs, kit, price, amount) in enumerate(values, 1):
        checks = (("공급가액", amount is not None),) if row.get("fee") else (
            ("수량", bool(pcs or kit)), ("단가", price is not None), ("공급가액", amount is not None))
        name = next((name for name, filled in checks if not filled), None)
        if name:
            found.append(f"{i}번 줄 {name}")
    return found


def read_text(value, limit, what):
    if type(value) is not str:
        raise ValueError
    if len(value) > limit:
        raise Invalid(f"{what} {limit}자까지 적을 수 있습니다.")
    return value.replace("\r\n", "\n").strip()


def read_head(raw):
    if not isinstance(raw, dict) or raw.keys() != {*HEAD, "valid_off"} or type(raw["valid_off"]) is not bool:
        raise ValueError
    head = {key: read_text(raw[key], MAX_HEAD, "머리 칸은") for key in HEAD}
    if head["date"] and date.fromisoformat(head["date"]).isoformat() != head["date"]:
        raise ValueError
    if not re.fullmatch(r"[0-9]*", head["valid_days"]):
        raise Invalid("유효기간은 숫자로 입력해 주세요.")
    return {**head, "valid_off": raw["valid_off"]}


def read_keys(value, allowed):
    if not isinstance(value, list) or any(key not in allowed for key in value):
        raise ValueError
    return [key for key in allowed if key in value]


def read_row(raw):
    if not isinstance(raw, dict) or not isinstance(raw["cells"], dict) or raw["cells"].keys() - set(COLUMNS):
        raise ValueError
    row = {"cells": {key: value for key in COLUMNS
                     if (value := read_text(raw["cells"].get(key, ""), MAX_TEXT, "한 칸에는"))}}
    for key in ("combo", "product", "order_model"):
        if raw.get(key) is not None:
            if type(raw[key]) is not int or raw[key] < 1:
                raise ValueError
            row[key] = raw[key]
    if raw.get("fee"):
        row["fee"] = True
        if row["cells"].keys() - set(FEE_COLUMNS) or raw.get("merged") or row.keys() & {"combo", "product", "order_model"}:
            raise ValueError
    row["merged"] = read_keys(raw.get("merged", []), COLUMNS[1:])
    row["manual"] = read_keys(raw.get("manual", []), ("array", "kit", "amount"))
    if any(key not in row["cells"] for key in row["manual"]):
        raise ValueError
    # 자동으로 계산하는 칸은 받은 값을 쓰지 않는다.
    for key in ("kit", "amount") + (("array",) if "combo" in row else ()):
        if not is_manual(row, key):
            row["cells"].pop(key, None)
    for key in ("own", "memo"):
        value = read_text(raw.get(key, ""), MAX_TEXT, "메모는")
        if value and (key != "own" or "combo" in row):
            row[key] = value
    styles = raw.get("format", {})
    if not isinstance(styles, dict) or styles.keys() - set(COLUMNS):
        raise ValueError
    for style in styles.values():
        if not isinstance(style, dict) or any(value not in FORMATS[name] for name, value in style.items()):
            raise ValueError
    row["format"] = {key: style for key, style in styles.items() if style}
    return row


def check_merges(rows):
    tags = [rows[start]["combo"] for start, end in combo_blocks(rows)]
    if len(tags) != len(set(tags)) or any(end - start < 2 for start, end in combo_blocks(rows)):
        raise ValueError
    above = {"cells": {}, "fee": True}
    for row in rows:
        merged = set(row["merged"])
        if merged and above.get("fee") or merged & row["cells"].keys():
            raise ValueError
        # 단가를 함께 쓰는 줄은 공급가액도 함께 쓴다.
        if "price" in merged and "amount" not in merged:
            raise ValueError
        shared = merged & set(COMBO_COLUMNS)
        if row.get("combo") != above.get("combo"):
            if shared:
                raise ValueError
        elif "combo" in row and shared != set(COMBO_COLUMNS):
            raise ValueError
        above = row


def read_rows(raw):
    if not isinstance(raw, list):
        raise ValueError
    if len(raw) > MAX_ROWS:
        raise Invalid(f"견적서는 {MAX_ROWS}줄까지 저장할 수 있습니다.")
    rows = [read_row(row) for row in raw]
    # 값도 병합도 없는 빈 줄은 저장하지 않는다.
    kept = [row for row, below in zip(rows, rows[1:] + [{}])
            if row["cells"] or row["merged"] or below.get("merged") or "memo" in row or "combo" in row]
    check_merges(kept)
    calculate(kept)
    return [{key: value for key, value in row.items() if key == "cells" or value} for row in kept]


def plain_number(value):
    return "" if value is None else str(int(value) if value == int(value) else value)


def size(width, height):
    return "" if width is None else f"{plain_number(width)}*{plain_number(height)}"


def sides(top, bottom):
    return f"{top}/{bottom}" if top and bottom and top != bottom else top or bottom or ""


def product_rows(items):
    """견적요청 품목이나 수주 모델의 사양을 견적서의 줄로 바꾼다. 조합한 품목은 이어져 있어야 한다.

    견적요청에는 수량이 없어 견적서에서 적는다. 수주 모델은 수량을 넣고 그 번호(order_model)를 남긴다."""
    rows = []
    above = None
    for item in items:
        array = "무" if item["array_none"] else size(item["array_cols"], item["array_rows"])
        pcs_size, kit_size = size(item["width"], item["height"]), size(item["kit_width"], item["kit_height"])
        # 배열하지 않는 단품의 제품 크기는 KIT SIZE에 적는다. 조합 안에서는 PCS SIZE에 적는다.
        single = item["array_none"] and not item["combo"]
        cells = {
            "model": item["name"], "type": item["type"], "material": item["material"], "layers": plain_number(item["layers"]),
            "thickness": "" if item["thickness"] is None else str(float(item["thickness"])),
            "cu_inner": item["cu_inner"] and item["cu_inner"] + "oz",
            "cu_outer": item["cu_outer"] and item["cu_outer"] + "oz",
            "psr": sides(item["psr_top"], item["psr_bottom"]),
            "silk": sides(item["silk_top"], item["silk_bottom"]),
            "finish": item["finish"], "array": "" if item["combo"] else array,
            "pcs_size": "" if single else pcs_size, "kit_size": kit_size or (pcs_size if single else ""),
            "note": item["note"],
        }
        row = {"cells": {key: value for key, value in cells.items() if value}, "product": item["id"]}
        if item["combo"]:
            row.update(combo=item["combo"], own=array)
            if item["combo"] == above:
                row["merged"] = list(COMBO_COLUMNS)
                row["cells"].pop("kit_size", None)
        if item.get("order_model"):
            row["order_model"] = item["order_model"]
        if item.get("quantity"):
            # 배열하지 않는 단품은 크기처럼 수량도 KIT에 적는다.
            row["cells"]["kit" if single else "pcs"] = str(item["quantity"])
            row["manual"] = ["kit"] if single else []
        above = item["combo"]
        rows.append(row)
    return read_rows(rows)


def pair(value):
    """100*80처럼 적은 크기나 개수. 읽을 수 없으면 None이다."""
    found = re.fullmatch(r"\s*([0-9.]+)\s*[*×xX]\s*([0-9.]+)\s*(?:mm)?\s*", value)
    try:
        sizes = [float(part) for part in found.groups()] if found else []
    except ValueError:
        return None
    return [int(size) if size.is_integer() else size for size in sizes] if sizes and min(sizes) > 0 else None


def whole(value):
    digits = re.sub(r"[\s,]|(?:층|개|EA|PCS)\s*$", "", value, flags=re.IGNORECASE)
    return int(digits) if re.fullmatch(r"[0-9]{1,15}", digits) and int(digits) else None


def order_model(rows, r, product):
    """견적서의 한 줄을 발주 모델의 구분, 사양, 수량으로 바꾼다. 읽지 못해 비운 칸의 이름과 값도 돌려준다.

    제품이 이어진 줄은 제품의 사양에 견적서에 적힌 값을 덮어쓴다. 견적서의 빈칸은 제품의 값을 지우지 않는다."""
    row, unread = rows[r], []

    def cell(key):
        at = r
        while is_merged(rows[at], key):
            at -= 1
        return text(rows[at], key).strip()

    def read(name, value, reader):
        result = reader(value) if value else None
        if value and not result:
            unread.append((name, value))
        return result

    def millimeters(value):
        found = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*(?:mm|t)?", value, flags=re.IGNORECASE)
        return float(found[1]) if found else None

    def counts(value):
        found = pair(value)
        return found if found and all(type(n) is int for n in found) else None

    spec = {**product, "name": cell("model") or product["name"] or ""}
    for key in ("material", "finish", "note"):
        spec[key] = cell(key) or spec[key]
    for key in ("cu_inner", "cu_outer"):
        spec[key] = re.sub(r"\s*oz$", "", cell(key), flags=re.IGNORECASE) or spec[key]
    if cell("layers"):
        spec["layers"] = read("층수를", cell("layers"), whole)
    if cell("thickness"):
        spec["thickness"] = read("두께를", cell("thickness"), millimeters)
    for key in ("psr", "silk"):
        # 제품의 값과 같으면 그대로 두어 한쪽 면만 적은 것이 양면으로 바뀌지 않게 한다.
        if cell(key) and cell(key) != sides(spec[key + "_top"], spec[key + "_bottom"]):
            parts = [part.strip() for part in cell(key).split("/")]
            spec[key + "_top"], spec[key + "_bottom"] = parts if len(parts) == 2 and all(parts) else [cell(key)] * 2
    combo = row.get("combo")
    array = array_of(row).strip() if combo else cell("array")
    single = array == "무"
    # 조합의 KIT 크기는 여러 모델이 함께 쓰는 값이라 한 모델에 넣지 않는다.
    pcs_size, kit = cell("pcs_size"), "" if combo else cell("kit_size")
    # 배열하지 않는 단품은 제품 크기를 KIT SIZE에 적는다.
    if single and not combo and not pcs_size:
        pcs_size, kit = kit, ""
    if pcs_size:
        spec["width"], spec["height"] = read("PCS 크기를", pcs_size, pair) or (None, None)
    cols, lines = read("ARRAY를", "" if single else array, counts) or (None, None)
    kit_width, kit_height = read("KIT 크기를", kit, pair) or (None, None)
    spec.update(array_none=single, array_cols=cols, array_rows=lines, kit_width=kit_width, kit_height=kit_height)
    pcs, kits = cell("pcs"), cell("kit")
    if not pcs and kits:
        # KIT로만 센 줄이다. 배열하지 않는 단품은 KIT 하나가 한 개이고, 배열한 제품은 낱개 수를 정하지 않는다.
        pcs = kits if single and not combo else f"KIT {kits}"
    return cell("type"), spec, read("수량을", pcs, whole), unread
