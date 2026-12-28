"""발주에 올린 신규 모델의 제품 분석을 기록한다. 이미 올라간 모델은 분석 대상이 아닌 것(빈 값)으로 두어 상태가 그대로다."""
from alembic import op

revision = "0022"
down_revision = "0021"


def upgrade():
    # 화면의 '분석' 상태는 저장하지 않고 대기이면서 분석 중인 것으로 계산한다. 취소했다 재개하면 저절로 앞 상태가 된다.
    op.execute("""
        ALTER TABLE order_model
            ADD COLUMN analysis text NOT NULL DEFAULT '' CHECK (analysis IN ('', '분석', '완료')),
            ADD CONSTRAINT order_model_analyzed CHECK (status <> '투입' OR analysis <> '분석');
    """)


def downgrade():
    # 분석 중인 모델은 대기가 된다. 분석을 마쳤는지도 사라진다.
    op.execute("ALTER TABLE order_model DROP COLUMN analysis")
