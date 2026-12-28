"""중간에 멈춘 사양서를 회수한 시각과 사유, 그때 있던 공정을 기록한다."""
from alembic import op
from sqlalchemy import text

revision = "0023"
down_revision = "0022"


def upgrade():
    # 상태는 저장하지 않는다. 회수한 시각이 있으면 회수, 빼지 않은 공정 기록이 있으면 진행, 아니면 등록이다.
    op.execute("""
        ALTER TABLE spec_sheet
            ADD COLUMN recalled timestamptz,
            ADD COLUMN recall_reason text NOT NULL DEFAULT '',
            ADD COLUMN recalled_from text,
            ADD CONSTRAINT spec_sheet_recall CHECK ((recalled IS NULL) = (recall_reason = '')),
            ADD CONSTRAINT spec_sheet_recalled_from CHECK (recalled_from IS NULL OR recalled IS NOT NULL);
    """)


def downgrade():
    # 회수할 때 모델을 수주로 돌려보내 어느 모델이 들어 있었는지 되살릴 수 없으므로 멈춘다. 세는 사이에 회수한 것을 놓치지 않게 먼저 잠근다.
    op.execute("LOCK TABLE spec_sheet IN ACCESS EXCLUSIVE MODE")
    left = op.get_bind().execute(text("SELECT count(*) FROM spec_sheet WHERE recalled IS NOT NULL")).scalar()
    if left:
        raise RuntimeError(f"회수한 사양서가 {left}장 있어 이전 버전으로 되돌릴 수 없습니다.")
    op.execute("ALTER TABLE spec_sheet DROP COLUMN recalled, DROP COLUMN recall_reason, DROP COLUMN recalled_from")
