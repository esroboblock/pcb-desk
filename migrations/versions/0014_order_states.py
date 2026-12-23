"""수주를 대기, 등록, 취소로 나누고 견적서 없이 발주 메일만으로도 만들 수 있게 한다."""

from alembic import op
from sqlalchemy import text

revision = "0014"
down_revision = "0013"

# 0013은 수주 번호를 저장하지 않고 id로 만들어 보여 준다.
OLD_NUMBER = "'SO-' || lpad(id::text, greatest(4, length(id::text)), '0')"


def upgrade():
    op.execute("""
        CREATE TABLE order_counter (day date PRIMARY KEY, last bigint NOT NULL CHECK (last > 0));
        ALTER TABLE sales_order
            DROP CONSTRAINT sales_order_estimate_id_key,
            DROP CONSTRAINT sales_order_check,
            ALTER COLUMN estimate_id DROP NOT NULL,
            ALTER COLUMN due_date DROP NOT NULL,
            ADD COLUMN customer_id bigint REFERENCES customer,
            ADD COLUMN number text UNIQUE,
            ADD COLUMN registered timestamptz,
            ADD COLUMN canceled boolean NOT NULL DEFAULT false,
            ADD COLUMN cancel_reason text NOT NULL DEFAULT '',
            ADD COLUMN memo text NOT NULL DEFAULT '',
            ADD COLUMN version bigint NOT NULL DEFAULT 1;
    """)
    op.execute(f"""
        UPDATE sales_order o SET number={OLD_NUMBER}, registered=created,
            customer_id=(SELECT coalesce(q.customer_id, e.customer_id) FROM estimate e LEFT JOIN quote q ON q.id=e.quote_id
                         WHERE e.id=o.estimate_id)
    """)
    op.execute("""
        ALTER TABLE sales_order
            ALTER COLUMN customer_id SET NOT NULL,
            ADD CONSTRAINT sales_order_revision CHECK (revision IS NULL OR estimate_id IS NOT NULL),
            ADD CONSTRAINT sales_order_registered CHECK (registered IS NULL OR number IS NOT NULL),
            ADD CONSTRAINT sales_order_canceled CHECK (canceled = (cancel_reason <> ''));
        CREATE INDEX sales_order_estimate ON sales_order(estimate_id);
        CREATE TABLE order_mail (
            order_id bigint REFERENCES sales_order ON DELETE CASCADE,
            mid bigint REFERENCES mail,
            note text NOT NULL DEFAULT '',
            linked timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (order_id, mid)
        );
        CREATE INDEX order_mails ON order_mail(mid);
    """)


def downgrade():
    # 0013이 나타낼 수 없는 수주가 있으면 자료를 지우지 않고 멈춘다.
    left = op.get_bind().execute(text(f"""
        SELECT count(*) FROM sales_order o
        WHERE number IS DISTINCT FROM {OLD_NUMBER} OR registered IS DISTINCT FROM created OR canceled OR memo<>''
           OR estimate_id IS NULL OR due_date IS NULL OR (revision IS NULL) <> (sheet IS NULL)
           OR EXISTS (SELECT 1 FROM order_mail WHERE order_id=o.id)
           OR EXISTS (SELECT 1 FROM sales_order p WHERE p.estimate_id=o.estimate_id AND p.id<>o.id)
    """)).scalar()
    if left:
        raise RuntimeError(f"이전 버전에 그대로 옮길 수 없는 수주가 {left}건 있어 되돌릴 수 없습니다.")
    op.execute("""
        DROP TABLE order_mail, order_counter;
        ALTER TABLE sales_order
            DROP COLUMN customer_id, DROP COLUMN number, DROP COLUMN registered, DROP COLUMN canceled,
            DROP COLUMN cancel_reason, DROP COLUMN memo, DROP COLUMN version,
            DROP CONSTRAINT sales_order_revision,
            ALTER COLUMN estimate_id SET NOT NULL,
            ALTER COLUMN due_date SET NOT NULL,
            ADD CONSTRAINT sales_order_check CHECK ((revision IS NULL) = (sheet IS NULL));
        DROP INDEX sales_order_estimate;
        ALTER TABLE sales_order ADD CONSTRAINT sales_order_estimate_id_key UNIQUE (estimate_id);
    """)
