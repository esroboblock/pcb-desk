"""SMTP 결과와 발신 원본 연결을 분리한다."""
from alembic import op

revision = "0017_sent"
down_revision = "0016"


def upgrade():
    op.execute("""
        ALTER TABLE external_mail
            ADD COLUMN uidvalidity text NOT NULL DEFAULT '',
            DROP CONSTRAINT external_mail_pkey,
            ADD PRIMARY KEY(source,account,folder,uidvalidity,uid);
        CREATE INDEX sent_message_id ON external_mail USING hash(original_id) WHERE sent;

        ALTER TABLE mail_dispatch
            DROP CONSTRAINT mail_dispatch_check,
            ADD COLUMN requester text NOT NULL DEFAULT 'staff',
            ADD COLUMN quote_id bigint REFERENCES quote ON DELETE SET NULL,
            ADD COLUMN estimate_id bigint REFERENCES estimate ON DELETE SET NULL,
            ADD COLUMN order_id bigint REFERENCES sales_order ON DELETE SET NULL,
            ADD COLUMN link_method text CHECK(link_method IN ('legacy','auto','manual')),
            ADD CHECK(num_nonnulls(quote_id,estimate_id,order_id) <= 1);
        UPDATE mail_dispatch SET link_method='legacy' WHERE mid IS NOT NULL;
        UPDATE mail_dispatch d SET quote_id=q.id FROM quote q WHERE q.mid=d.parent;
        ALTER TABLE mail_dispatch ADD CHECK ((mid IS NULL) = (link_method IS NULL));

        CREATE INDEX dispatch_processing ON mail_dispatch(request_id) WHERE state='processing';
        CREATE INDEX dispatch_recent ON mail_dispatch(updated DESC, request_id);
        CREATE TABLE dispatch_key (
            request_id uuid REFERENCES mail_dispatch,
            attempt integer CHECK(attempt > 0),
            message_id text NOT NULL UNIQUE,
            PRIMARY KEY(request_id,attempt)
        );
    """)


def downgrade():
    op.execute("""
        LOCK TABLE mail_dispatch, dispatch_key, external_mail IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS(SELECT FROM mail_dispatch) OR EXISTS(SELECT FROM external_mail) THEN
                RAISE EXCEPTION '외부 메일 또는 발송 이력이 있어 되돌릴 수 없습니다.';
            END IF;
        END $$;
        DROP TABLE dispatch_key;
        DROP INDEX IF EXISTS dispatch_processing, dispatch_recent;
        ALTER TABLE mail_dispatch DROP COLUMN requester, DROP COLUMN quote_id,
            DROP COLUMN estimate_id, DROP COLUMN order_id, DROP COLUMN link_method,
            ADD CHECK ((state='success') = (mid IS NOT NULL));
        DROP INDEX sent_message_id;
        ALTER TABLE external_mail DROP COLUMN uidvalidity,
            ADD PRIMARY KEY(source,account,folder,uid);
    """)
