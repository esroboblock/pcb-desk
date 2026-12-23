"""제품 견적서와 수주를 줄마다 고치고 병합할 수 있는 표 한 장으로 저장."""

import json

from alembic import op
from sqlalchemy import text

revision = "0005"
down_revision = "0004"


def number(value):
    return str(int(value) if value == int(value) else value)


def size(width, height):
    return f"{number(width)}*{number(height)}" if width is not None else ""


def sides(top, bottom):
    return f"{top}/{bottom}" if top and bottom and top != bottom else top or bottom or ""


def kits_needed(quantity, specs):
    if specs["array_none"]:
        return quantity
    if specs["array_cols"] is None:
        return None
    return -(-quantity // (int(specs["array_cols"]) * int(specs["array_rows"])))


def sheet_rows(lines):
    """견적서에 보이던 값을 그대로 줄로 옮긴다. 자동으로 계산하던 KIT와 공급가액도 채운다."""
    groups = []
    for line in lines:
        combo = line["specs"].get("combo")
        if combo and groups and groups[-1][0]["specs"].get("combo") == combo:
            groups[-1].append(line)
        else:
            groups.append([line])
    rows = []
    for group in groups:
        for at, line in enumerate(group):
            specs, quantity, price = line["specs"], int(line["quantity"]), line["price"]
            combo = specs.get("combo")
            single = specs["array_none"] and not combo
            array = "무" if specs["array_none"] else size(specs["array_cols"], specs["array_rows"])
            pcs_size = size(specs["width"], specs["height"])
            kit_size = size(specs.get("kit_width"), specs.get("kit_height"))
            needs = [kits_needed(int(item["quantity"]), item["specs"]) for item in group]
            cells = {
                "model": line["name"],
                "material": specs["material"],
                "layers": specs["layers"] and str(specs["layers"]),
                "thickness": specs["thickness"] and str(float(specs["thickness"])),
                "cu_inner": specs["cu_inner"] and specs["cu_inner"] + "oz",
                "cu_outer": specs["cu_outer"] and specs["cu_outer"] + "oz",
                "psr": sides(specs["psr_top"], specs["psr_bottom"]),
                "silk": sides(specs["silk_top"], specs["silk_bottom"]),
                "finish": specs["finish"],
                "pcs_size": "" if single else pcs_size,
                "pcs": "" if single else str(quantity),
                "price": "" if price is None else str(price),
                "amount": "" if price is None else str(quantity * int(price)),
            }
            if at == 0:
                cells["array"] = f"{len(group)}종조합" if combo else array
                cells["kit_size"] = kit_size or (pcs_size if single else "")
                cells["kit"] = "" if None in needs else str(max(needs))
            row = {"cells": {key: value for key, value in cells.items() if value}}
            if line["product"]:
                row["product"] = line["product"]
            if single:
                row["manual"] = ["kit"]
            if combo and len(group) > 1:
                row["combo"] = combo
                if array:
                    row["own"] = array
                if at:
                    row["merged"] = ["array", "kit_size", "kit"]
            rows.append(row)
    return rows


def upgrade():
    db = op.get_bind()
    db.execute(text("ALTER TABLE estimate ADD COLUMN sheet jsonb"))
    db.execute(text("ALTER TABLE sales_order ADD COLUMN sheet jsonb"))
    heads = {
        row.id: {
            "date": row.day, "company": row.company, "person": row.person, "contact": "",
            "valid_days": "3", "valid_off": False, "notice": "",
        }
        for row in db.execute(text("""
            SELECT e.id, to_char(e.created AT TIME ZONE 'Asia/Seoul', 'YYYY-MM-DD') AS day,
                   c.name AS company, coalesce(m.sender, '') AS person
            FROM estimate e JOIN quote q ON q.id = e.quote_id
            JOIN customer c ON c.id = q.customer_id JOIN mail m ON m.id = q.mid
        """))
    }
    for table, items, estimate, product in (
        ("estimate", "SELECT *, estimate_id AS owner FROM estimate_item", "id", "(i.parts->0->>'product')::bigint"),
        ("sales_order", "SELECT *, order_id AS owner FROM sales_order_item", "estimate_id", "NULL::bigint"),
    ):
        documents = {}
        for line in db.execute(text(f"""
            SELECT i.owner, t.{estimate} AS estimate, i.name, i.quantity, i.price, i.specs, {product} AS product
            FROM ({items}) AS i JOIN {table} t ON t.id = i.owner
            WHERE i.specs IS NOT NULL ORDER BY i.owner, i.id
        """)).mappings():
            documents.setdefault((line["owner"], line["estimate"]), []).append(line)
        for (owner, estimate_id), lines in documents.items():
            document = {"head": heads[estimate_id], "rows": sheet_rows(lines)}
            db.execute(text(f"UPDATE {table} SET sheet = CAST(:sheet AS jsonb) WHERE id = :id"),
                       {"sheet": json.dumps(document, ensure_ascii=False), "id": owner})
    # 품목 테이블에는 이전 방식의 키트 견적서와 수주만 남는다.
    for table in ("estimate_item", "sales_order_item"):
        db.execute(text(f"DELETE FROM {table} WHERE specs IS NOT NULL"))
        db.execute(text(f"""
            ALTER TABLE {table}
                DROP COLUMN specs,
                ALTER COLUMN kit_id SET NOT NULL,
                ALTER COLUMN composition SET NOT NULL
        """))


def downgrade():
    # 고친 줄과 병합은 이전 품목 테이블로 옮길 수 없으므로 표가 있으면 되돌리지 않는다.
    if op.get_bind().execute(text("SELECT 1 FROM estimate WHERE sheet IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("제품 견적서가 있어 이전 버전으로 되돌릴 수 없습니다.")
    for table in ("sales_order_item", "estimate_item"):
        op.execute(f"""
            ALTER TABLE {table}
                ALTER COLUMN kit_id DROP NOT NULL,
                ALTER COLUMN composition DROP NOT NULL,
                ADD COLUMN specs jsonb,
                ADD CHECK ((kit_id IS NULL) = (specs IS NOT NULL) AND (kit_id IS NULL) = (composition IS NULL))
        """)
    op.execute("ALTER TABLE sales_order DROP COLUMN sheet")
    op.execute("ALTER TABLE estimate DROP COLUMN sheet")
