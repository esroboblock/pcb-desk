"""견적 작성 중 바뀐 사양의 재분석 판단과 개정 폐기용 분석 상태."""
from alembic import op

revision = "0039"
down_revision = "0038"

ESTIMATE = """
    CREATE OR REPLACE VIEW estimate AS
        SELECT id,CASE WHEN mid IS NOT NULL THEN id END AS quote_id,estimate_created AS created,
               version,number,sheet,canceled,drafting,CASE WHEN mid IS NULL THEN customer_id END AS customer_id,
               analyzed,stage FROM quote WHERE stage IN ('견적 대기','작성 중','발행 완료','발송 완료')
"""
INITIAL = "confirmed_at IS NOT NULL AND analysis_result IN ('완료','승계')"
PENDING = """
    SELECT quote_id,jsonb_agg(jsonb_build_object('item',id,'state','판단','mandatory',true,'before',NULL)
                              ORDER BY id) AS items
    FROM quote_item WHERE (type='신규' OR product_id IS NULL) AND NOT sales_removed AND NOT initial_done GROUP BY quote_id
"""


def upgrade():
    op.execute(f"""
        ALTER TABLE quote ADD COLUMN reanalysis jsonb NOT NULL DEFAULT '[]'
            CHECK (jsonb_typeof(reanalysis)='array'), ADD COLUMN revision_analysis jsonb;
        ALTER TABLE quote_item ADD COLUMN initial_done boolean NOT NULL DEFAULT false;
        -- 기존 검토 버전은 화면의 저장 충돌을 감지하므로 이관 자체로 올리지 않는다.
        ALTER TABLE quote_item DISABLE TRIGGER advance_item_review;
        UPDATE quote_item SET initial_done=true WHERE {INITIAL};
        ALTER TABLE quote_item ENABLE TRIGGER advance_item_review;
        UPDATE quote q SET reanalysis=p.items FROM ({PENDING}) p
        WHERE q.id=p.quote_id AND q.drafting AND q.estimate_created IS NOT NULL;
    """)
    op.execute(ESTIMATE + " OR (stage='분석 중' AND estimate_created IS NOT NULL)")


def downgrade():
    op.execute("LOCK TABLE quote,quote_item IN ACCESS EXCLUSIVE MODE")
    changed = op.get_bind().exec_driver_sql(f"""
        SELECT EXISTS (
            SELECT FROM quote q LEFT JOIN ({PENDING}) p ON p.quote_id=q.id
            WHERE q.revision_analysis IS NOT NULL OR (q.stage='분석 중' AND q.estimate_created IS NOT NULL)
                OR (q.reanalysis<>'[]' AND q.reanalysis IS DISTINCT FROM p.items)
            UNION ALL SELECT FROM quote_item WHERE initial_done AND NOT ({INITIAL})
        )
    """).scalar()
    if changed:
        raise RuntimeError("재분석 진행 내역을 이전 버전에 보존할 수 없습니다.")
    op.execute(ESTIMATE)
    op.execute("""
        ALTER TABLE quote_item DROP COLUMN initial_done;
        ALTER TABLE quote DROP COLUMN reanalysis,DROP COLUMN revision_analysis;
    """)
