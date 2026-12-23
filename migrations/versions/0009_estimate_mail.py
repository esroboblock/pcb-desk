"""견적서에 연결한 메일과 메모."""

from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade():
    # 견적요청의 최초 메일은 quote.mid에 있으므로 여기에 넣지 않는다.
    op.execute("""
        CREATE TABLE estimate_mail (
            estimate_id bigint REFERENCES estimate ON DELETE CASCADE,
            mid bigint REFERENCES mail,
            note text NOT NULL DEFAULT '',
            PRIMARY KEY (estimate_id, mid)
        );
        CREATE INDEX estimate_mails ON estimate_mail(mid);
    """)


def downgrade():
    op.execute("DROP TABLE estimate_mail")
