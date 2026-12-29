"""기존 요청 ID에 견적서를 통합하고 분리한 건의 대응표를 남긴다."""
from alembic import op

revision = "0036"
down_revision = "0035"

REFERENCES = ("estimate_item", "sales_order", "order_model", "mail_dispatch")


def compare(query, name):
    if op.get_bind().exec_driver_sql(f"SELECT EXISTS ({query})").scalar():
        raise RuntimeError(f"{name} 참조 이관이 맞지 않습니다.")


def reconnect(forward):
    target = "quote" if forward else "estimate"
    document = "quote_id" if forward else "estimate_id"
    source = "estimate_id" if forward else "quote_id"
    for table in REFERENCES:
        revision_key = table in ("sales_order", "order_model")
        action = " ON DELETE SET NULL" if table == "mail_dispatch" else ""
        if forward:
            # 키 값이 서로 바뀌면 외래 키는 유효해도 엉뚱한 견적에 연결될 수 있다.
            op.execute(f"""
                CREATE TEMP TABLE previous_links ON COMMIT DROP AS
                SELECT to_jsonb(t)-'estimate_id' AS saved,m.quote_id FROM {table} t
                JOIN legacy_estimate_map m ON t.estimate_id=m.estimate_id
            """)
        if table == "estimate_item":
            # 같은 KIT를 쓴 두 문서의 번호를 맞바꾸면 갱신 도중에만 키가 겹친다.
            # ALTER TABLE의 배타 잠금 아래에서 변환을 마친 뒤 최종 키 전체를 검증한다.
            op.execute("ALTER TABLE estimate_item DROP CONSTRAINT estimate_item_estimate_id_kit_id_key")
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {table}_estimate_id_fkey")
        if revision_key:
            op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {table}_estimate_id_revision_fkey")
        op.execute(f"""
            UPDATE {table} t SET estimate_id=m.{document}
            FROM legacy_estimate_map m WHERE t.estimate_id=m.{source};
            ALTER TABLE {table} ADD FOREIGN KEY (estimate_id) REFERENCES {target}(id){action};
        """)
        if table == "estimate_item":
            op.execute("ALTER TABLE estimate_item ADD UNIQUE (estimate_id,kit_id)")
        if revision_key:
            op.execute(f"""ALTER TABLE {table} ADD FOREIGN KEY (estimate_id,revision)
                           REFERENCES {target}_revision({document},revision)""")

        if forward:
            compare(f"""
                SELECT * FROM previous_links EXCEPT ALL
                SELECT to_jsonb(t)-'estimate_id',t.estimate_id FROM {table} t WHERE t.estimate_id IS NOT NULL
            """, table)
            op.execute("DROP TABLE previous_links")


def upgrade():
    op.execute("""
        LOCK TABLE quote,quote_item,estimate,estimate_revision,estimate_mail,estimate_unsend,
            estimate_counter,estimate_item,sales_order,order_model,mail_dispatch,business_history IN ACCESS EXCLUSIVE MODE;
        ALTER TABLE estimate RENAME TO legacy_estimate;
        ALTER TABLE estimate_revision RENAME TO legacy_estimate_revision;
        ALTER TABLE estimate_unsend RENAME TO legacy_estimate_unsend;
        ALTER TABLE estimate_mail RENAME TO legacy_estimate_mail;
        ALTER TABLE quote DISABLE TRIGGER advance_cancel_review;
        ALTER TABLE quote_item DISABLE TRIGGER advance_item_review;
        ALTER TABLE quote ALTER COLUMN mid DROP NOT NULL,
            ADD COLUMN legacy_number text UNIQUE,
            ADD COLUMN copied_from bigint REFERENCES quote,
            ADD COLUMN stage text NOT NULL DEFAULT '접수'
                CHECK (stage IN ('접수','분석 중','견적 대기','작성 중','발행 완료','발송 완료')),
            ADD COLUMN sheet jsonb,
            ADD COLUMN version bigint NOT NULL DEFAULT 1,
            ADD COLUMN drafting boolean NOT NULL DEFAULT true,
            ADD COLUMN analyzed bigint[] NOT NULL DEFAULT '{}',
            ADD COLUMN estimate_created timestamptz;

        CREATE TABLE legacy_estimate_map (
            estimate_id bigint PRIMARY KEY,
            quote_id bigint UNIQUE NOT NULL,
            source_quote_id bigint REFERENCES quote,
            source_canceled boolean,
            source_reason text,
            source_mail_linked boolean NOT NULL DEFAULT false,
            history_ids bigint[] NOT NULL DEFAULT '{}'
        );
        UPDATE quote SET legacy_number=number,
            stage=CASE WHEN EXISTS (SELECT FROM quote_item i WHERE i.quote_id=quote.id)
                       THEN '분석 중' ELSE '접수' END;
        WITH ranked AS (
            SELECT e.*, row_number() OVER (PARTITION BY quote_id ORDER BY canceled,created,id) AS place
            FROM legacy_estimate e
        )
        INSERT INTO legacy_estimate_map
        SELECT e.id,CASE WHEN e.place=1 AND e.quote_id IS NOT NULL THEN e.quote_id
                         ELSE nextval(pg_get_serial_sequence('quote','id')) END,
               e.quote_id,q.canceled,q.cancel_reason,
               EXISTS (SELECT FROM legacy_estimate_mail a WHERE a.estimate_id=e.id AND a.mid=q.mid),
               ARRAY(SELECT id FROM business_history h WHERE h.target_kind='estimate' AND h.target_id=e.id::text)
        FROM ranked e LEFT JOIN quote q ON q.id=e.quote_id ORDER BY e.id;
    """)
    op.execute("""
        INSERT INTO quote(id,customer_id,number,created,contact_id)
            OVERRIDING SYSTEM VALUE
        SELECT m.quote_id,coalesce(e.customer_id,q.customer_id),e.number,e.created,q.contact_id
        FROM legacy_estimate_map m JOIN legacy_estimate e ON e.id=m.estimate_id
        LEFT JOIN quote q ON q.id=e.quote_id WHERE m.quote_id IS DISTINCT FROM e.quote_id
        ORDER BY e.id;
        ALTER TABLE legacy_estimate_map ADD FOREIGN KEY (quote_id) REFERENCES quote;
        UPDATE quote q SET number=e.number,sheet=e.sheet,version=e.version,drafting=e.drafting,
            analyzed=e.analyzed,estimate_created=e.created,canceled=e.canceled,
            cancel_reason=CASE WHEN e.canceled THEN q.cancel_reason ELSE '' END,
            stage=CASE WHEN e.sheet IS NULL AND r.revision IS NULL AND (
                              EXISTS (SELECT FROM sales_order WHERE estimate_id=e.id) OR
                              EXISTS (SELECT FROM order_model WHERE estimate_id=e.id)) THEN '발행 완료'
                       WHEN e.drafting AND NOT e.canceled AND e.quote_id=m.quote_id
                            AND e.version=1 AND e.sheet IS NOT NULL AND r.revision IS NULL THEN '견적 대기'
                       WHEN r.revision IS NULL OR (e.drafting AND NOT e.canceled) THEN '작성 중'
                       WHEN r.sent IS NULL THEN '발행 완료' ELSE '발송 완료' END
        FROM legacy_estimate_map m JOIN legacy_estimate e ON e.id=m.estimate_id
        LEFT JOIN LATERAL (SELECT revision,sent FROM legacy_estimate_revision
                           WHERE estimate_id=e.id ORDER BY revision DESC LIMIT 1) r ON true
        WHERE q.id=m.quote_id;

        -- 지운 E 번호도 다시 쓰지 않는다. 실제 마지막 번호가 순번표보다 앞선 경우도 보정한다.
        INSERT INTO estimate_counter(day,last)
        SELECT to_date(substring(number,3,6),'YYMMDD'),max(substring(number,9)::bigint)
        FROM legacy_estimate WHERE number ~ '^E-[0-9]{10,}$' GROUP BY 1
        ON CONFLICT(day) DO UPDATE SET last=greatest(estimate_counter.last,excluded.last);
        WITH requests AS (
            SELECT id,(created AT TIME ZONE 'Asia/Seoul')::date AS day,created
            FROM quote WHERE estimate_created IS NULL
        ), numbered AS (
            SELECT r.id,r.day,coalesce(c.last,0)+row_number() OVER (PARTITION BY r.day ORDER BY r.created,r.id) AS seq
            FROM requests r LEFT JOIN estimate_counter c USING(day)
        ), assigned AS (
            UPDATE quote q SET number='E-'||to_char(n.day,'YYMMDD')||lpad(n.seq::text,greatest(4,length(n.seq::text)),'0')
            FROM numbered n WHERE q.id=n.id RETURNING n.day,n.seq
        )
        INSERT INTO estimate_counter(day,last) SELECT day,max(seq) FROM assigned GROUP BY day
        ON CONFLICT(day) DO UPDATE SET last=excluded.last;

        CREATE TABLE quote_revision (
            quote_id bigint REFERENCES quote ON DELETE CASCADE,
            revision integer CHECK (revision>0), sheet jsonb NOT NULL,
            completed timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP, sent timestamptz,
            specs jsonb CHECK (jsonb_typeof(specs)='object'), PRIMARY KEY (quote_id,revision)
        );
        INSERT INTO quote_revision
        SELECT m.quote_id,r.revision,r.sheet,r.completed,r.sent,r.specs
        FROM legacy_estimate_revision r JOIN legacy_estimate_map m USING(estimate_id);
        CREATE TABLE quote_mail (
            quote_id bigint REFERENCES quote ON DELETE CASCADE, mid bigint REFERENCES mail,
            note text NOT NULL DEFAULT '', PRIMARY KEY (quote_id,mid)
        );
        CREATE INDEX quote_mails ON quote_mail(mid);
        INSERT INTO quote_mail SELECT m.quote_id,a.mid,a.note FROM legacy_estimate_mail a
            JOIN legacy_estimate_map m USING(estimate_id);
        INSERT INTO quote_mail(quote_id,mid)
        SELECT m.quote_id,q.mid FROM legacy_estimate_map m JOIN quote q ON q.id=m.source_quote_id
        WHERE q.mid IS NOT NULL ON CONFLICT DO NOTHING;
        CREATE TABLE quote_send (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            quote_id bigint NOT NULL,revision integer NOT NULL,sent timestamptz NOT NULL DEFAULT now(),sender text,
            FOREIGN KEY (quote_id,revision) REFERENCES quote_revision ON DELETE CASCADE,
            UNIQUE (id,quote_id,revision)
        );
        CREATE INDEX quote_send_revision ON quote_send(quote_id,revision);
        CREATE TABLE quote_unsend (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            quote_id bigint NOT NULL, revision integer NOT NULL, send_id bigint NOT NULL UNIQUE,
            sent timestamptz NOT NULL, undone timestamptz NOT NULL DEFAULT now(),
            reason text NOT NULL CHECK (reason<>''), actor text,
            FOREIGN KEY (send_id,quote_id,revision) REFERENCES quote_send(id,quote_id,revision) ON DELETE CASCADE
        );
        INSERT INTO quote_send(quote_id,revision,sent)
        SELECT quote_id,revision,sent FROM quote_revision WHERE sent IS NOT NULL;
        WITH restored AS (
            INSERT INTO quote_send(quote_id,revision,sent)
            SELECT m.quote_id,u.revision,u.sent FROM legacy_estimate_unsend u
            JOIN legacy_estimate_map m USING(estimate_id) ORDER BY u.id RETURNING *
        ), sends AS (
            SELECT id,row_number() OVER (ORDER BY id) AS n FROM restored
        ), corrections AS (
            SELECT u.*,m.quote_id,row_number() OVER (ORDER BY u.id) AS n FROM legacy_estimate_unsend u
            JOIN legacy_estimate_map m USING(estimate_id)
        )
        INSERT INTO quote_unsend(id,quote_id,revision,send_id,sent,undone,reason,actor) OVERRIDING SYSTEM VALUE
        SELECT u.id,u.quote_id,u.revision,s.id,u.sent,u.undone,u.reason,h.actor_id
        FROM corrections u JOIN sends s USING(n) LEFT JOIN LATERAL (
            SELECT actor_id FROM business_history WHERE target_kind='estimate' AND target_id=u.estimate_id::text
                AND action='unsend' AND related_id=u.id ORDER BY id LIMIT 1
        ) h ON true;
        SELECT setval(pg_get_serial_sequence('quote_unsend','id'),coalesce(max(id),1),count(*)>0) FROM quote_unsend;
    """)
    reconnect(True)
    op.execute("""
        CREATE TEMP TABLE old_analysis_links ON COMMIT DROP AS
            SELECT i.id,m.quote_id FROM quote_item i JOIN legacy_estimate_map m
                ON i.analysis_source->>'id'=m.estimate_id::text WHERE i.analysis_source->>'kind'='estimate';
        CREATE TEMP TABLE old_related_links ON COMMIT DROP AS
            SELECT h.id,m.quote_id FROM business_history h JOIN legacy_estimate_map m ON h.related_id=m.estimate_id
            WHERE (h.target_kind='quote' AND h.action='handoff') OR
                  (h.target_kind='estimate' AND h.action='copy' AND EXISTS (
                       SELECT FROM legacy_estimate_map own WHERE own.estimate_id::text=h.target_id));
        UPDATE quote_item i SET analysis_source=jsonb_build_object('kind','quote','id',m.quote_id)
        FROM legacy_estimate_map m WHERE i.analysis_source->>'kind'='estimate'
            AND i.analysis_source->>'id'=m.estimate_id::text;
        UPDATE quote q SET copied_from=m.quote_id FROM business_history h
            JOIN legacy_estimate_map m ON h.related_id=m.estimate_id
            JOIN legacy_estimate_map own ON own.estimate_id::text=h.target_id
            WHERE h.target_kind='estimate' AND h.action='copy' AND q.id=own.quote_id;
        UPDATE business_history h SET target_kind='quote',target_id=m.quote_id
        FROM legacy_estimate_map m WHERE h.target_kind='estimate' AND h.target_id=m.estimate_id::text;
        UPDATE business_history h SET related_id=m.quote_id FROM old_related_links m WHERE h.id=m.id;
        ALTER TABLE quote ENABLE TRIGGER advance_cancel_review;
        ALTER TABLE quote_item ENABLE TRIGGER advance_item_review;
        CREATE FUNCTION update_quote_stage() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            UPDATE quote q SET stage=CASE WHEN EXISTS (SELECT FROM quote_item i WHERE i.quote_id=q.id)
                                          THEN '분석 중' ELSE '접수' END
            WHERE id=CASE WHEN TG_OP='DELETE' THEN OLD.quote_id ELSE NEW.quote_id END
              AND stage IN ('접수','분석 중');
            RETURN NULL;
        END $$;
        CREATE TRIGGER update_quote_stage AFTER INSERT OR DELETE ON quote_item
            FOR EACH ROW EXECUTE FUNCTION update_quote_stage();

        CREATE VIEW estimate AS
            SELECT id,CASE WHEN mid IS NOT NULL THEN id END AS quote_id,estimate_created AS created,
                   version,number,sheet,canceled,drafting,CASE WHEN mid IS NULL THEN customer_id END AS customer_id,
                   analyzed,stage FROM quote WHERE stage IN ('견적 대기','작성 중','발행 완료','발송 완료');
        CREATE VIEW estimate_revision AS
            SELECT quote_id AS estimate_id,revision,sheet,completed,sent,specs FROM quote_revision;
        CREATE VIEW estimate_mail AS SELECT quote_id AS estimate_id,mid,note FROM quote_mail;
        CREATE VIEW estimate_unsend AS SELECT id,quote_id AS estimate_id,revision,sent,undone,reason,send_id,actor FROM quote_unsend;
    """)

    compare("""
        SELECT id,quote_id FROM old_analysis_links EXCEPT
        SELECT id,(analysis_source->>'id')::bigint FROM quote_item WHERE analysis_source->>'kind'='quote'
    """, "분석 근거")
    compare("""
        SELECT unnest(history_ids),quote_id::text FROM legacy_estimate_map EXCEPT
        SELECT id,target_id FROM business_history WHERE target_kind='quote'
    """, "업무 이력")
    compare("""
        SELECT id,quote_id FROM old_related_links EXCEPT SELECT id,related_id FROM business_history
    """, "복사와 의뢰")


def downgrade():
    op.execute("""
        ALTER TABLE quote DISABLE TRIGGER advance_cancel_review;
        ALTER TABLE quote_item DISABLE TRIGGER advance_item_review;
        DROP VIEW estimate_unsend,estimate_mail,estimate_revision,estimate;
        DROP TRIGGER update_quote_stage ON quote_item;
        DROP FUNCTION update_quote_stage();
        ALTER TABLE legacy_estimate RENAME TO estimate;
        ALTER TABLE legacy_estimate_revision RENAME TO estimate_revision;
        ALTER TABLE legacy_estimate_mail RENAME TO estimate_mail;
        ALTER TABLE legacy_estimate_unsend RENAME TO estimate_unsend;
    """)
    reconnect(False)
    op.execute("""
        UPDATE business_history h SET related_id=m.estimate_id FROM legacy_estimate_map m
        WHERE h.target_kind='quote' AND h.action IN ('copy','handoff') AND h.related_id=m.quote_id;
        UPDATE business_history h SET target_kind='estimate',target_id=m.estimate_id
        FROM legacy_estimate_map m WHERE h.target_kind='quote' AND h.target_id=m.quote_id::text
            AND h.id=ANY(m.history_ids);
        UPDATE quote_item i SET analysis_source=jsonb_build_object('kind','estimate','id',m.estimate_id)
        FROM legacy_estimate_map m WHERE i.analysis_source->>'kind'='quote'
            AND i.analysis_source->>'id'=m.quote_id::text;
        DROP TABLE quote_mail,quote_unsend,quote_send,quote_revision;
        UPDATE quote q SET canceled=m.source_canceled,cancel_reason=m.source_reason
            FROM legacy_estimate_map m WHERE q.id=m.source_quote_id;
        DROP TABLE legacy_estimate_map;
        DELETE FROM quote WHERE mid IS NULL;
        UPDATE quote SET number=legacy_number WHERE legacy_number IS NOT NULL;
        UPDATE quote SET number='Q'||to_char(created AT TIME ZONE 'Asia/Seoul','YYMMDD')||lpad(id::text,4,'0')
            WHERE legacy_number IS NULL;
        ALTER TABLE quote ALTER COLUMN mid SET NOT NULL,
            DROP COLUMN legacy_number,DROP COLUMN copied_from,DROP COLUMN stage,
            DROP COLUMN sheet,DROP COLUMN version,DROP COLUMN drafting,
            DROP COLUMN analyzed,DROP COLUMN estimate_created;
        ALTER TABLE quote ENABLE TRIGGER advance_cancel_review;
        ALTER TABLE quote_item ENABLE TRIGGER advance_item_review;
    """)
