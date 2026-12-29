"""수주 모델이 참조한 발행본의 가격과 구성 품목을 고정한다."""
from alembic import op

revision = "0040"
down_revision = "0039"


def upgrade():
    op.execute("""
        LOCK TABLE order_model,quote_revision IN ACCESS EXCLUSIVE MODE;
        CREATE TABLE quote_revision_price (
            quote_id bigint NOT NULL,revision integer NOT NULL,item_id bigint NOT NULL,price_id bigint NOT NULL,
            position integer NOT NULL CHECK(position>0),product_id bigint,combo_id bigint,
            quantity numeric,unit text NOT NULL CHECK(unit IN ('PCS','KIT')), price numeric,amount numeric,
            spec jsonb NOT NULL,kit_width double precision,kit_height double precision,
            legacy_models bigint[] NOT NULL DEFAULT '{}',
            PRIMARY KEY (quote_id,revision,item_id,price_id),
            FOREIGN KEY (quote_id,revision) REFERENCES quote_revision ON DELETE CASCADE
        );
        ALTER TABLE order_model ADD COLUMN quote_item_id bigint, ADD COLUMN price_id bigint,
            ADD COLUMN analysis_source jsonb,
            ADD CHECK ((quote_item_id IS NULL)=(price_id IS NULL)),
            ADD CHECK (price_id IS NULL OR (estimate_id IS NOT NULL AND revision IS NOT NULL)),
            ADD FOREIGN KEY (estimate_id,revision,quote_item_id,price_id)
                REFERENCES quote_revision_price(quote_id,revision,item_id,price_id);
        CREATE TABLE order_price_review (
            model_id bigint PRIMARY KEY REFERENCES order_model ON DELETE CASCADE,
            reason text NOT NULL
        );
    """)
    convert(op.get_bind().connection.driver_connection)


def convert(db):
    from migrations.order_prices_0040 import index_revision

    # 행 수가 많은 발행본을 전부 메모리에 올리지 않는다.
    with db.cursor(name="issued_prices_0040") as docs:
        docs.execute("""SELECT quote_id,revision,sheet FROM quote_revision
                        WHERE sheet ? 'prices' ORDER BY quote_id,revision""")
        for qid, version, doc in docs:
            index_revision(db, qid, version, doc)

    op.execute("""
        -- 발주 모델이 없어도 발행본 원문은 유지한다. 현재 제품으로 빈칸을 보충하지 않는다.
        WITH candidates AS (
            SELECT m.id AS model,p.quote_id,p.revision,p.item_id,p.price_id,p.combo_id
            FROM order_model m JOIN quote_revision_price p ON p.quote_id=m.estimate_id AND p.revision=m.revision
            JOIN quote q ON q.id=p.quote_id JOIN sales_order o ON o.id=m.order_id AND o.customer_id=q.customer_id
            WHERE p.product_id=m.product_id AND m.quantity IS NOT NULL
              AND jsonb_strip_nulls(m.spec-'name'-'note'-'kit_width'-'kit_height') =
                  jsonb_strip_nulls(p.spec-'name'-'note'-'kit_width'-'kit_height')
              AND CASE WHEN p.combo_id IS NULL THEN
                    m.quantity=p.quantity AND
                    jsonb_strip_nulls(m.spec-'name'-'note') = jsonb_strip_nulls(p.spec-'name'-'note')
                  ELSE p.unit='KIT' AND p.kit_width IS NOT NULL AND p.kit_height IS NOT NULL
                    AND m.spec->'kit_width'=to_jsonb(p.kit_width) AND m.spec->'kit_height'=to_jsonb(p.kit_height)
                    AND m.quantity=p.quantity*CASE WHEN (p.spec->>'array_none')::boolean THEN 1
                        ELSE (p.spec->>'array_cols')::numeric * (p.spec->>'array_rows')::numeric END
                  END
        ), unique_match AS (
            SELECT c.* FROM candidates c JOIN (SELECT model FROM candidates GROUP BY model HAVING count(*)=1)
                        singles USING(model)
        ), complete AS (
            -- 공통 KIT 수량과 모든 구성 품목을 확인할 수 있는 조합만 연결한다.
            SELECT u.* FROM unique_match u
            WHERE u.combo_id IS NULL OR NOT EXISTS (
                SELECT item_id FROM quote_revision_price p WHERE (p.quote_id,p.revision,p.price_id)=
                                                                 (u.quote_id,u.revision,u.price_id)
                EXCEPT SELECT other.item_id FROM unique_match other JOIN order_model om ON om.id=other.model
                       WHERE (other.quote_id,other.revision,other.price_id)=(u.quote_id,u.revision,u.price_id)
                         AND om.order_id=(SELECT order_id FROM order_model WHERE id=u.model)
            )
        )
        UPDATE order_model m SET quote_item_id=c.item_id,price_id=c.price_id FROM complete c WHERE m.id=c.model;

        UPDATE quote_revision_price p SET legacy_models=s.ids
        FROM (SELECT estimate_id,revision,quote_item_id,price_id,array_agg(id ORDER BY id) AS ids
              FROM order_model WHERE price_id IS NOT NULL GROUP BY 1,2,3,4) s
        WHERE (p.quote_id,p.revision,p.item_id,p.price_id)=(s.estimate_id,s.revision,s.quote_item_id,s.price_id);

        INSERT INTO order_price_review(model_id,reason)
        SELECT m.id,CASE WHEN m.revision IS NULL THEN '발행본 번호 없음'
                 WHEN NOT EXISTS (SELECT FROM quote_revision_price p WHERE (p.quote_id,p.revision)=(m.estimate_id,m.revision))
                      THEN '발행본의 품목 또는 가격 번호 없음'
                 ELSE '제품·사양·수량에 맞는 단일 가격 또는 조합 근거 확인 필요' END
        FROM order_model m WHERE m.estimate_id IS NOT NULL AND m.price_id IS NULL;
    """)


def downgrade():
    op.execute("LOCK TABLE order_model,quote_revision_price IN ACCESS EXCLUSIVE MODE")
    changed = op.get_bind().exec_driver_sql("""
        SELECT EXISTS (
            SELECT FROM order_model m LEFT JOIN quote_revision_price p
            ON (m.estimate_id,m.revision,m.quote_item_id,m.price_id)=(p.quote_id,p.revision,p.item_id,p.price_id)
            WHERE (m.analysis_source IS NOT NULL AND NOT (m.analysis='완료' AND
                   m.analysis_source=jsonb_build_object('kind','order_model','id',m.id)))
               OR (m.price_id IS NOT NULL AND NOT m.id=ANY(p.legacy_models))
        )
    """).scalar()
    if changed:
        raise RuntimeError("가격 연결 또는 분석 근거를 이전 버전에 보존할 수 없습니다.")
    op.execute("""
        DROP TABLE order_price_review;
        ALTER TABLE order_model DROP COLUMN analysis_source,DROP COLUMN quote_item_id,DROP COLUMN price_id;
        DROP TABLE quote_revision_price;
    """)
