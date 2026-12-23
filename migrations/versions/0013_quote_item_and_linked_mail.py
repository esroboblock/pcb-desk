"""견적요청 품목의 요청 수량과 생산 판정을 지운다. 수량은 견적서 표에만 적는다."""

from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade():
    op.execute("ALTER TABLE quote_item DROP COLUMN quantity, DROP COLUMN verdict, DROP COLUMN reason")


def downgrade():
    # 지운 값은 되살릴 수 없어 수량은 모두 1로 둔다. 견적서를 만든 견적요청은 0010처럼 생산 가능으로 본다.
    op.execute("""
        ALTER TABLE quote_item
            ADD COLUMN quantity bigint NOT NULL DEFAULT 1 CHECK (quantity > 0),
            ADD COLUMN verdict text NOT NULL DEFAULT '미판정' CHECK (verdict IN ('미판정', '생산 가능', '생산 불가')),
            ADD COLUMN reason text NOT NULL DEFAULT '',
            ADD CONSTRAINT quote_item_reason CHECK ((verdict = '생산 불가') = (reason <> ''));
        ALTER TABLE quote_item ALTER COLUMN quantity DROP DEFAULT;
        UPDATE quote_item SET verdict='생산 가능' WHERE quote_id IN (SELECT quote_id FROM estimate);
    """)
