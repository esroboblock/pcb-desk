"""발주의 모델을 한 줄씩 저장하고 대기, 투입, 취소를 모델마다 적는다."""

import json
import re

from alembic import op
from sqlalchemy import text

revision = "0015"
down_revision = "0014"

SPECS = ("name", "note", "material", "layers", "thickness", "cu_inner", "cu_outer", "psr_top", "psr_bottom",
         "silk_top", "silk_bottom", "finish", "width", "height",
         "drill_holes", "min_drill", "min_line", "min_gap", "vcut", "via", "silk_method")
COLUMNS = ("order_id", "product_id", "type", "spec", "quantity", "due_date", "status", "cancel_reason",
           "estimate_id", "revision", "created")
MAX_INTEGER = 9007199254740991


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
    return int(digits) if re.fullmatch(r"[0-9]{1,16}", digits) and 0 < int(digits) <= MAX_INTEGER else None


def sheet_model(rows, r, products):
    """표의 한 줄을 모델로 바꾼다. 제품이 이어진 줄은 제품의 사양에 표에 적힌 값을 덮어쓴다."""
    row = rows[r]

    def cell(key):
        at = r
        while key in rows[at].get("merged", ()):
            at -= 1
        return rows[at]["cells"].get(key, "").strip()

    product = products.get(row.get("product"))
    spec = {key: product[key] if product else None for key in SPECS}
    spec["name"] = cell("model") or spec["name"] or "모델명 없음"
    for key in ("material", "finish", "note"):
        spec[key] = cell(key) or spec[key]
    for key in ("cu_inner", "cu_outer"):
        spec[key] = re.sub(r"\s*oz$", "", cell(key), flags=re.IGNORECASE) or spec[key]
    if cell("layers"):
        spec["layers"] = whole(cell("layers"))
    if cell("thickness"):
        found = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*(?:mm|t)?", cell("thickness"), flags=re.IGNORECASE)
        spec["thickness"] = float(found[1]) or None if found else None
    for key in ("psr", "silk"):
        top, bottom = spec[key + "_top"], spec[key + "_bottom"]
        shown = f"{top}/{bottom}" if top and bottom and top != bottom else top or bottom or ""
        if cell(key) and cell(key) != shown:
            sides = [side.strip() for side in cell(key).split("/")]
            spec[key + "_top"], spec[key + "_bottom"] = sides if len(sides) == 2 and all(sides) else [cell(key)] * 2
    combo = row.get("combo")
    array = row.get("own", "") if combo else cell("array")
    single = array.strip() == "무"
    size, kit = cell("pcs_size"), "" if combo else cell("kit_size")
    # 배열하지 않는 단품은 제품 크기를 KIT SIZE에 적는다.
    if single and not combo and not size:
        size, kit = kit, ""
    if size:
        spec["width"], spec["height"] = pair(size) or (None, None)
    count = pair(array)
    cols, lines = count if count and all(type(n) is int for n in count) else (None, None)
    kit_width, kit_height = pair(kit) or (None, None)
    spec.update(array_none=single, array_cols=cols, array_rows=lines, kit_width=kit_width, kit_height=kit_height)
    kind = cell("type") if cell("type") in ("신규", "반복", "수정") else "반복" if product else "신규"
    # 배열하지 않는 단품은 수량을 KIT에 적기도 한다.
    return product and product["id"], kind, spec, whole(cell("pcs") or (cell("kit") if single and not combo else ""))


def old_models(db):
    """0014까지의 수주를 모델 줄로 바꾼 값. 원래 표와 키트 품목은 지우지 않으므로 되돌릴 때도 같은 값이 나온다."""
    products = {row.id: dict(row._mapping) for row in db.execute(text(f"SELECT id,customer_id,{','.join(SPECS)} FROM product"))}
    names = {}
    for product in products.values():
        names.setdefault((product["customer_id"], product["name"]), []).append(product["id"])
    items = {}
    for item in db.execute(text("SELECT order_id,name,composition,quantity FROM sales_order_item ORDER BY id")):
        spec = {**dict.fromkeys(SPECS), "name": item.name, "note": item.composition, "array_none": False,
                **dict.fromkeys(("array_cols", "array_rows", "kit_width", "kit_height"))}
        items.setdefault(item.order_id, []).append((None, "반복", spec, item.quantity))
    found = []
    for order in db.execute(text("SELECT * FROM sales_order ORDER BY id")):
        rows = order.sheet["rows"] if order.sheet else []
        for row in rows:
            same = names.get((order.customer_id, row["cells"].get("model", "").strip()), [])
            if row.get("product") not in products and len(same) == 1:
                row["product"] = same[0]
        models = [sheet_model(rows, r, products) for r, row in enumerate(rows) if not row.get("fee")]
        for product, kind, spec, quantity in models or items.get(order.id, []):
            found.append((order.id, product, kind, json.loads(json.dumps(spec)), quantity, order.due_date,
                          "취소" if order.canceled else "대기", order.cancel_reason, order.estimate_id, order.revision,
                          order.registered or order.created))
    return found


def upgrade():
    op.execute(f"""
        CREATE TABLE order_model (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            order_id bigint NOT NULL REFERENCES sales_order ON DELETE CASCADE,
            product_id bigint REFERENCES product,
            type text NOT NULL CHECK (type IN ('신규', '반복', '수정')),
            spec jsonb NOT NULL,
            quantity bigint CHECK (quantity BETWEEN 1 AND {MAX_INTEGER}),
            due_date date,
            status text NOT NULL DEFAULT '대기' CHECK (status IN ('대기', '투입', '취소')),
            cancel_reason text NOT NULL DEFAULT '',
            estimate_id bigint REFERENCES estimate,
            revision integer,
            created timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT order_model_canceled CHECK ((status = '취소') = (cancel_reason <> '')),
            CONSTRAINT order_model_started CHECK (status <> '투입' OR quantity IS NOT NULL),
            CONSTRAINT order_model_revision CHECK (revision IS NULL OR estimate_id IS NOT NULL),
            FOREIGN KEY (estimate_id, revision) REFERENCES estimate_revision(estimate_id, revision)
        );
        CREATE INDEX order_model_order ON order_model(order_id);
        CREATE INDEX order_model_product ON order_model(product_id);
        CREATE INDEX order_model_estimate ON order_model(estimate_id);
        -- 한 번에 여러 메일을 이어도 이은 차례가 남게 한다.
        ALTER TABLE order_mail ALTER COLUMN linked SET DEFAULT clock_timestamp();
    """)
    db = op.get_bind()
    for model in old_models(db):
        values = dict(zip(COLUMNS, model))
        db.execute(text(f"""INSERT INTO order_model({",".join(COLUMNS)})
                            VALUES (:{",:".join(COLUMNS).replace(":spec", "CAST(:spec AS jsonb)")})"""),
                   {**values, "spec": json.dumps(values["spec"], ensure_ascii=False)})


def downgrade():
    # 0014가 나타낼 수 없는 모델이 있으면 자료를 지우지 않고 멈춘다.
    db = op.get_bind()
    now = [tuple(row) for row in db.execute(text(f"SELECT {','.join(COLUMNS)} FROM order_model ORDER BY id"))]
    if now != old_models(db):
        raise RuntimeError("모델을 추가하거나 바꾼 수주가 있어 이전 버전으로 되돌릴 수 없습니다.")
    op.execute("""
        DROP TABLE order_model;
        ALTER TABLE order_mail ALTER COLUMN linked SET DEFAULT CURRENT_TIMESTAMP;
    """)
