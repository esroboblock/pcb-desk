"""고객사와 담당자를 사용 중지하고, 견적과 수주에 당시의 거래처를 남긴다."""
from alembic import op

revision = "0043"
down_revision = "0042"

# 그 업무의 고객사와 이은 담당자의 지금 값. {row}는 quote나 sales_order의 행이다.
PARTY = """SELECT jsonb_build_object('customer',c.name,'person',coalesce(k.name,''),'email',coalesce(k.address,''),
                                     'phone',coalesce(k.phone,''))
           FROM customer c LEFT JOIN customer_contact k ON k.id={row}.contact_id AND k.customer_id=c.id
           WHERE c.id={row}.customer_id"""


def upgrade():
    op.execute(f"""
        LOCK TABLE customer,customer_contact,quote,sales_order IN ACCESS EXCLUSIVE MODE;
        ALTER TABLE customer ADD active boolean NOT NULL DEFAULT true;
        ALTER TABLE customer_contact ADD active boolean NOT NULL DEFAULT true;
        -- 사용 중지한 담당자의 주소는 같은 고객사의 다른 담당자가 이어받을 수 있다.
        DROP INDEX customer_contact_address;
        CREATE UNIQUE INDEX customer_contact_address ON customer_contact (customer_id,address) WHERE address<>'' AND active;
        CREATE FUNCTION fill_party() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            NEW.party := ({PARTY.format(row="NEW")});
            RETURN NEW;
        END $$;
    """)
    for table in ("quote", "sales_order"):
        # 접수할 때의 값은 알 수 없으므로 있던 업무에는 전환할 때의 값을 남긴다.
        op.execute(f"""
            ALTER TABLE {table} ADD party jsonb;
            UPDATE {table} SET party=({PARTY.format(row=table)});
            ALTER TABLE {table} ALTER party SET NOT NULL,
                ADD CONSTRAINT {table}_party CHECK (jsonb_typeof(party)='object' AND party ?& ARRAY['customer','person','email','phone']);
            CREATE TRIGGER fill_party BEFORE INSERT ON {table}
                FOR EACH ROW WHEN (NEW.party IS NULL) EXECUTE FUNCTION fill_party();
            -- 업무에 이은 담당자는 지울 수 없다. 사용 중지한다.
            ALTER TABLE {table} DROP CONSTRAINT {table}_contact, ADD CONSTRAINT {table}_contact
                FOREIGN KEY (contact_id,customer_id) REFERENCES customer_contact (id,customer_id);
        """)


def downgrade():
    # 이전 버전은 사용 중지한 것을 구분하지 못한다. 세는 사이에 중지한 것을 놓치지 않게 먼저 잠근다.
    op.execute("LOCK TABLE customer,customer_contact,quote,sales_order IN ACCESS EXCLUSIVE MODE")
    customers, contacts = op.get_bind().exec_driver_sql("""
        SELECT (SELECT count(*) FROM customer WHERE NOT active),(SELECT count(*) FROM customer_contact WHERE NOT active)
    """).one()
    if customers or contacts:
        raise RuntimeError(f"사용 중지한 고객사 {customers}곳과 담당자 {contacts}명이 있어 되돌릴 수 없습니다. 다시 사용하게 한 뒤 되돌려 주세요.")
    for table in ("quote", "sales_order"):
        op.execute(f"""
            DROP TRIGGER fill_party ON {table};
            ALTER TABLE {table} DROP party, DROP CONSTRAINT {table}_contact, ADD CONSTRAINT {table}_contact
                FOREIGN KEY (contact_id,customer_id) REFERENCES customer_contact (id,customer_id) ON DELETE SET NULL (contact_id);
        """)
    op.execute("""
        DROP FUNCTION fill_party();
        DROP INDEX customer_contact_address;
        CREATE UNIQUE INDEX customer_contact_address ON customer_contact (customer_id,address) WHERE address<>'';
        ALTER TABLE customer_contact DROP active;
        ALTER TABLE customer DROP active;
    """)
