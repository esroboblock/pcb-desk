"""PostgreSQL 견적·수주 기본 스키마."""

from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.execute("""
        CREATE TABLE customer (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            name text NOT NULL UNIQUE
        )
    """)
    op.execute("""
        CREATE TABLE mail (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            sender text,
            sender_company_id bigint NOT NULL REFERENCES customer,
            title text, body text, time text
        )
    """)
    op.execute("""
        CREATE TABLE quote (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            mid bigint NOT NULL UNIQUE REFERENCES mail,
            customer_id bigint NOT NULL REFERENCES customer,
            created timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    op.execute("""
        CREATE TABLE product (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            customer_id bigint NOT NULL REFERENCES customer,
            code text NOT NULL, name text NOT NULL,
            material text, layers bigint CHECK (layers > 0),
            thickness double precision CHECK (thickness > 0),
            width double precision, height double precision,
            CHECK ((width IS NULL AND height IS NULL) OR
                   (width IS NOT NULL AND height IS NOT NULL AND width >= height AND height > 0)),
            UNIQUE (id, customer_id)
        )
    """)
    op.execute('CREATE UNIQUE INDEX product_customer_code ON product (customer_id, lower(code COLLATE "C"))')
    op.execute("""
        CREATE TABLE kit (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            customer_id bigint NOT NULL REFERENCES customer,
            name text NOT NULL,
            cols bigint NOT NULL CHECK (cols > 0), rows bigint NOT NULL CHECK (rows > 0),
            width double precision, height double precision,
            CHECK ((width IS NULL AND height IS NULL) OR
                   (width IS NOT NULL AND height IS NOT NULL AND width >= height AND height > 0)),
            UNIQUE (id, customer_id)
        )
    """)
    op.execute("""
        CREATE TABLE kit_product (
            customer_id bigint NOT NULL, kit_id bigint NOT NULL, product_id bigint NOT NULL,
            quantity bigint NOT NULL CHECK (quantity > 0),
            position integer NOT NULL DEFAULT 0 CHECK (position >= 0),
            FOREIGN KEY (kit_id, customer_id) REFERENCES kit(id, customer_id) ON DELETE CASCADE,
            FOREIGN KEY (product_id, customer_id) REFERENCES product(id, customer_id),
            PRIMARY KEY (kit_id, product_id), UNIQUE (kit_id, position)
        )
    """)
    op.execute("""
        CREATE TABLE quote_item (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            quote_id bigint NOT NULL REFERENCES quote,
            product_id bigint NOT NULL REFERENCES product,
            quantity bigint NOT NULL CHECK (quantity > 0),
            UNIQUE (quote_id, product_id)
        )
    """)
    op.execute("""
        CREATE TABLE estimate (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            quote_id bigint NOT NULL REFERENCES quote,
            created timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            version bigint NOT NULL DEFAULT 1
        )
    """)
    op.execute("""
        CREATE TABLE estimate_item (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            estimate_id bigint NOT NULL REFERENCES estimate,
            kit_id bigint NOT NULL REFERENCES kit,
            quantity bigint NOT NULL CHECK (quantity > 0),
            code text NOT NULL, name text NOT NULL, composition text NOT NULL,
            price bigint CHECK (price BETWEEN 0 AND 9007199254740991),
            parts jsonb NOT NULL,
            UNIQUE (estimate_id, kit_id)
        )
    """)
    op.execute("""
        CREATE TABLE sales_order (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            estimate_id bigint NOT NULL UNIQUE REFERENCES estimate,
            due_date date NOT NULL,
            created timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    op.execute("""
        CREATE TABLE sales_order_item (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            order_id bigint NOT NULL REFERENCES sales_order,
            kit_id bigint NOT NULL REFERENCES kit,
            quantity bigint NOT NULL CHECK (quantity > 0),
            code text NOT NULL, name text NOT NULL, composition text NOT NULL,
            price bigint NOT NULL CHECK (price BETWEEN 0 AND 9007199254740991),
            UNIQUE (order_id, kit_id)
        )
    """)


def downgrade():
    for table in ("sales_order_item", "sales_order", "estimate_item", "estimate", "quote_item",
                  "kit_product", "kit", "product", "quote", "mail", "customer"):
        op.execute(f"DROP TABLE {table}")
