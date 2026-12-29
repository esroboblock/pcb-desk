"""견적요청 품목의 분석 근거와 동시 의뢰를 구분하는 버전."""
from alembic import op

revision = "0035"
down_revision = "0034"

RESET = """
    analysis_required=CASE WHEN type='신규' THEN true END,
    analysis_result='미검토', analysis_source=NULL, update_product=false, confirmed_at=NULL
"""


def upgrade():
    op.execute("""
        ALTER TABLE quote ADD COLUMN review_version bigint NOT NULL DEFAULT 1;
        ALTER TABLE quote_item
            ADD COLUMN analysis_required boolean,
            ADD COLUMN analysis_result text NOT NULL DEFAULT '미검토'
                CHECK (analysis_result IN ('미검토','분석','완료','불필요','승계','기존')),
            ADD COLUMN analysis_source jsonb,
            ADD COLUMN update_product boolean NOT NULL DEFAULT false,
            ADD COLUMN confirmed_at timestamptz;

        UPDATE quote_item SET analysis_required=true WHERE type='신규';
        UPDATE quote_item i SET analysis_result='기존', confirmed_at=e.created,
            analysis_source=jsonb_build_object('kind','estimate','id',e.id)
        FROM (SELECT DISTINCT ON (quote_id) quote_id,id,created FROM estimate
              WHERE quote_id IS NOT NULL ORDER BY quote_id,created,id) e
        WHERE i.quote_id=e.quote_id;

        CREATE FUNCTION reset_item_analysis() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='INSERT' THEN
                IF NEW.type='신규' THEN NEW.analysis_required := true; END IF;
            ELSIF (NEW.product_id,NEW.type,NEW.spec,NEW.array_none,NEW.array_cols,NEW.array_rows,
                   NEW.kit_width,NEW.kit_height,NEW.combo_id,NEW.quote_id)
                IS DISTINCT FROM
                  (OLD.product_id,OLD.type,OLD.spec,OLD.array_none,OLD.array_cols,OLD.array_rows,
                   OLD.kit_width,OLD.kit_height,OLD.combo_id,OLD.quote_id) THEN
                NEW.analysis_required := CASE WHEN NEW.type='신규' THEN true END;
                NEW.analysis_result := '미검토';
                NEW.analysis_source := NULL;
                NEW.update_product := false;
                NEW.confirmed_at := NULL;
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER reset_item_analysis BEFORE INSERT OR UPDATE ON quote_item
            FOR EACH ROW EXECUTE FUNCTION reset_item_analysis();

        CREATE FUNCTION advance_quote_review() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='UPDATE' AND NEW IS NOT DISTINCT FROM OLD THEN RETURN NULL; END IF;
            IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND OLD.quote_id<>NEW.quote_id) THEN
                UPDATE quote SET review_version=review_version+1 WHERE id=OLD.quote_id;
            END IF;
            IF TG_OP<>'DELETE' THEN
                UPDATE quote SET review_version=review_version+1 WHERE id=NEW.quote_id;
            END IF;
            RETURN NULL;
        END $$;
        CREATE TRIGGER advance_item_review AFTER INSERT OR UPDATE OR DELETE ON quote_item
            FOR EACH ROW EXECUTE FUNCTION advance_quote_review();
        CREATE TRIGGER advance_combo_review AFTER INSERT OR UPDATE OR DELETE ON quote_combo
            FOR EACH ROW EXECUTE FUNCTION advance_quote_review();

        CREATE FUNCTION advance_cancel_review() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            NEW.review_version := OLD.review_version+1;
            RETURN NEW;
        END $$;
        CREATE TRIGGER advance_cancel_review BEFORE UPDATE OF canceled ON quote
            FOR EACH ROW WHEN (NEW.canceled<>OLD.canceled) EXECUTE FUNCTION advance_cancel_review();
    """)
    # 구성원 변경이 끝난 뒤 같은 조합에 남은 품목도 초기화한다. 사양만 수정하면 구성은 같다.
    op.execute(f"""
        CREATE FUNCTION reset_combo_members() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='UPDATE' THEN
                IF NOT EXISTS (SELECT FROM old_items o JOIN new_items n USING (id)
                               WHERE o.combo_id IS DISTINCT FROM n.combo_id) THEN
                    RETURN NULL;
                END IF;
                UPDATE quote_item SET {RESET} WHERE combo_id IN (
                    SELECT unnest(ARRAY[o.combo_id,n.combo_id]) FROM old_items o JOIN new_items n USING (id)
                    WHERE o.combo_id IS DISTINCT FROM n.combo_id
                );
            ELSIF TG_OP='INSERT' THEN
                UPDATE quote_item SET {RESET} WHERE combo_id IN (SELECT combo_id FROM new_items);
            ELSE
                UPDATE quote_item SET {RESET} WHERE combo_id IN (SELECT combo_id FROM old_items);
            END IF;
            RETURN NULL;
        END $$;
        CREATE TRIGGER combo_members_insert AFTER INSERT ON quote_item
            REFERENCING NEW TABLE AS new_items FOR EACH STATEMENT EXECUTE FUNCTION reset_combo_members();
        CREATE TRIGGER combo_members_delete AFTER DELETE ON quote_item
            REFERENCING OLD TABLE AS old_items FOR EACH STATEMENT EXECUTE FUNCTION reset_combo_members();
        CREATE TRIGGER combo_members_update AFTER UPDATE ON quote_item
            REFERENCING OLD TABLE AS old_items NEW TABLE AS new_items
            FOR EACH STATEMENT EXECUTE FUNCTION reset_combo_members();

        CREATE FUNCTION reset_combo_analysis() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            UPDATE quote_item SET {RESET} WHERE combo_id=NEW.id;
            RETURN NULL;
        END $$;
        CREATE TRIGGER reset_combo_analysis AFTER UPDATE OF kit_width,kit_height ON quote_combo
            FOR EACH ROW WHEN ((NEW.kit_width,NEW.kit_height) IS DISTINCT FROM (OLD.kit_width,OLD.kit_height))
            EXECUTE FUNCTION reset_combo_analysis();
    """)


def downgrade():
    op.execute("""
        DROP TRIGGER combo_members_insert ON quote_item;
        DROP TRIGGER combo_members_delete ON quote_item;
        DROP TRIGGER combo_members_update ON quote_item;
        DROP FUNCTION reset_combo_members();
        DROP TRIGGER reset_combo_analysis ON quote_combo;
        DROP FUNCTION reset_combo_analysis();
        DROP TRIGGER advance_cancel_review ON quote;
        DROP FUNCTION advance_cancel_review();
        DROP TRIGGER advance_combo_review ON quote_combo;
        DROP TRIGGER advance_item_review ON quote_item;
        DROP FUNCTION advance_quote_review();
        DROP TRIGGER reset_item_analysis ON quote_item;
        DROP FUNCTION reset_item_analysis();
        ALTER TABLE quote_item DROP COLUMN analysis_required, DROP COLUMN analysis_result,
            DROP COLUMN analysis_source, DROP COLUMN update_product, DROP COLUMN confirmed_at;
        ALTER TABLE quote DROP COLUMN review_version;
    """)
