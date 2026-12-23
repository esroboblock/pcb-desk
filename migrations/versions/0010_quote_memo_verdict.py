"""견적요청의 업무 메모와 요청 제품의 생산 판정."""

from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade():
    op.execute("""
        ALTER TABLE quote ADD COLUMN memo text NOT NULL DEFAULT '';
        ALTER TABLE quote_item
            ADD COLUMN verdict text NOT NULL DEFAULT '미판정' CHECK (verdict IN ('미판정', '생산 가능', '생산 불가')),
            ADD COLUMN reason text NOT NULL DEFAULT '',
            ADD CONSTRAINT quote_item_reason CHECK ((verdict = '생산 불가') = (reason <> ''));
    """)
    # 이미 견적서를 만든 견적요청은 생산할 수 있다고 본 것이다.
    op.execute("UPDATE quote_item SET verdict='생산 가능' WHERE quote_id IN (SELECT quote_id FROM estimate)")


def downgrade():
    op.execute("""
        ALTER TABLE quote_item DROP COLUMN verdict, DROP COLUMN reason;
        ALTER TABLE quote DROP COLUMN memo;
    """)
