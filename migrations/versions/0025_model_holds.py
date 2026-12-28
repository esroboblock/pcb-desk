"""사양서를 적는 화면이 쓰고 있는 수주 대기 모델을 잠시 기록한다."""
from alembic import op

revision = "0025"
down_revision = "0024"


def upgrade():
    # screen은 열어 둔 사양서 화면마다 다른 값이다. 사용자를 구분하지 않고 띄워도 화면끼리 구분된다.
    op.execute("""
        CREATE TABLE order_model_hold (
            model_id bigint PRIMARY KEY REFERENCES order_model ON DELETE CASCADE,
            screen text NOT NULL,
            actor_id text NOT NULL,
            holder text NOT NULL,
            until timestamptz NOT NULL
        )
    """)


def downgrade():
    # 몇 분 동안만 쓰는 기록이라 남길 것이 없다.
    op.execute("DROP TABLE order_model_hold")
