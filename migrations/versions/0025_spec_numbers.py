"""한 번 쓴 작지번호를 사양서를 지운 뒤에도 남겨 다시 쓰지 않게 한다."""
from alembic import op

revision = "0025"
down_revision = "0024"


def upgrade():
    # 저절로 붙인 번호는 날짜마다 1번부터 마지막 순번까지다. 지운 사양서의 번호도 여기에 든다.
    # 형식은 이 버전 앞까지 쓰던 것을 그대로 적는다. 앱에서 형식을 바꿔도 이미 붙인 번호는 바뀌지 않는다.
    op.execute("""
        CREATE TABLE spec_number (number text PRIMARY KEY);
        INSERT INTO spec_number
        SELECT 'W-' || to_char(day,'YYMMDD') || lpad(turn::text,greatest(4,length(turn::text)),'0')
        FROM spec_counter, generate_series(1,last) AS turn
        UNION SELECT number FROM spec_sheet;
    """)


def downgrade():
    op.execute("DROP TABLE spec_number")
