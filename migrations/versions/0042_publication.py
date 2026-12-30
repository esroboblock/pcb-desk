"""기존 발행과 번호를 그대로 두고 신규 문서만 발행 정보를 기록한다."""
from alembic import op

revision = "0042"
down_revision = "0041"


def upgrade():
    op.execute("""
        ALTER TABLE quote ALTER number DROP NOT NULL,
            ADD extensions jsonb NOT NULL DEFAULT '{}';
        ALTER TABLE quote_revision ADD publication jsonb;
        ALTER TABLE spec_sheet ALTER number DROP NOT NULL,
            ADD extensions jsonb NOT NULL DEFAULT '{}', ADD publication jsonb,
            ADD requested_number text, ADD source_id bigint REFERENCES spec_sheet;
        CREATE TABLE spec_claim (
            model_id bigint PRIMARY KEY REFERENCES order_model,
            sheet_id bigint NOT NULL REFERENCES spec_sheet ON DELETE CASCADE,
            evidence jsonb NOT NULL
        );
        CREATE INDEX spec_claim_sheet ON spec_claim(sheet_id);
        CREATE TABLE publication_task (
            kind text, document_id bigint, revision integer, task text,
            done boolean NOT NULL DEFAULT false,
            PRIMARY KEY(kind,document_id,revision,task)
        );
    """)


def downgrade():
    op.execute("""
        LOCK TABLE quote,quote_revision,spec_sheet IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM quote WHERE number IS NULL OR extensions <> '{}')
            OR EXISTS (SELECT FROM quote_revision WHERE publication IS NOT NULL)
            OR EXISTS (SELECT FROM spec_sheet WHERE number IS NULL OR publication IS NOT NULL)
            THEN RAISE EXCEPTION '발행 전환 후 작성한 자료가 있습니다. 백업을 복구하세요.'; END IF;
        END $$;
        DROP TABLE publication_task,spec_claim;
        ALTER TABLE spec_sheet ALTER number SET NOT NULL, DROP extensions, DROP publication,
            DROP requested_number, DROP source_id;
        ALTER TABLE quote_revision DROP publication;
        ALTER TABLE quote ALTER number SET NOT NULL, DROP extensions;
    """)
