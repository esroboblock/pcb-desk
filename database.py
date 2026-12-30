import os
from pathlib import Path

import psycopg
from alembic.config import Config
from alembic.script import ScriptDirectory


def connect():
    url = os.environ.get("DATABASE_URL")
    if not url or not url.strip():
        raise SystemExit("PostgreSQL 18 접속 정보 DATABASE_URL을 설정하세요.")
    return psycopg.connect(url)


def check_database(*, allow_demo=True):
    config = Config(str(Path(__file__).with_name("alembic.ini")))
    head = ScriptDirectory.from_config(config).get_current_head()
    try:
        with connect() as db:
            db.execute("SET TRANSACTION READ ONLY")
            if not allow_demo and db.execute("SELECT to_regclass('demo_state')").fetchone()[0]:
                raise SystemExit("하위 경로에서는 데모 DB를 사용할 수 없습니다. 별도 DATABASE_URL을 지정하세요.")
            versions = db.execute("SELECT version_num FROM alembic_version").fetchall()
            if versions != [(head,)]:
                raise SystemExit("DB 버전을 확인하고 alembic upgrade head 를 실행하세요.")
            missing = db.execute("""
                SELECT name FROM unnest(ARRAY[
                    'business_history', 'external_mail', 'mail_dispatch', 'dispatch_key', 'mailbox_entry', 'mail_file', 'customer', 'customer_contact', 'mail', 'tag', 'mail_tag', 'saved_filter', 'quote', 'quote_counter', 'quote_combo', 'quote_item', 'quote_item_spec_review', 'quote_price', 'quote_price_review', 'quote_price_conversion',
                    'product', 'kit', 'kit_product', 'estimate_counter', 'legacy_estimate_map', 'quote_revision', 'quote_mail', 'quote_send', 'quote_unsend', 'estimate', 'estimate_item', 'estimate_revision', 'estimate_unsend', 'estimate_mail',
                    'order_counter', 'sales_order', 'sales_order_item', 'order_model', 'order_model_hold', 'order_mail', 'spec_counter', 'spec_number', 'spec_sheet',
                    'process_scan', 'process_place', 'process_removal', 'process_board'
                ]) AS tables(name) WHERE to_regclass(name) IS NULL
            """).fetchall()
            if missing:
                names = ", ".join(name for name, in missing)
                raise SystemExit(f"필수 테이블({names})이 없습니다. DATABASE_URL을 확인하고 스키마를 복구하세요.")
    except psycopg.errors.UndefinedTable:
        raise SystemExit("DB 초기화가 필요합니다. alembic upgrade head 를 실행하세요.") from None
    except psycopg.Error:
        raise SystemExit("DB에 접근할 수 없습니다. DATABASE_URL과 PostgreSQL 연결 및 권한을 확인하세요.") from None
