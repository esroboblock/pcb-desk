"""사양서 양식의 값을 읽는다. 칸의 이름은 spec.js의 headNames, rowNames와 같다."""

from sheet import MAX_TEXT, Invalid, read_text

HEAD = ("print", "kind", "cut", "per_panel", "per_kit", "per_sheet", "deliver", "put", "panel_width", "panel_height", "company", "plating",
        "layers", "thickness", "cu_inner", "cu_outer", "link", "special", "gap", "loss_width", "loss_height", "panels", "due", "method")
ROW = ("name", "quantity", "kit", "cu_outer", "psr_top", "psr_bottom", "silk_top", "silk_bottom", "finish", "due")


# 공정에 들어간 뒤에는 바꾸지 않는 줄의 칸
AMOUNTS = ("quantity", "kit")


def amounts(rows):
    """모델마다의 수량. 줄의 차례는 가리지 않는다."""
    return {row["model"]: [row["cells"].get(key, "") for key in AMOUNTS] for row in rows}


def read_cells(raw, keys):
    if not isinstance(raw, dict) or raw.keys() - set(keys):
        raise ValueError
    cells = {key: read_text(value, MAX_TEXT, "사양서의 칸은") for key, value in raw.items()}
    return {key: value for key, value in cells.items() if value}


def read_head(raw):
    """머리 칸과 사람이 고쳐서 다시 계산하지 않는 칸(manual)."""
    manual = raw["manual"]
    if not isinstance(manual, list) or set(manual) - set(HEAD):
        raise ValueError
    return {"cells": read_cells(raw["cells"], HEAD), "manual": [key for key in HEAD if key in manual]}


def read_rows(raws):
    """넣은 차례대로 모델 번호와 줄의 값."""
    if not isinstance(raws, list) or any(type(raw["model"]) is not int for raw in raws):
        raise ValueError
    if len({raw["model"] for raw in raws}) != len(raws):
        raise ValueError
    if not raws:
        raise Invalid("수주 대기 모델을 하나 이상 넣어 주세요.")
    return [{"model": raw["model"], "cells": read_cells(raw["cells"], ROW)} for raw in raws]
