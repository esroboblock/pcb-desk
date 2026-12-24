"""업무 대상과 독립적으로 행위와 당시 주체를 보존한다."""
from alembic import op

revision = "0018_history"
down_revision = "0017_sent"


def upgrade():
    op.execute("""
        CREATE TABLE business_history (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            area text NOT NULL,
            target_kind text NOT NULL,
            target_id text NOT NULL,
            action text NOT NULL,
            related_id bigint,
            attempt integer CHECK (attempt >= 0),
            actor_kind text NOT NULL CHECK (actor_kind IN ('user','system')),
            actor_id text NOT NULL,
            display_name text NOT NULL
        );
        CREATE INDEX history_target ON business_history(target_kind,target_id,id);
    """)


def downgrade():
    op.execute("""
        LOCK TABLE business_history IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS(SELECT FROM business_history) THEN
                RAISE EXCEPTION '업무 이력이 있어 되돌릴 수 없습니다.';
            END IF;
        END $$;
        DROP TABLE business_history;
    """)
