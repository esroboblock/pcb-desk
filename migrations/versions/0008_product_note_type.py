"""제품 특이사항, 메일과 요청 품목의 구분, 적은 순서대로 두는 크기."""

from alembic import op

revision = "0008"
down_revision = "0007"

TYPES = "CHECK (type IN ('신규', '반복', '수정'))"


def upgrade():
    op.execute(f"""
        ALTER TABLE product ADD COLUMN note text;
        ALTER TABLE mail ADD COLUMN type text {TYPES};
        ALTER TABLE quote_item ADD COLUMN type text NOT NULL DEFAULT '신규' {TYPES};
    """)
    # 견적요청을 등록하기 전에 이미 수주한 제품만 반복이다. 그 요청에서 이어진 수주는 세지 않는다.
    op.execute("""
        UPDATE quote_item i SET type='반복' FROM quote q
        WHERE q.id=i.quote_id AND EXISTS (
            SELECT 1 FROM sales_order o WHERE o.created<q.created AND (
                o.sheet->'rows' @> jsonb_build_array(jsonb_build_object('product', i.product_id))
                OR EXISTS (SELECT 1 FROM sales_order_item l JOIN kit_product k ON k.kit_id=l.kit_id
                           WHERE l.order_id=o.id AND k.product_id=i.product_id)))
    """)
    for table in ("product", "kit"):
        op.execute(f"""
            ALTER TABLE {table} DROP CONSTRAINT {table}_check,
                ADD CONSTRAINT {table}_size CHECK ((width IS NULL) = (height IS NULL) AND width > 0 AND height > 0)
        """)


def downgrade():
    # 이전 버전은 긴 변을 가로로 저장한다.
    op.execute("UPDATE product SET width=height, height=width WHERE width < height")
    op.execute("UPDATE kit SET width=height, height=width, cols=rows, rows=cols WHERE width < height")
    for table in ("product", "kit"):
        op.execute(f"""
            ALTER TABLE {table} DROP CONSTRAINT {table}_size,
                ADD CONSTRAINT {table}_check CHECK ((width IS NULL AND height IS NULL) OR
                    (width IS NOT NULL AND height IS NOT NULL AND width >= height AND height > 0))
        """)
    op.execute("""
        ALTER TABLE quote_item DROP COLUMN type;
        ALTER TABLE mail DROP COLUMN type;
        ALTER TABLE product DROP COLUMN note;
    """)
