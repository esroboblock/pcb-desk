"""사양서가 지금 있는 공정과 찍고 뺀 기록을 둔다."""

from alembic import op
from sqlalchemy import text

revision = "0018"
down_revision = "0017"


def upgrade():
    # 자리와 뺀 기록은 그 자리를 만든 찍은 기록과 사양서, 공정이 늘 같다.
    op.execute("""
        CREATE TABLE process_scan (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            sheet_id bigint NOT NULL REFERENCES spec_sheet,
            process text NOT NULL CHECK (process ~ '^P[0-9]+$'),
            came_from text CHECK (came_from <> process),
            scanned timestamptz NOT NULL,
            UNIQUE (id, sheet_id, process)
        );
        CREATE INDEX process_scan_sheets ON process_scan(sheet_id);
        CREATE TABLE process_place (
            sheet_id bigint PRIMARY KEY REFERENCES spec_sheet,
            process text NOT NULL,
            entered timestamptz NOT NULL,
            scan_id bigint NOT NULL UNIQUE,
            FOREIGN KEY (scan_id, sheet_id, process) REFERENCES process_scan(id, sheet_id, process)
        );
        CREATE TABLE process_removal (
            scan_id bigint PRIMARY KEY,
            sheet_id bigint NOT NULL,
            process text NOT NULL,
            removed timestamptz NOT NULL,
            FOREIGN KEY (scan_id, sheet_id, process) REFERENCES process_scan(id, sheet_id, process)
        );
        CREATE TABLE process_board (
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            version bigint NOT NULL DEFAULT 0
        );
        INSERT INTO process_board DEFAULT VALUES;
    """)


def downgrade():
    # 0017에는 공정 기록을 둘 곳이 없으므로 자료를 지우지 않고 멈춘다. 세는 사이에 찍은 기록을 놓치지 않게 먼저 잠근다.
    op.execute("LOCK TABLE process_scan IN ACCESS EXCLUSIVE MODE")
    left = op.get_bind().execute(text("SELECT count(*) FROM process_scan")).scalar()
    if left:
        raise RuntimeError(f"공정 기록이 {left}건 있어 이전 버전으로 되돌릴 수 없습니다.")
    op.execute("DROP TABLE process_board, process_removal, process_place, process_scan")
