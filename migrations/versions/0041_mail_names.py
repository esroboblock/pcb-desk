"""받는 사람과 참조의 표시 이름을 저장할 칸을 더한다. 이미 있는 메일은 이름을 모르므로 비워 둔다."""
from alembic import op

revision = "0041"
down_revision = "0040"


def upgrade():
    op.execute("""
        ALTER TABLE mail ADD recipient_names text[], ADD cc_names text[],
            ADD CONSTRAINT mail_recipient_names CHECK (recipient_names IS NULL OR cardinality(recipient_names) IS NOT DISTINCT FROM cardinality(recipients)),
            ADD CONSTRAINT mail_cc_names CHECK (cc_names IS NULL OR cardinality(cc_names) IS NOT DISTINCT FROM cardinality(cc));
    """)


def downgrade():
    op.execute("ALTER TABLE mail DROP recipient_names, DROP cc_names")
