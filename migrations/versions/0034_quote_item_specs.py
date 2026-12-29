"""요청 품목에 접수 사양을 보관하고 발행본에서 특정하지 못한 품목을 남긴다."""
import re

from alembic import op
from psycopg.types.json import Jsonb

from migrations.order_numbers_0015 import layers, millimeters, pair

revision = "0034"
down_revision = "0033"

FIELDS = """name note material layers thickness cu_inner cu_outer psr_top psr_bottom silk_top silk_bottom
            finish width height drill_holes min_drill min_line min_gap vcut via""".split()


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
    for key in ("material", "finish", "note"):
        spec[key] = cell(key) or spec[key]
    for key in ("cu_inner", "cu_outer"):
        spec[key] = re.sub(r"\s*oz$", "", cell(key), flags=re.IGNORECASE) or spec[key]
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
    size = cell("pcs_size")
    if not size and not rows[index].get("combo") and cell("array") == "무":
        size = cell("kit_size")
    if size:
        dimensions = pair(size)
        if not dimensions:
            return None
        spec["width"], spec["height"] = dimensions
    return spec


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

    for item, quote, product, name in db.exec_driver_sql("""
        SELECT id,quote_id,product_id,spec->>'name' FROM quote_item
    """):
        if quote not in issued:
            continue
        candidates = issued[quote].get(str(product), [])
        if len(candidates) == 1 and candidates[0]:
            spec = candidates[0]
        else:
            reason = "발행본 사양이 여러 개입니다." if len(candidates) > 1 else "발행본 사양이 없습니다."
            db.exec_driver_sql("INSERT INTO quote_item_spec_review VALUES (%s,%s)", (item, reason))
            spec = dict.fromkeys(FIELDS)
            spec["name"] = name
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
