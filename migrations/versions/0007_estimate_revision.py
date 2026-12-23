"""견적서의 취소와 작성 여부, 완료한 리비전과 발신 시각을 저장."""

from alembic import op
from sqlalchemy import text

revision = "0007"
down_revision = "0006"


def upgrade():
    op.execute("""
        CREATE TABLE estimate_revision (
            estimate_id bigint NOT NULL REFERENCES estimate(id) ON DELETE CASCADE,
            revision integer NOT NULL CHECK (revision > 0),
            sheet jsonb NOT NULL,
            completed timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            sent timestamptz,
            PRIMARY KEY (estimate_id, revision)
        )
    """)
    op.execute("""
        ALTER TABLE estimate
            ADD COLUMN canceled boolean NOT NULL DEFAULT false,
            ADD COLUMN drafting boolean NOT NULL DEFAULT true,
            ADD CHECK (drafting OR NOT canceled)
    """)
    op.execute("ALTER TABLE sales_order ADD COLUMN revision integer")
    # 이미 수주한 제품 견적서는 완료로 본다. 수주한 내용이 리비전 1이고, 그 뒤에 고쳐 저장했으면 리비전 2다.
    op.execute("""
        INSERT INTO estimate_revision(estimate_id, revision, sheet, completed)
        SELECT estimate_id, 1, sheet, created FROM sales_order WHERE sheet IS NOT NULL
    """)
    op.execute("""
        INSERT INTO estimate_revision(estimate_id, revision, sheet)
        SELECT e.id, 2, e.sheet FROM estimate e JOIN sales_order o ON o.estimate_id = e.id
        WHERE o.sheet IS NOT NULL AND e.sheet <> o.sheet
    """)
    op.execute("""
        UPDATE estimate e SET drafting = false FROM sales_order o
        WHERE o.estimate_id = e.id AND o.sheet IS NOT NULL
    """)
    op.execute("UPDATE sales_order SET revision = 1 WHERE sheet IS NOT NULL")
    # 앞의 변경에 딸린 외래 키 검사가 남아 있으면 테이블을 바꿀 수 없다.
    op.execute("SET CONSTRAINTS ALL IMMEDIATE")
    op.execute("""
        ALTER TABLE sales_order
            ADD FOREIGN KEY (estimate_id, revision) REFERENCES estimate_revision(estimate_id, revision),
            ADD CHECK ((revision IS NULL) = (sheet IS NULL))
    """)


def downgrade():
    # 취소와 이전 리비전은 옮길 곳이 없으므로 있으면 되돌리지 않는다.
    if op.get_bind().execute(text("""
        SELECT 1 FROM estimate WHERE canceled UNION ALL SELECT 1 FROM estimate_revision LIMIT 1
    """)).first():
        raise RuntimeError("완료하거나 취소한 견적서가 있어 이전 버전으로 되돌릴 수 없습니다.")
    op.execute("ALTER TABLE sales_order DROP COLUMN revision")
    op.execute("ALTER TABLE estimate DROP COLUMN canceled, DROP COLUMN drafting")
    op.execute("DROP TABLE estimate_revision")
