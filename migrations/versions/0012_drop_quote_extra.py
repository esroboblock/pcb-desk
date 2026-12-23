"""견적요청에 보완 메일을 잇던 표를 지운다. 이어져 있던 메일은 미등록 메일이 된다."""

from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade():
    op.execute("DROP TABLE quote_extra")


def downgrade():
    # 지운 연결은 되살릴 수 없어 빈 표만 만든다.
    op.execute("""
        CREATE TABLE quote_extra (
            mid bigint PRIMARY KEY REFERENCES mail,
            quote_id bigint NOT NULL REFERENCES quote ON DELETE CASCADE
        );
        CREATE INDEX quote_extras ON quote_extra(quote_id);
    """)
