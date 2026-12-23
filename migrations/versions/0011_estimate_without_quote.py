"""견적요청 없이 고객사만 골라 만드는 견적서."""

from alembic import op
from sqlalchemy import text

revision = "0011"
down_revision = "0010"


def upgrade():
    # 견적요청이 있으면 고객사는 견적요청에서 읽으므로 둘 중 하나만 갖는다.
    op.execute("""
        ALTER TABLE estimate
            ALTER COLUMN quote_id DROP NOT NULL,
            ADD COLUMN customer_id bigint REFERENCES customer,
            ADD CONSTRAINT estimate_source CHECK ((quote_id IS NULL) <> (customer_id IS NULL))
    """)


def downgrade():
    if op.get_bind().execute(text("SELECT 1 FROM estimate WHERE quote_id IS NULL LIMIT 1")).first():
        raise RuntimeError("견적요청 없이 만든 견적서가 있어 이전 버전으로 되돌릴 수 없습니다.")
    op.execute("ALTER TABLE estimate DROP COLUMN customer_id, ALTER COLUMN quote_id SET NOT NULL")
