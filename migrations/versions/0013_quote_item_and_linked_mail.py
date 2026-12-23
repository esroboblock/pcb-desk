"""견적요청 품목의 요청 수량과 생산 판정을 지우고, 견적서마다 견적요청의 메일을 잇는다."""

from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade():
    op.execute("""
        ALTER TABLE quote_item DROP COLUMN quantity, DROP COLUMN verdict, DROP COLUMN reason;
        INSERT INTO estimate_mail(estimate_id,mid) SELECT e.id,q.mid FROM estimate e JOIN quote q ON q.id=e.quote_id
            ON CONFLICT DO NOTHING;
    """)


def downgrade():
    # 0012는 견적요청의 메일을 늘 따로 보여 주므로 이어 둔 것을 뺀다. 거기에 적은 메모도 사라진다.
    # 지운 값은 되살릴 수 없어 수량은 모두 1로 둔다. 견적서를 만든 견적요청은 0010처럼 생산 가능으로 본다.
    op.execute("""
        ALTER TABLE quote_item
            ADD COLUMN quantity bigint NOT NULL DEFAULT 1 CHECK (quantity > 0),
            ADD COLUMN verdict text NOT NULL DEFAULT '미판정' CHECK (verdict IN ('미판정', '생산 가능', '생산 불가')),
            ADD COLUMN reason text NOT NULL DEFAULT '',
            ADD CONSTRAINT quote_item_reason CHECK ((verdict = '생산 불가') = (reason <> ''));
        DELETE FROM estimate_mail l USING estimate e, quote q WHERE e.id=l.estimate_id AND q.id=e.quote_id AND q.mid=l.mid;
        ALTER TABLE quote_item ALTER COLUMN quantity DROP DEFAULT;
        UPDATE quote_item SET verdict='생산 가능' WHERE quote_id IN (SELECT quote_id FROM estimate);
    """)
