"""고객사를 화면에서 추가하고 이름을 고친다. 대소문자와 띄어쓰기 개수만 다른 이름은 하나만 둔다."""
from alembic import op
from sqlalchemy import text

revision = "0029"
down_revision = "0028"

SAME_NAME = r"lower(regexp_replace(normalize(btrim(name),NFC),'\s+',' ','g'))"


def upgrade():
    # 어느 것이 맞는지 알 수 없어 합치지 않고 멈춘다. 세는 사이에 더해진 이름을 놓치지 않게 먼저 잠근다.
    op.execute("LOCK TABLE customer IN ACCESS EXCLUSIVE MODE")
    same = op.get_bind().execute(text(f"SELECT count(*) FROM (SELECT 1 FROM customer GROUP BY {SAME_NAME} HAVING count(*)>1) names")).scalar()
    if same:
        raise RuntimeError(f"대소문자나 띄어쓰기만 다른 고객사 이름이 {same}가지 있어 올릴 수 없습니다. 이름을 고치거나 하나만 남긴 뒤 다시 올려 주세요.")
    op.execute(f"""
        ALTER TABLE customer ADD COLUMN version bigint NOT NULL DEFAULT 1;
        CREATE UNIQUE INDEX customer_same_name ON customer ({SAME_NAME});
    """)


def downgrade():
    op.execute("DROP INDEX customer_same_name; ALTER TABLE customer DROP COLUMN version")
