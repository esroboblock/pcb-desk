"""잘못 누른 발신 기록을 되돌린 시각과 사유를 저장한다."""
from alembic import op
from sqlalchemy import text

revision = "0033"
down_revision = "0032"


def upgrade():
    # 다시 보냈다가 또 되돌려도 앞의 사유가 남게 되돌릴 때마다 한 줄을 더한다. 누가 했는지는 업무 이력에 있다.
    op.execute("""
        CREATE TABLE estimate_unsend (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            estimate_id bigint NOT NULL,
            revision integer NOT NULL,
            sent timestamptz NOT NULL,
            undone timestamptz NOT NULL DEFAULT now(),
            reason text NOT NULL CHECK (reason <> ''),
            FOREIGN KEY (estimate_id, revision) REFERENCES estimate_revision(estimate_id, revision) ON DELETE CASCADE
        );
        CREATE INDEX estimate_unsend_revision ON estimate_unsend (estimate_id, revision);
    """)


def downgrade():
    # 이전 버전은 되돌린 기록을 몰라 보낸 적이 있는 견적서를 삭제할 수 있으므로 멈춘다. 세는 사이에 더한 것을 놓치지 않게 먼저 잠근다.
    op.execute("LOCK TABLE estimate_unsend IN ACCESS EXCLUSIVE MODE")
    left = op.get_bind().execute(text("SELECT count(*) FROM estimate_unsend")).scalar()
    if left:
        raise RuntimeError(f"되돌린 발신 기록이 {left}건 있어 이전 버전으로 되돌릴 수 없습니다.")
    op.execute("DROP TABLE estimate_unsend")
