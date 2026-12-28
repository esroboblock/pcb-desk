"""견적서를 완료할 때의 제품 사양을 리비전과 함께 저장한다."""
from alembic import op

revision = "0024"
down_revision = "0023"


def upgrade():
    # 이미 완료한 리비전은 그때의 사양을 알 수 없으므로 비워 둔다. 빈 객체는 이어진 제품이 없는 것이다.
    op.execute("ALTER TABLE estimate_revision ADD COLUMN specs jsonb CHECK (jsonb_typeof(specs) = 'object')")


def downgrade():
    op.execute("ALTER TABLE estimate_revision DROP COLUMN specs")
