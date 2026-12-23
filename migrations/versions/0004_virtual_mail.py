"""메일 원문, 메일함별 상태, 첨부와 보완 관계."""
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.execute("""
        ALTER TABLE mail
            ALTER COLUMN sender_company_id DROP NOT NULL,
            ADD sender_address text,
            ADD recipients text[],
            ADD cc text[],
            ADD sent_at timestamptz,
            ADD received_at timestamptz,
            ADD source text NOT NULL DEFAULT 'legacy',
            ADD message_id text,
            ADD reply_to bigint REFERENCES mail;
        UPDATE mail SET message_id=id::text;
        ALTER TABLE mail ALTER COLUMN message_id SET NOT NULL,
            ALTER COLUMN message_id SET DEFAULT gen_random_uuid()::text,
            ADD UNIQUE(source,message_id);
        CREATE INDEX mail_reply ON mail(reply_to);

        CREATE TABLE mailbox_entry (
            mailbox text NOT NULL,
            mid bigint REFERENCES mail ON DELETE CASCADE,
            sent boolean NOT NULL,
            is_read boolean NOT NULL DEFAULT false,
            PRIMARY KEY(mailbox,mid)
        );
        INSERT INTO mailbox_entry(mailbox,mid,sent) SELECT 'staff',id,false FROM mail;

        -- 기존 샘플과 직접 입력하는 과거 양식도 직원 수신함에 넣는다.
        CREATE FUNCTION receive_legacy() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO mailbox_entry(mailbox,mid,sent) VALUES ('staff',NEW.id,false);
            RETURN NEW;
        END $$;
        CREATE TRIGGER legacy_inbox AFTER INSERT ON mail FOR EACH ROW
            WHEN (NEW.source='legacy') EXECUTE FUNCTION receive_legacy();

        CREATE TABLE mail_file (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            mid bigint NOT NULL REFERENCES mail ON DELETE CASCADE,
            filename text NOT NULL,
            content bytea NOT NULL
        );
        CREATE INDEX mail_files ON mail_file(mid);
        CREATE TABLE quote_extra (
            mid bigint PRIMARY KEY REFERENCES mail,
            quote_id bigint NOT NULL REFERENCES quote ON DELETE CASCADE
        );
        CREATE INDEX quote_extras ON quote_extra(quote_id);
    """)


def downgrade():
    op.execute("""
        ALTER TABLE mail ALTER COLUMN sender_company_id SET NOT NULL;
        DROP TABLE quote_extra, mail_file, mailbox_entry;
        DROP TRIGGER legacy_inbox ON mail;
        DROP FUNCTION receive_legacy();
        ALTER TABLE mail DROP sender_address, DROP recipients, DROP cc, DROP sent_at,
            DROP received_at, DROP source, DROP message_id, DROP reply_to;
    """)
