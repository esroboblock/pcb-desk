"""요청 품목에 접수 사양을 보관하고 발행본에서 특정하지 못한 품목을 남긴다."""
import re

from alembic import op
from psycopg.types.json import Jsonb

from migrations.order_numbers_0015 import MAX_INTEGER, counts, layers, millimeters, pair

revision = "0034"
down_revision = "0033"

FIELDS = """name note material layers thickness cu_inner cu_outer psr_top psr_bottom silk_top silk_bottom
            finish width height drill_holes min_drill min_line min_gap vcut via""".split()


def normalize(spec):
    """0034 당시 품목 편집기가 다시 저장할 수 있는 값으로 제한한다."""
    integers = {"layers": 1, "drill_holes": 0}
    for key, value in spec.items():
        if value is None:
            continue
        if key in integers:
            if type(value) is not int or not integers[key] <= value <= MAX_INTEGER:
                return None
        elif key in ("width", "height", "thickness", "min_drill"):
            if type(value) not in (int, float) or not 0 < value < float("inf"):
                return None
            if key == "min_drill" and round(value, 3) != value:
                return None
        else:
            if not isinstance(value, str):
                return None
            value = value.strip()
            if key == "note":
                value = value.replace("\r\n", "\n")
            if key in ("cu_inner", "cu_outer"):
                value = re.sub(r"\s*oz$", "", value, flags=re.IGNORECASE)
                if not value or value.lower().endswith("oz"):
                    return None
            if len(value) > (300 if key == "note" else 100):
                return None
            spec[key] = value or None
    if not spec["name"] or (spec["width"] is None) != (spec["height"] is None):
        return None
    if spec["layers"] is not None and spec["layers"] <= 2:
        spec["cu_inner"] = None
    return spec


def issued_spec(rows, index, snapshot):
    """발행 당시의 제품 값 위에 병합을 풀어 읽은 줄의 값을 덮어쓴다."""
    if not isinstance(snapshot, dict) or not snapshot.get("name"):
        return None

    def cell(key):
        at = index
        while at and key in rows[at].get("merged", []):
            at -= 1
        return rows[at].get("cells", {}).get(key, "").strip()

    spec = {key: snapshot.get(key) for key in FIELDS}
    spec["name"] = cell("model") or spec["name"]
    for key in ("material", "finish", "note", "cu_inner", "cu_outer"):
        spec[key] = cell(key) or spec[key]
    for key, reader in (("layers", layers), ("thickness", millimeters)):
        if cell(key):
            spec[key] = reader(cell(key))
            if spec[key] is None:
                return None
    for key in ("psr", "silk"):
        top, bottom = spec[key + "_top"], spec[key + "_bottom"]
        shown = f"{top}/{bottom}" if top and bottom and top != bottom else top or bottom
        value = cell(key)
        if value and value != shown:
            parts = [part.strip() for part in value.split("/")]
            if len(parts) > 2 or not all(parts):
                return None
            spec[key + "_top"], spec[key + "_bottom"] = parts[0], parts[-1]
    combo = rows[index].get("combo")
    array = rows[index].get("own", "").strip() if combo else cell("array")
    single = array == "무"
    grid = counts(array) if array and not single else (None, None)
    if not grid:
        return None
    # 조합의 공통 KIT는 개별 품목의 KIT와 별개다. 단품은 PCS가 비었을 때 KIT로 크기를 표시한다.
    size = cell("pcs_size")
    kit = "" if combo else cell("kit_size")
    if single and not size:
        size, kit = kit, ""
    if size:
        dimensions = pair(size)
        if not dimensions:
            return None
        spec["width"], spec["height"] = dimensions
    dimensions = pair(kit) if kit else (None, None)
    if not dimensions or not normalize(spec):
        return None
    return spec, (single, *grid), None if combo else dimensions


def restore_specs():
    db = op.get_bind()
    issued = {}
    for quote, sheet, specs in db.exec_driver_sql("""
        SELECT e.quote_id,r.sheet,r.specs FROM estimate e JOIN estimate_revision r ON r.estimate_id=e.id
        WHERE e.quote_id IS NOT NULL
    """):
        by_product = issued.setdefault(quote, {})
        rows = sheet.get("rows") or []
        for index, row in enumerate(rows):
            if row.get("fee") or not row.get("product"):
                continue
            product = str(row["product"])
            snapshot = issued_spec(rows, index, (specs or {}).get(product))
            candidates = by_product.setdefault(product, [])
            if snapshot not in candidates:
                candidates.append(snapshot)

    for item, quote, product, current, width, height, single, combo in db.exec_driver_sql("""
        SELECT id,quote_id,product_id,spec,kit_width,kit_height,array_none,combo_id FROM quote_item
    """):
        if quote not in issued and normalize(current.copy()):
            continue
        candidates = issued.get(quote, {}).get(str(product), [])
        if len(candidates) == 1 and candidates[0]:
            spec, array, kit = candidates[0]
            kit = kit or (width, height)
            if not (array[0] and kit[0] and not spec["width"]):
                db.exec_driver_sql("""
                    UPDATE quote_item SET spec=%s,array_none=%s,array_cols=%s,array_rows=%s,
                        kit_width=%s,kit_height=%s WHERE id=%s
                """, (Jsonb(spec), *array, *kit, item))
                continue
        if quote not in issued:
            reason = "제품 사양을 품목에 그대로 저장할 수 없습니다."
        elif not candidates:
            reason = "제품과 연결된 발행본 사양이 없습니다."
        elif len(candidates) > 1:
            reason = "발행본 사양이 여러 개입니다."
        else:
            reason = "발행본 사양을 품목에 그대로 저장할 수 없습니다."
        if single and width and not combo:
            reason += " 단품의 개별 KIT 크기가 있어 PCS 크기도 입력해야 합니다."
        db.exec_driver_sql("INSERT INTO quote_item_spec_review VALUES (%s,%s)", (item, reason))
        spec = dict.fromkeys(FIELDS)
        spec["name"] = current["name"]
        db.exec_driver_sql("UPDATE quote_item SET spec=%s WHERE id=%s", (Jsonb(spec), item))


def upgrade():
    current = ", ".join(f"'{key}', p.{key}" for key in FIELDS)
    op.execute(f"""
        ALTER TABLE quote_item ADD COLUMN spec jsonb CHECK (jsonb_typeof(spec) = 'object');
        CREATE TABLE quote_item_spec_review (
            item_id bigint PRIMARY KEY REFERENCES quote_item ON DELETE CASCADE,
            reason text NOT NULL
        );

        UPDATE quote_item i SET spec=jsonb_build_object({current})
        FROM product p WHERE p.id=i.product_id;
    """)
    restore_specs()
    op.execute(f"""
        ALTER TABLE quote_item ALTER COLUMN spec SET NOT NULL,
            DROP CONSTRAINT quote_item_quote_id_product_id_key;
        CREATE UNIQUE INDEX quote_item_unique_spec ON quote_item (
            quote_id, product_id, jsonb_hash_extended(spec - 'name' - 'note', 0),
            array_none, array_cols, array_rows, kit_width, kit_height
        ) NULLS NOT DISTINCT;
        CREATE FUNCTION copy_quote_item_spec() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            SELECT jsonb_build_object({current}) INTO NEW.spec FROM product p WHERE p.id=NEW.product_id;
            RETURN NEW;
        END $$;
        CREATE TRIGGER copy_quote_item_spec BEFORE INSERT ON quote_item
            FOR EACH ROW WHEN (NEW.spec IS NULL) EXECUTE FUNCTION copy_quote_item_spec();
    """)


def downgrade():
    op.execute("""
        ALTER TABLE quote_item ADD UNIQUE (quote_id,product_id);
        DROP TRIGGER copy_quote_item_spec ON quote_item;
        DROP FUNCTION copy_quote_item_spec();
        DROP TABLE quote_item_spec_review;
        ALTER TABLE quote_item DROP COLUMN spec;
    """)
