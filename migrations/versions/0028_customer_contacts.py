"""확인한 메일 주소를 고객사의 담당자로 저장한다."""
from alembic import op

revision = "0028"
down_revision = "0027"


def upgrade():
    op.execute("""
        CREATE TABLE customer_contact (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            customer_id bigint NOT NULL REFERENCES customer,
            name text NOT NULL,
            address text NOT NULL CHECK (address = lower(btrim(address)) AND address <> ''),
            version bigint NOT NULL DEFAULT 1,
            UNIQUE (customer_id, address)
        )
    """)


def downgrade():
    op.execute("DROP TABLE customer_contact")
