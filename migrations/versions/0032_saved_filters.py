"""조회 조건에 이름을 붙여 저장하는 개인 필터를 저장한다."""
from alembic import op

revision = "0032"
down_revision = "0031"


def upgrade():
    # 이름은 고객사, 태그와 같은 식으로 견준다(0029, 0031). 결과로 나온 메일은 저장하지 않으므로 다른 표와 잇지 않는다.
    op.execute(r"""
        CREATE TABLE saved_filter (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            owner_id text NOT NULL,
            target_kind text NOT NULL,
            name text NOT NULL,
            conditions jsonb NOT NULL,
            version bigint NOT NULL DEFAULT 1
        );
        CREATE UNIQUE INDEX saved_filter_same_name ON saved_filter (owner_id, target_kind, lower(regexp_replace(normalize(btrim(name),NFC),'\s+',' ','g')));
    """)


def downgrade():
    op.execute("DROP TABLE saved_filter")
