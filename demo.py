"""Compose 전용 데모 자료 준비와 초기화."""

import argparse
import os

import samples
from database import check_database, connect

DEMO_URL = "postgresql://pcb_demo@/pcb_demo?host=/var/run/postgresql"


def populate(db, *, reset=False):
    with db.transaction():
        if not db.execute("SELECT to_regclass('demo_state')").fetchone()[0]:
            raise SystemExit("데모 전용 DB 표식이 없습니다.")
        state = db.execute("SELECT seeded FROM demo_state WHERE singleton FOR UPDATE").fetchone()
        if not state:
            raise SystemExit("데모 상태를 확인할 수 없습니다.")
        if reset:
            db.execute("""
                TRUNCATE spec_claim, publication_task, business_history, saved_filter, mail_tag, tag, process_removal, process_place, process_scan, sales_order_item, order_model_hold, order_model, spec_sheet, spec_number, spec_counter, order_mail, sales_order, order_counter, quote_unsend, quote_send, order_price_review, quote_revision_price, quote_revision, quote_mail, legacy_estimate_map,
                         estimate_item, quote_price_conversion, quote_price_review, quote_price, quote_item_spec_review, quote_item, quote_combo, quote, dispatch_key, mail_dispatch, external_mail, mailbox_entry, mail_file, quote_counter, estimate_counter,
                         kit_product, kit, product, mail, customer_contact, customer RESTART IDENTITY
            """)
            # 열려 있는 공정 화면이 비워진 것을 알도록 번호는 되돌리지 않고 올린다.
            db.execute("UPDATE process_board SET version=version+1")
        elif state[0]:
            print("데모 자료가 이미 준비되었습니다.")
            return
        samples.insert(db)
        db.execute("UPDATE demo_state SET seeded=true WHERE singleton")
    print("데모 자료 준비 완료")


def run(*, reset=False):
    if os.environ.get("DATABASE_URL") != DEMO_URL:
        raise SystemExit("Compose 전용 데모 DB에서만 실행할 수 있습니다.")
    check_database()
    with connect() as db:
        target = db.execute("SELECT current_database(), current_user, current_schema()").fetchone()
        if target != ("pcb_demo", "pcb_demo", "public"):
            raise SystemExit("데모 DB 접속 대상을 확인하세요.")
        populate(db, reset=reset)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["seed", "reset"])
    parser.add_argument("--confirm")
    args = parser.parse_args()
    if args.action == "reset" and args.confirm != "pcb_demo":
        parser.error("데모 자료를 모두 삭제하려면 --confirm pcb_demo 를 지정하세요.")
    run(reset=args.action == "reset")
