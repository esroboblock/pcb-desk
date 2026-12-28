"""한 번 쓴 작지번호를 사양서를 지운 뒤에도 남겨 다시 쓰지 않게 한다."""
from alembic import op

revision = "0027"
down_revision = "0026"


def upgrade():
    # 전에 지운 사양서의 번호는 알 수 없다.
    op.execute("""
        CREATE TABLE spec_number (number text PRIMARY KEY);
        INSERT INTO spec_number SELECT number FROM spec_sheet;
    """)


def downgrade():
    op.execute("DROP TABLE spec_number")
