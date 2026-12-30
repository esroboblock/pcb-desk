"""0039의 분석 완료 근거, 기존 초안과 발행본, 안전한 복구."""
import pytest
from alembic import command
from psycopg import errors

from test_migrations import CONFIG, read, shape, version

pytestmark = pytest.mark.common


def test_saved_review_and_published_documents(db, migrate):
    new = shape(db)
    command.downgrade(CONFIG, "0038")
    db.execute("INSERT INTO customer(name) VALUES ('제어')")
    db.execute("""INSERT INTO quote(customer_id,number,stage,drafting,canceled,estimate_created,sheet)
                  SELECT 1,'E-'||n,CASE WHEN n=3 THEN '발행 완료' WHEN n=4 THEN '분석 중' ELSE '작성 중' END,
                         n<>3,n=5,CASE WHEN n<>4 THEN now() END,'{"rows":[]}'
                  FROM generate_series(1,6) n""")
    db.execute("""INSERT INTO quote_revision(quote_id,revision,sheet,specs)
                  SELECT id,1,'{"issued":true}','{"1":{"thickness":1.6}}' FROM quote WHERE id IN (2,3)""")
    db.execute("""INSERT INTO quote_item(quote_id,spec,type,sales_removed)
                  SELECT n,jsonb_build_object('name','시료'||n),'신규',n=6 FROM generate_series(1,6) n""")
    db.execute("""INSERT INTO quote_item(quote_id,spec,type)
                  SELECT 1,jsonb_build_object('name','부품'||n),CASE WHEN n=5 THEN '반복' ELSE '신규' END
                  FROM generate_series(1,5) n""")
    db.execute("INSERT INTO product(customer_id,name,code) VALUES (1,'품번 보유','P1')")
    db.execute("INSERT INTO quote_item(quote_id,product_id,type) VALUES (1,1,'반복')")
    db.execute("""UPDATE quote_item SET analysis_result=CASE id WHEN 7 THEN '완료' WHEN 8 THEN '승계'
                        WHEN 9 THEN '완료' WHEN 10 THEN '기존' ELSE '미검토' END,
                  confirmed_at=CASE WHEN id IN (7,8,10) THEN now() END WHERE id>6""")
    original = read(db, ["quote", "quote_item", "quote_revision"])
    migrate()
    assert shape(db) == new
    assert db.execute("SELECT id FROM quote_item WHERE initial_done ORDER BY id").fetchall() == [(7,), (8,)]
    assert db.execute("SELECT id,reanalysis FROM quote ORDER BY id").fetchall() == [
        (qid, [dict(item=i, state="판단", mandatory=True, before=None) for i in items])
        for qid, items in enumerate(([1, 9, 10, 11], [2], [], [], [5], []), 1)]
    assert read(db, ["quote_revision"])["quote_revision"] == [dict(row, publication=None) for row in original["quote_revision"]]
    command.downgrade(CONFIG, "0038")
    assert read(db, original) == original


def test_reanalysis_view_and_unsafe_downgrade(db, quote):
    db.execute("""INSERT INTO quote(customer_id,number,stage,estimate_created)
                  VALUES (1,'E-2','분석 중',now())""")
    assert db.execute("SELECT id FROM estimate").fetchall() == [(2,)]
    with pytest.raises(errors.CheckViolation):
        db.execute("UPDATE quote SET reanalysis='{}'")
    old_version = version(db)
    with pytest.raises(RuntimeError, match="재분석"):
        command.downgrade(CONFIG, "0038")
    assert version(db) == old_version


@pytest.mark.parametrize("change", [
    """UPDATE quote SET reanalysis='[{"item":1,"state":"분석","before":{"layers":4}}]'""",
    """UPDATE quote SET revision_analysis='{"items":[1,2]}'""",
    "UPDATE quote_item SET initial_done=true WHERE id=1",
])
def test_back_keeps_history_that_cannot_be_rebuilt(db, quote, change):
    db.execute(change)
    before = read(db, ["quote", "quote_item"])
    old_version = version(db)
    with pytest.raises(RuntimeError, match="재분석"):
        command.downgrade(CONFIG, "0038")
    assert version(db) == old_version and read(db, before) == before
