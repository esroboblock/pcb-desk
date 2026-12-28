"""담당자의 전화와 주소 없는 담당자를 받고, 견적요청과 발주에 고객사의 담당자를 잇는다."""
from alembic import op
from sqlalchemy import text

revision = "0030"
down_revision = "0029"


def upgrade():
    # 이어진 담당자는 그 문서의 고객사 것이어야 한다. 담당자를 지우면 연결만 비운다. 전에 만든 것은 비워 둔다.
    op.execute("""
        ALTER TABLE customer_contact ADD COLUMN phone text NOT NULL DEFAULT '',
            DROP CONSTRAINT customer_contact_address_check,
            ADD CONSTRAINT customer_contact_address_check CHECK (address = lower(btrim(address))),
            DROP CONSTRAINT customer_contact_customer_id_address_key,
            ADD UNIQUE (id, customer_id);
        CREATE UNIQUE INDEX customer_contact_address ON customer_contact (customer_id, address) WHERE address <> '';
        ALTER TABLE quote ADD COLUMN contact_id bigint, ADD CONSTRAINT quote_contact
            FOREIGN KEY (contact_id, customer_id) REFERENCES customer_contact (id, customer_id) ON DELETE SET NULL (contact_id);
        ALTER TABLE sales_order ADD COLUMN contact_id bigint, ADD CONSTRAINT sales_order_contact
            FOREIGN KEY (contact_id, customer_id) REFERENCES customer_contact (id, customer_id) ON DELETE SET NULL (contact_id);
    """)


def downgrade():
    # 0029는 주소 없는 담당자를 받지 않는다. 지우지 않고 멈춘다.
    op.execute("LOCK TABLE customer_contact IN ACCESS EXCLUSIVE MODE")
    left = op.get_bind().execute(text("SELECT count(*) FROM customer_contact WHERE address=''")).scalar()
    if left:
        raise RuntimeError(f"메일 주소가 없는 담당자가 {left}명 있어 되돌릴 수 없습니다. 주소를 적거나 지운 뒤 다시 되돌려 주세요.")
    op.execute("""
        ALTER TABLE quote DROP COLUMN contact_id;
        ALTER TABLE sales_order DROP COLUMN contact_id;
        DROP INDEX customer_contact_address;
        ALTER TABLE customer_contact DROP COLUMN phone,
            DROP CONSTRAINT customer_contact_id_customer_id_key,
            DROP CONSTRAINT customer_contact_address_check,
            ADD CONSTRAINT customer_contact_address_check CHECK (address = lower(btrim(address)) AND address <> ''),
            ADD CONSTRAINT customer_contact_customer_id_address_key UNIQUE (customer_id, address);
    """)
