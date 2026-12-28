"""견적요청으로 견적서를 만들 때 그 요청에 있던 제품을 견적서에 기록한다."""
from alembic import op

revision = "0026"
down_revision = "0025"


def upgrade():
    op.execute("ALTER TABLE estimate ADD COLUMN analyzed bigint[] NOT NULL DEFAULT '{}'")
    # 전에 만든 견적서는 지금 표와 모든 리비전의 줄에 이어진 제품이다. 하나도 없으면(이전 키트 견적서 등) 지금 견적요청의 제품이다.
    op.execute("""
        UPDATE estimate e SET analyzed=coalesce(
            (SELECT array_agg(DISTINCT (line->>'product')::bigint)
             FROM (SELECT e.sheet UNION ALL SELECT r.sheet FROM estimate_revision r WHERE r.estimate_id=e.id) s(sheet),
                  jsonb_array_elements(s.sheet->'rows') line WHERE line->>'product' IS NOT NULL),
            (SELECT array_agg(product_id ORDER BY product_id) FROM quote_item WHERE quote_id=e.quote_id), '{}')
        WHERE quote_id IS NOT NULL
    """)


def downgrade():
    op.execute("ALTER TABLE estimate DROP COLUMN analyzed")
