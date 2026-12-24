"""사양서를 저장하고 사양서에 든 발주 모델을 잇는다."""

from alembic import op
from sqlalchemy import text

revision = "0017"
down_revision = "0016"


def upgrade():
    op.execute("""
        CREATE TABLE spec_counter (day date PRIMARY KEY, last bigint NOT NULL CHECK (last > 0));
        CREATE TABLE spec_sheet (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            number text NOT NULL UNIQUE,
            made date NOT NULL,
            head jsonb NOT NULL,
            rows jsonb NOT NULL,
            version bigint NOT NULL DEFAULT 1,
            created timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        ALTER TABLE order_model
            ADD COLUMN sheet_id bigint REFERENCES spec_sheet,
            ADD CONSTRAINT order_model_sheet CHECK (sheet_id IS NULL OR status = '투입');
        CREATE INDEX order_model_sheets ON order_model(sheet_id);
    """)


def downgrade():
    # 0016에는 사양서를 둘 곳이 없으므로 자료를 지우지 않고 멈춘다. 세는 사이에 저장한 사양서를 놓치지 않게 먼저 잠근다.
    op.execute("LOCK TABLE spec_sheet IN ACCESS EXCLUSIVE MODE")
    left = op.get_bind().execute(text("SELECT count(*) FROM spec_sheet")).scalar()
    if left:
        raise RuntimeError(f"저장한 사양서가 {left}장 있어 이전 버전으로 되돌릴 수 없습니다. 사양서를 삭제한 뒤 되돌려 주세요.")
    op.execute("""
        ALTER TABLE order_model DROP COLUMN sheet_id;
        DROP TABLE spec_sheet, spec_counter;
    """)
