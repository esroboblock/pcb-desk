"""견적요청을 취소한 사유를 두고 제품과 발주 모델에서 SILK 방식을 지운다. SILK TOP/BOT의 색은 그대로다."""
from alembic import op

revision = "0021"
down_revision = "0020"


def upgrade():
    # 전에 취소한 요청의 사유는 알 수 없으므로 비워 둔다. 새로 취소할 때는 서비스가 사유를 받는다.
    op.execute("""
        ALTER TABLE quote
            ADD COLUMN cancel_reason text NOT NULL DEFAULT '',
            ADD CONSTRAINT quote_cancel_reason CHECK (canceled OR cancel_reason = '');
        ALTER TABLE product DROP COLUMN silk_method;
        UPDATE order_model SET spec = spec - 'silk_method' WHERE spec ? 'silk_method';
    """)


def downgrade():
    # 지운 값은 되살릴 수 없어 빈 칸만 만든다. 적어 둔 취소 사유도 사라진다.
    # 0015의 되돌리기가 발주 모델의 사양을 이 값까지 견주므로 사양에도 빈 값을 넣는다.
    op.execute("""
        ALTER TABLE product ADD COLUMN silk_method text;
        UPDATE order_model SET spec = spec || '{"silk_method": null}';
        ALTER TABLE quote DROP COLUMN cancel_reason;
    """)
