"""견적 발행 양식에서 품목별 가격 근거를 만든다. 현재 제품과 초안은 읽지 않는다."""
from psycopg.types.json import Jsonb

from migrations.order_numbers_0015 import counts, pair


def effective_cells(rows):
    """병합된 칸에는 바로 위 행의 실효값을 이어 쓴다. 발행본의 cells는 바꾸지 않는다."""
    previous = {}
    for row in rows:
        cells = dict(row.get("cells", {}))
        for key in row.get("merged", ()):
            cells[key] = previous.get(key, "")
        yield cells
        previous = cells


def index_revision(db, qid, revision, document):
    """수량별 행과 조합의 각 구성 줄에 발행 당시 가격 하나씩을 연결한다."""
    prices = {p["id"]: p for p in document.get("prices", [])}
    combos = {c["id"]: c for c in document.get("combos", [])}
    rows = document.get("rows", [])
    # 식별되지 않은 구성원이 빠진 조합을 더 작은 조합으로 잘못 인식하지 않는다.
    members = {}
    for row in rows:
        if row.get("quote_item") and row.get("spec") and not row.get("fee"):
            members.setdefault(row.get("price_id"), []).append(row["quote_item"])
    for row, cells in zip(rows, effective_cells(rows), strict=True):
        item, pid = row.get("quote_item"), row.get("price_id")
        price = prices.get(pid)
        if not item or not price or row.get("fee") or not row.get("spec"):
            continue
        # 개별 단가를 적용한 조합도 구성과 공통 크기는 발행 당시 조합에서 읽는다.
        cid = price.get("combo_id")
        combo = combos.get(row.get("combo_id"))
        if cid:
            if (not combo or combo["id"] != cid or len(combo["items"]) < 2
                    or sorted(members[pid]) != sorted(combo["items"])):
                continue
        elif price.get("item_id") != item:
            continue
        array = (row.get("own", "") if row.get("combo") else cells.get("array", "")).strip()
        cols, lines = counts(array) or (None, None)
        # 단품에서 PCS 크기를 비워 둔 경우 KIT 칸에는 제품 크기가 적힌다.
        from_kit = array == "무" and not row.get("combo") and not cells.get("pcs_size", "").strip()
        kit = "" if from_kit else cells.get("kit_size", "")
        width, height = pair(kit) or (None, None)
        if combo:
            width, height = combo.get("kit_width"), combo.get("kit_height")
        spec = dict(row["spec"], array_none=array == "무", array_cols=cols, array_rows=lines,
                    kit_width=width, kit_height=height)
        db.execute("""INSERT INTO quote_revision_price(quote_id,revision,item_id,price_id,position,
                          product_id,combo_id,quantity,unit,price,amount,spec,kit_width,kit_height)
                      VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                   (qid, revision, item, pid, price["position"], row.get("product"), cid, price["quantity"],
                    price["unit"], price["price"], price["amount"], Jsonb(spec),
                    combo and combo.get("kit_width"), combo and combo.get("kit_height")))
