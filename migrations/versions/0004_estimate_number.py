"""견적서 번호."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.execute("""
        CREATE TABLE estimate_counter (
            day date PRIMARY KEY,
            last bigint NOT NULL CHECK (last > 0)
        )
    """)
    op.execute("ALTER TABLE estimate ADD COLUMN number text")
    op.execute("""
        WITH numbered AS (
            SELECT id, day, row_number() OVER (PARTITION BY day ORDER BY created, id)::text AS seq
            FROM (SELECT id, created, (created AT TIME ZONE 'Asia/Seoul')::date AS day FROM estimate) AS e
        )
        UPDATE estimate SET number = 'E-' || to_char(day, 'YYMMDD') || lpad(seq, greatest(4, length(seq)), '0')
        FROM numbered WHERE numbered.id = estimate.id
    """)
    op.execute("""
        INSERT INTO estimate_counter(day, last)
        SELECT (created AT TIME ZONE 'Asia/Seoul')::date, count(*) FROM estimate GROUP BY 1
    """)
    op.execute("ALTER TABLE estimate ALTER COLUMN number SET NOT NULL, ADD UNIQUE (number)")


def downgrade():
    op.execute("ALTER TABLE estimate DROP COLUMN number")
    op.execute("DROP TABLE estimate_counter")
