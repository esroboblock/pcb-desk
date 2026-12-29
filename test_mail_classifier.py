"""외부 프로그램이 부르는 mail_tags.py. 태그 읽기, 붙이고 떼기, 거절의 구분, 직원이 뗀 태그, 직원과 겹칠 때."""
import re
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

import app
import history
import identity
from backend.mail import tags
from database import connect
from mail_tags import Refused, active_tags, change_tags, mail_tags
from test_history import actions, reject
from test_mail_tags import mails, send  # noqa: F401
from test_permissions import snapshot

pytestmark = pytest.mark.module
STAFF, CLASSIFIER = "standalone", identity.MAIL_CLASSIFIER.actor_id
staff_change = partial(tags.change_mail_tag, record=history.record)


def done(db):
    """메일에 붙이고 뗀 이력."""
    return db.execute("SELECT target_id::int,action,related_id,actor_id FROM business_history WHERE target_kind='mail' ORDER BY id").fetchall()


def test_read_and_change(db, mails, send):  # noqa: F811
    """활성 태그를 읽어 한 번에 여러 개를 붙이고 뗀다. 되풀이해도 연결과 이력은 하나씩이고, 업무와 다른 메일은 그대로다."""
    assert send("/tags", action="edit", tag=3, version=1, name="납기", description="출고일을 물은 메일")[0] == 204
    assert send("/tags", action="deactivate", tag=2, version=1)[0] == 204
    assert active_tags(db) == [{"id": 3, "name": "납기", "description": "출고일을 물은 메일"}, {"id": 1, "name": "발주요청", "description": ""}]
    app.create_estimate(db, {"quote": 1})
    business = lambda: {name: rows for name, rows in snapshot(db).items() if name not in ("mail_tag", "business_history", "sequences")}  # noqa: E731
    before = business()
    change_tags(db, 4, add=[1])
    change_tags(db, 1, add=[3, 1, 3])
    with psycopg.connect(db.info.dsn, row_factory=dict_row) as other:
        change_tags(other, 1, add={1}, remove=(3, 2, 99))
        assert mail_tags(other, 1) == {"attached": [1], "removed": []}
    change_tags(db, 1)
    assert mail_tags(db, 4) == {"attached": [1], "removed": []}
    assert done(db) == [(4, "tag_add", 1, CLASSIFIER), (1, "tag_add", 1, CLASSIFIER), (1, "tag_add", 3, CLASSIFIER), (1, "tag_remove", 3, CLASSIFIER)]
    assert business() == before


def test_refused(db, mails):  # noqa: F811
    """거절은 까닭과 번호로 구분한다. 하나라도 거절되거나 이력을 저장하지 못하면 모두 취소하되 바깥 트랜잭션은 이어진다."""
    assert mails.delete("/records/mail/2", headers={"X-Item-Count": "0"}).status_code == 200
    assert mails.delete("/records/mail/3", headers={"X-Item-Count": "0"}).status_code == 200
    staff_change(db, dict(action="add", mail=4, tag=2))
    tags.change_tag(db, dict(action="deactivate", tag=2, version=1))
    before = snapshot(db)
    for mid, change, expected in ((2, dict(add=[1]), ("no_mail", 2)), (3, dict(remove=[1]), ("deleted_mail", 3)),
                                  (1, dict(add=[1, 99]), ("no_tag", 99)), (1, dict(add=[1, 2, 3]), ("inactive_tag", 2))):
        with connect() as outer:
            outer.execute("UPDATE customer SET name='바깥에서 고침' WHERE id=2")
            with pytest.raises(Refused) as refused:
                change_tags(outer, mid, **change)
            assert (refused.value.reason, refused.value.id) == expected
            assert outer.execute("SELECT name FROM customer WHERE id=2").fetchone() == ("바깥에서 고침",)
            outer.rollback()
    for mid, reason in ((2, "no_mail"), (3, "deleted_mail")):
        with pytest.raises(Refused) as refused:
            mail_tags(db, mid)
        assert (refused.value.reason, refused.value.id) == (reason, mid)
    for mid, change in (("1", {}), (True, {}), (1, dict(add=["발주요청"])), (1, dict(add="1")), (1, dict(add=[True])), (1, dict(remove=1)), (1, dict(add=[1, 3], remove=[3]))):
        with pytest.raises(ValueError):
            change_tags(db, mid, **change)
    with pytest.raises(ValueError):
        mail_tags(db, "1")
    # 이미 붙은 태그는 사용하지 않게 됐어도 거절하지 않는다.
    change_tags(db, 4, add=[2])
    reject(db, "tag_remove")
    with pytest.raises(psycopg.errors.CheckViolation):
        change_tags(db, 4, add=[1], remove=[2])
    assert {**snapshot(db), "sequences": 0} == {**before, "sequences": 0}


def test_removed_by_staff(db, mails, send):  # noqa: F811
    """직원이 마지막으로 뗀 태그만 알린다. 누가 다시 붙이면 빠지고, 프로그램이 뗀 것과 다른 메일의 것은 들어가지 않는다."""
    act = lambda action, tag, mail=1: send("/mail-tags", action=action, mail=mail, tag=tag)[0]  # noqa: E731
    change_tags(db, 1, add=[1, 2, 3])
    change_tags(db, 4, add=[1])
    change_tags(db, 1, remove=[3])
    assert act("remove", 2) == act("remove", 1) == 204
    assert (mail_tags(db, 1), mail_tags(db, 4)) == ({"attached": [], "removed": [1, 2]}, {"attached": [1], "removed": []})
    assert send("/tags", action="deactivate", tag=2, version=1)[0] == act("add", 1) == 204
    assert mail_tags(db, 1) == {"attached": [1], "removed": [2]}
    # 막지는 않는다. 분류 프로그램이 건너뛰지 않으면 다시 붙고, 그 뒤에 프로그램이 떼면 직원이 뗀 것이 아니다.
    assert act("remove", 1) == 204
    change_tags(db, 1, add=[1])
    change_tags(db, 1, remove=[1])
    assert mail_tags(db, 1) == {"attached": [], "removed": [2]}


def test_together(db, mails):  # noqa: F811
    """직원과 같은 태그를 함께 붙이면 연결과 이력이 하나이고 주체는 먼저 넣은 쪽이다. 분류기 둘이 반대 차례로 붙여도 멈추지 않는다."""
    def overlap(first, second, *, then=lambda holder: None):
        """first가 커밋하기 전에 second를 시작하고, second가 기다리는 동안 then을 한다."""
        def late():
            with connect() as other:
                second(other)

        with connect() as holder, ThreadPoolExecutor(1) as pool:
            # 열린 트랜잭션이 있어야 first의 변경이 holder의 커밋을 기다린다.
            holder.execute("SELECT 1")
            first(holder)
            waiting = pool.submit(late)
            while not db.execute("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid)))", (holder.info.backend_pid,)).fetchone()[0]:
                assert not waiting.done()
            then(holder)
            holder.commit()
            waiting.result(timeout=10)

    by_staff = partial(staff_change, data=dict(action="add", mail=1, tag=1))
    by_program = partial(change_tags, mid=1, add=[1])
    overlap(by_staff, by_program)
    assert done(db) == [(1, "tag_add", 1, STAFF)]
    change_tags(db, 1, remove=[1])
    overlap(by_program, by_staff)
    assert done(db)[2:] == [(1, "tag_add", 1, CLASSIFIER)] and mail_tags(db, 1)["attached"] == [1]
    overlap(partial(change_tags, mid=4, add=[1]), partial(change_tags, mid=4, add=[3, 1]), then=partial(change_tags, mid=4, add=[3]))
    assert mail_tags(db, 4)["attached"] == [1, 3] and len(done(db)) == 5


def test_readme_example(db, mails, capsys):  # noqa: F811
    """README의 예제를 적힌 그대로 실행한다. 직원이 뗀 태그는 다시 붙지 않고, 거절되면 까닭을 알린다."""
    code, = (code for code in re.findall(r"```python\n(.*?)```", Path(__file__).with_name("README.md").read_text(), re.S)
             if "from mail_tags import" in code)
    tags.change_tag(db, dict(action="edit", tag=1, version=1, name="견적", description=""))
    exec(code, {"mid": 1})
    assert mail_tags(db, 1) == {"attached": [1], "removed": []}
    staff_change(db, dict(action="remove", mail=1, tag=1))
    exec(code, {"mid": 1})
    assert mail_tags(db, 1) == {"attached": [], "removed": [1]} and actions(db) == ["tag_add", "tag_remove"]
    exec(code, {"mid": 99})
    assert capsys.readouterr().out == "no_mail 99\n"
