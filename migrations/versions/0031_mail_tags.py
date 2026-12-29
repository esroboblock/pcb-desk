"""메일을 분류하는 태그와, 메일에 붙은 태그를 저장한다."""
from alembic import op

revision = "0031"
down_revision = "0030"


def upgrade():
    # 이름은 고객사와 같은 식으로 견준다(0029). 사용하지 않는 태그의 이름도 다시 쓰지 않는다.
    op.execute(r"""
        CREATE TABLE tag (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            name text NOT NULL,
            description text NOT NULL DEFAULT '',
            active boolean NOT NULL DEFAULT true,
            version bigint NOT NULL DEFAULT 1
        );
        CREATE UNIQUE INDEX tag_same_name ON tag (lower(regexp_replace(normalize(btrim(name),NFC),'\s+',' ','g')));
        CREATE TABLE mail_tag (
            mail_id bigint NOT NULL REFERENCES mail ON DELETE CASCADE,
            tag_id bigint NOT NULL REFERENCES tag,
            PRIMARY KEY (mail_id, tag_id)
        );
        CREATE INDEX mail_tag_tag ON mail_tag (tag_id);
    """)


def downgrade():
    op.execute("DROP TABLE mail_tag; DROP TABLE tag")
