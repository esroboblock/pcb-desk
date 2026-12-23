"""외부 원문 식별자와 발송 요청."""
from alembic import op

revision = "0014_mail"
down_revision = "0013"


def upgrade():
    op.execute("""
        CREATE TABLE external_mail (
            source text NOT NULL, account text NOT NULL, folder text NOT NULL, uid text NOT NULL,
            mid bigint UNIQUE NOT NULL REFERENCES mail,
            original_id text, in_reply_to text, refs text[] NOT NULL DEFAULT '{}',
            collected boolean NOT NULL, sent boolean NOT NULL,
            PRIMARY KEY(source,account,folder,uid)
        );
        CREATE TABLE mail_dispatch (
            request_id uuid PRIMARY KEY,
            source text NOT NULL, account text NOT NULL,
            payload jsonb NOT NULL, parent bigint REFERENCES mail,
            state text NOT NULL DEFAULT 'pending'
                CHECK(state IN ('pending','processing','success','failed','unknown')),
            attempt integer NOT NULL DEFAULT 0,
            updated timestamptz NOT NULL DEFAULT now(),
            result text NOT NULL DEFAULT '',
            mid bigint UNIQUE REFERENCES external_mail(mid),
            CHECK ((state='success') = (mid IS NOT NULL))
        );
        CREATE INDEX dispatch_pending ON mail_dispatch(source,account,updated) WHERE state='pending';
    """)


def downgrade():
    op.execute("""
        LOCK TABLE mail_dispatch, external_mail IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS(SELECT FROM mail_dispatch) OR EXISTS(SELECT FROM external_mail) THEN
                RAISE EXCEPTION '외부 메일 또는 발송 이력이 있어 되돌릴 수 없습니다.';
            END IF;
        END $$;
        DROP TABLE mail_dispatch, external_mail;
    """)
