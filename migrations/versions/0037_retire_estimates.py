"""대응표와 원본을 대조한 뒤 분리된 견적서 표를 제거한다."""
from alembic import op

revision = "0037"
down_revision = "0036"


def upgrade():
    db = op.get_bind()
    op.execute("""
        LOCK TABLE quote,legacy_estimate,legacy_estimate_revision,legacy_estimate_mail,legacy_estimate_unsend,
            legacy_estimate_map,quote_revision,quote_mail,quote_send,quote_unsend IN ACCESS EXCLUSIVE MODE;
    """)
    checks = {
        "견적서": """
            SELECT e.id FROM legacy_estimate e FULL JOIN legacy_estimate_map m ON e.id=m.estimate_id
            LEFT JOIN quote q ON q.id=m.quote_id
            WHERE e.id IS NULL OR q.id IS NULL OR
            (e.number,e.created,e.version,e.sheet,e.drafting,e.canceled,e.analyzed,e.quote_id)
            IS DISTINCT FROM
            (q.number,q.estimate_created,q.version,q.sheet,q.drafting,q.canceled,q.analyzed,m.source_quote_id)
        """,
        "고객사": """
            SELECT e.id FROM legacy_estimate e JOIN legacy_estimate_map m ON m.estimate_id=e.id
            JOIN quote q ON q.id=m.quote_id LEFT JOIN quote original ON original.id=e.quote_id
            WHERE q.customer_id IS DISTINCT FROM coalesce(e.customer_id,original.customer_id)
        """,
        "이전 요청": """
            SELECT q.id FROM quote q LEFT JOIN legacy_estimate_map m ON q.id=m.quote_id
            WHERE q.mid IS NOT NULL AND (q.legacy_number IS NULL OR q.number=q.legacy_number
                OR (m.estimate_id IS NOT NULL AND m.source_quote_id IS DISTINCT FROM q.id))
        """,
        "발행본": """
            SELECT m.quote_id,r.revision,r.sheet,r.completed,r.sent,r.specs FROM legacy_estimate_revision r
            JOIN legacy_estimate_map m USING(estimate_id)
            EXCEPT ALL SELECT * FROM quote_revision
        """,
        "추가 발행본": """
            SELECT * FROM quote_revision EXCEPT ALL
            SELECT m.quote_id,r.revision,r.sheet,r.completed,r.sent,r.specs FROM legacy_estimate_revision r
            JOIN legacy_estimate_map m USING(estimate_id)
        """,
        "추가 메일": """
            SELECT * FROM quote_mail EXCEPT ALL (
                SELECT m.quote_id,a.mid,a.note FROM legacy_estimate_mail a JOIN legacy_estimate_map m USING(estimate_id)
                UNION
                SELECT m.quote_id,q.mid,'' FROM legacy_estimate_map m JOIN quote q ON q.id=m.source_quote_id
                WHERE q.mid IS NOT NULL AND NOT m.source_mail_linked
            )
        """,
        "관련 메일": """
            SELECT m.quote_id,a.mid,a.note FROM legacy_estimate_mail a JOIN legacy_estimate_map m USING(estimate_id)
            EXCEPT ALL SELECT * FROM quote_mail
        """,
        "원본 메일": """
            SELECT m.quote_id,q.mid FROM legacy_estimate_map m JOIN quote q ON m.source_quote_id=q.id
            WHERE q.mid IS NOT NULL EXCEPT SELECT quote_id,mid FROM quote_mail
        """,
        "발신 정정": """
            SELECT u.id,m.quote_id,u.revision,u.sent,u.undone,u.reason FROM legacy_estimate_unsend u
            JOIN legacy_estimate_map m USING(estimate_id)
            EXCEPT ALL SELECT u.id,u.quote_id,u.revision,s.sent,u.undone,u.reason FROM quote_unsend u
            JOIN quote_send s ON u.send_id=s.id
        """,
        "발신 횟수": """
            SELECT 1 WHERE (SELECT count(*) FROM quote_unsend)<>(SELECT count(*) FROM legacy_estimate_unsend)
                OR (SELECT count(*) FROM quote_send)<>(SELECT count(*) FROM legacy_estimate_unsend)
                   +(SELECT count(*) FROM legacy_estimate_revision WHERE sent IS NOT NULL)
        """,
        "유효 발신": """
            SELECT m.quote_id,r.revision,r.sent FROM legacy_estimate_revision r
            JOIN legacy_estimate_map m USING(estimate_id) WHERE r.sent IS NOT NULL
            EXCEPT ALL SELECT s.quote_id,s.revision,s.sent FROM quote_send s
            LEFT JOIN quote_unsend u ON u.send_id=s.id WHERE u.id IS NULL
        """,
    }
    for name, query in checks.items():
        if db.exec_driver_sql(f"SELECT EXISTS ({query})").scalar():
            raise RuntimeError(f"{name} 이관 대조가 맞지 않아 이전 표를 유지합니다.")
    op.execute("DROP TABLE legacy_estimate_unsend,legacy_estimate_mail,legacy_estimate_revision,legacy_estimate")


def downgrade():
    # 0036으로 되돌리면 당시 대조하던 견적서 표도 다시 만든다.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM quote_send s LEFT JOIN quote_unsend u ON u.send_id=s.id
                       WHERE u.id IS NULL GROUP BY s.quote_id,s.revision HAVING count(*)>1)
                OR EXISTS (SELECT FROM quote WHERE canceled AND NOT drafting) THEN
                RAISE EXCEPTION '복수 발신 또는 발행 후 취소를 이전 구조로 보존할 수 없습니다. 전환 전 백업을 사용하세요.';
            END IF;
        END $$;
        CREATE TABLE legacy_estimate (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            quote_id bigint REFERENCES quote,
            created timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            version bigint NOT NULL DEFAULT 1,number text NOT NULL UNIQUE,sheet jsonb,
            canceled boolean NOT NULL DEFAULT false,drafting boolean NOT NULL DEFAULT true,
            customer_id bigint REFERENCES customer,analyzed bigint[] NOT NULL DEFAULT '{}',
            CONSTRAINT estimate_check CHECK (drafting OR NOT canceled),
            CONSTRAINT estimate_source CHECK ((quote_id IS NULL) <> (customer_id IS NULL))
        );
        CREATE TABLE legacy_estimate_revision (
            estimate_id bigint REFERENCES legacy_estimate ON DELETE CASCADE,
            revision integer CHECK (revision>0),sheet jsonb NOT NULL,
            completed timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,sent timestamptz,
            specs jsonb CHECK (jsonb_typeof(specs)='object'),PRIMARY KEY(estimate_id,revision)
        );
        CREATE TABLE legacy_estimate_mail (
            estimate_id bigint REFERENCES legacy_estimate ON DELETE CASCADE,
            mid bigint REFERENCES mail,note text NOT NULL DEFAULT '',PRIMARY KEY (estimate_id,mid)
        );
        CREATE INDEX estimate_mails ON legacy_estimate_mail(mid);
        CREATE TABLE legacy_estimate_unsend (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            estimate_id bigint NOT NULL,revision integer NOT NULL,sent timestamptz NOT NULL,
            undone timestamptz NOT NULL DEFAULT now(),reason text NOT NULL CHECK (reason<>''),
            FOREIGN KEY (estimate_id,revision) REFERENCES legacy_estimate_revision ON DELETE CASCADE
        );
        CREATE INDEX estimate_unsend_revision ON legacy_estimate_unsend(estimate_id,revision);

        -- 예전 제약과 색인 이름까지 맞춰 바로 다음 하향 이관도 실행할 수 있게 한다.
        DO $$
        DECLARE c record;
        BEGIN
            FOR c IN SELECT conrelid::regclass AS relation,conname FROM pg_constraint
                     WHERE connamespace=current_schema()::regnamespace AND conname LIKE 'legacy_estimate%'
            LOOP
                EXECUTE format('ALTER TABLE %s RENAME CONSTRAINT %I TO %I', c.relation,c.conname,substr(c.conname,8));
            END LOOP;
        END $$;
        -- 전환 뒤 등록한 직접 견적도 수주·발주에서 참조할 수 있다.
        WITH extra AS (
            SELECT q.*,row_number() OVER (ORDER BY q.id) AS seq
            FROM quote q LEFT JOIN legacy_estimate_map m ON m.quote_id=q.id
            WHERE m.quote_id IS NULL AND q.estimate_created IS NOT NULL
        )
        INSERT INTO legacy_estimate_map(estimate_id,quote_id,source_quote_id,source_canceled,source_reason)
        SELECT (SELECT coalesce(max(estimate_id),0) FROM legacy_estimate_map)+seq,id,
               CASE WHEN mid IS NOT NULL THEN id END,canceled,cancel_reason FROM extra;
        INSERT INTO legacy_estimate OVERRIDING SYSTEM VALUE
        SELECT m.estimate_id,m.source_quote_id,q.estimate_created,q.version,q.number,q.sheet,q.canceled,
            q.drafting,CASE WHEN m.source_quote_id IS NULL THEN q.customer_id END,q.analyzed
        FROM quote q JOIN legacy_estimate_map m ON m.quote_id=q.id;
        INSERT INTO legacy_estimate_revision
        SELECT m.estimate_id,r.revision,r.sheet,r.completed,r.sent,r.specs FROM quote_revision r
        JOIN legacy_estimate_map m USING(quote_id);
        INSERT INTO legacy_estimate_mail SELECT m.estimate_id,a.mid,a.note FROM quote_mail a
        JOIN legacy_estimate_map m USING(quote_id) LEFT JOIN quote q ON q.id=m.source_quote_id
        WHERE a.mid IS DISTINCT FROM q.mid OR m.source_mail_linked OR a.note<>'';
        INSERT INTO legacy_estimate_unsend OVERRIDING SYSTEM VALUE
        SELECT u.id,m.estimate_id,u.revision,u.sent,u.undone,u.reason FROM quote_unsend u
        JOIN legacy_estimate_map m USING(quote_id);
        SELECT setval(pg_get_serial_sequence('legacy_estimate','id'),coalesce(max(id),1),count(*)>0)
            FROM legacy_estimate;
        SELECT setval(pg_get_serial_sequence('legacy_estimate_unsend','id'),coalesce(max(id),1),count(*)>0)
            FROM legacy_estimate_unsend;
    """)
