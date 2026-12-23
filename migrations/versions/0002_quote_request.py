"""견적요청 번호와 상태, 제품 사양, 요청 품목 ARRAY, 키트 없는 견적·수주 품목."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    # 삭제한 번호를 다시 쓰지 않도록 날짜별 마지막 순번을 견적요청과 따로 보관한다.
    op.execute("""
        CREATE TABLE quote_counter (
            day date PRIMARY KEY,
            last bigint NOT NULL CHECK (last > 0)
        )
    """)
    op.execute("""
        ALTER TABLE quote
            ADD COLUMN number text,
            ADD COLUMN canceled boolean NOT NULL DEFAULT false
    """)
    op.execute("""
        WITH numbered AS (
            SELECT id, day, row_number() OVER (PARTITION BY day ORDER BY created, id)::text AS seq
            FROM (SELECT id, created, (created AT TIME ZONE 'Asia/Seoul')::date AS day FROM quote) AS q
        )
        UPDATE quote SET number = 'Q' || to_char(day, 'YYMMDD') || lpad(seq, greatest(4, length(seq)), '0')
        FROM numbered WHERE numbered.id = quote.id
    """)
    op.execute("""
        INSERT INTO quote_counter(day, last)
        SELECT (created AT TIME ZONE 'Asia/Seoul')::date, count(*) FROM quote GROUP BY 1
    """)
    op.execute("ALTER TABLE quote ALTER COLUMN number SET NOT NULL, ADD UNIQUE (number)")

    op.execute("""
        ALTER TABLE product
            ADD COLUMN cu_inner text, ADD COLUMN cu_outer text,
            ADD COLUMN psr_top text, ADD COLUMN psr_bottom text,
            ADD COLUMN silk_top text, ADD COLUMN silk_bottom text,
            ADD COLUMN finish text,
            ADD COLUMN drill_holes bigint CHECK (drill_holes >= 0),
            ADD COLUMN min_drill double precision CHECK (min_drill > 0),
            ADD COLUMN min_line text, ADD COLUMN min_gap text,
            ADD COLUMN vcut text, ADD COLUMN via text, ADD COLUMN silk_method text
    """)

    # array_none은 ARRAY 없음, 세 값이 모두 비어 있으면 미입력이다.
    op.execute("""
        ALTER TABLE quote_item
            ADD COLUMN array_none boolean NOT NULL DEFAULT false,
            ADD COLUMN array_cols bigint CHECK (array_cols > 0),
            ADD COLUMN array_rows bigint CHECK (array_rows > 0),
            ADD CHECK ((array_cols IS NULL) = (array_rows IS NULL)),
            ADD CHECK (NOT array_none OR array_cols IS NULL)
    """)

    # 키트 견적서는 kit_id와 composition을, 제품 견적서는 생성 당시 사양인 specs를 갖는다.
    for table in ("estimate_item", "sales_order_item"):
        op.execute(f"""
            ALTER TABLE {table}
                ALTER COLUMN kit_id DROP NOT NULL,
                ALTER COLUMN composition DROP NOT NULL,
                ADD COLUMN specs jsonb,
                ADD CHECK ((kit_id IS NULL) = (specs IS NOT NULL) AND (kit_id IS NULL) = (composition IS NULL))
        """)


def downgrade():
    # 제품 견적서나 수주가 있으면 NOT NULL 복원에서 실패하며 아무것도 바뀌지 않는다.
    for table in ("sales_order_item", "estimate_item"):
        op.execute(f"""
            ALTER TABLE {table}
                DROP COLUMN specs,
                ALTER COLUMN composition SET NOT NULL,
                ALTER COLUMN kit_id SET NOT NULL
        """)
    op.execute("""
        ALTER TABLE quote_item
            DROP COLUMN array_none, DROP COLUMN array_cols, DROP COLUMN array_rows
    """)
    op.execute("""
        ALTER TABLE product
            DROP COLUMN cu_inner, DROP COLUMN cu_outer, DROP COLUMN psr_top, DROP COLUMN psr_bottom,
            DROP COLUMN silk_top, DROP COLUMN silk_bottom, DROP COLUMN finish, DROP COLUMN drill_holes,
            DROP COLUMN min_drill, DROP COLUMN min_line, DROP COLUMN min_gap, DROP COLUMN vcut,
            DROP COLUMN via, DROP COLUMN silk_method
    """)
    op.execute("ALTER TABLE quote DROP COLUMN number, DROP COLUMN canceled")
    op.execute("DROP TABLE quote_counter")
