"""요청 품목의 KIT 크기와 제품 조합."""

from alembic import op

revision = "0003"
down_revision = "0002"

SIZE = "CHECK ((kit_width IS NULL) = (kit_height IS NULL) AND kit_width > 0 AND kit_height > 0)"


def upgrade():
    op.execute(f"""
        CREATE TABLE quote_combo (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            quote_id bigint NOT NULL REFERENCES quote ON DELETE CASCADE,
            kit_width double precision, kit_height double precision,
            {SIZE},
            UNIQUE (id, quote_id)
        )
    """)
    # 복합 외래 키로 다른 견적요청의 품목을 묶지 못하게 한다. 조합을 지우면 품목은 남고 연결만 풀린다.
    op.execute(f"""
        ALTER TABLE quote_item
            ADD COLUMN kit_width double precision, ADD COLUMN kit_height double precision,
            ADD COLUMN combo_id bigint,
            ADD CONSTRAINT quote_item_kit_size {SIZE},
            ADD FOREIGN KEY (combo_id, quote_id) REFERENCES quote_combo(id, quote_id)
                ON DELETE SET NULL (combo_id)
    """)
    op.execute("CREATE INDEX quote_item_combo ON quote_item (combo_id) WHERE combo_id IS NOT NULL")


def downgrade():
    op.execute("""
        ALTER TABLE quote_item
            DROP COLUMN combo_id, DROP COLUMN kit_width, DROP COLUMN kit_height
    """)
    op.execute("DROP TABLE quote_combo")
