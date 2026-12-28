"""견적요청으로 견적서를 만들 때 그 요청에 있던 제품을 견적서에 기록한다."""
from alembic import op

revision = "0027"
down_revision = "0026"


def upgrade():
    op.execute("ALTER TABLE estimate ADD COLUMN analyzed bigint[] NOT NULL DEFAULT '{}'")
    # 전에 만든 견적서는 지금 표와 모든 리비전의 줄에 이어진 제품과, 이전 키트 견적서의 품목에 적어 둔 제품이다.
    # 견적요청의 제품은 그 뒤에 바뀌었을 수 있으므로 쓰지 않는다. 남은 것이 없으면 비워 두어 다음 발주에서 분석을 받는다.
    op.execute("""
        UPDATE estimate e SET analyzed=coalesce(
            (SELECT array_agg(DISTINCT product) FROM (
                SELECT (line->>'product')::bigint
                FROM (SELECT e.sheet UNION ALL SELECT r.sheet FROM estimate_revision r WHERE r.estimate_id=e.id) s(sheet),
                     jsonb_array_elements(s.sheet->'rows') line
                UNION ALL
                SELECT (part->>'product')::bigint FROM estimate_item i, jsonb_array_elements(i.parts) part WHERE i.estimate_id=e.id
             ) kept(product) WHERE product IS NOT NULL), '{}')
        WHERE quote_id IS NOT NULL
    """)


def downgrade():
    op.execute("ALTER TABLE estimate DROP COLUMN analyzed")
