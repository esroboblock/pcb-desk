"""외부 프로그램이 부르는 mail_tags.py. 태그 읽기, 붙이고 떼기, 거절의 구분, 뗀 태그, 직원이나 다른 프로그램과 겹칠 때."""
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


def change(mid, **choice):
    """분류 프로그램처럼 새 연결에서 바꾸고 커밋한다."""
    with connect() as program:
        return change_tags(program, mid, **choice)


def test_read_and_change(db, mails, send):  # noqa: F811
    """활성 태그를 읽어 한 번에 여러 개를 붙이고 뗀다. 실제로 바뀐 것만 돌려주고, 되풀이해도 연결과 이력은 하나씩이며, 업무와 다른 메일은 그대로다."""
    assert send("/tags", action="edit", tag=3, version=1, name="납기", description="출고일을 물은 메일")[0] == 204
    assert send("/tags", action="deactivate", tag=2, version=1)[0] == 204
    assert active_tags(db) == [{"id": 3, "name": "납기", "description": "출고일을 물은 메일"}, {"id": 1, "name": "발주요청", "description": ""}]
    app.estimates.draft_from_items(db, 1, record=app.record)
    business = lambda: {name: rows for name, rows in snapshot(db).items() if name not in ("mail_tag", "business_history", "sequences")}  # noqa: E731
    before = business()
    assert change(4, add=[1]) == {"added": [1], "removed": []}
    assert change(1, add=[3, 1, 3]) == {"added": [1, 3], "removed": []}
    with psycopg.connect(db.info.dsn, row_factory=dict_row) as other:
        assert change_tags(other, 1, add={1}, remove=(3, 2, 99)) == {"added": [], "removed": [3]}
        assert mail_tags(other, 1, lock=True) == {"attached": [1], "removed": [3]}
    assert change(1) == {"added": [], "removed": []}
    assert mail_tags(db, 4) == {"attached": [1], "removed": []}
    assert done(db) == [(4, "tag_add", 1, CLASSIFIER), (1, "tag_add", 1, CLASSIFIER), (1, "tag_add", 3, CLASSIFIER), (1, "tag_remove", 3, CLASSIFIER)]
    assert business() == before


def test_refused(db, mails):  # noqa: F811
    """거절은 까닭과 번호로 구분한다. 하나라도 거절되거나 이력을 저장하지 못하면 이 호출에서 바꾼 것만 취소하고 바깥 트랜잭션은 이어진다."""
    assert mails.delete("/records/mail/2", headers={"X-Item-Count": "0"}).status_code == 200
    assert mails.delete("/records/mail/3", headers={"X-Item-Count": "0"}).status_code == 200
    staff_change(db, dict(action="add", mail=4, tag=2))
    tags.change_tag(db, dict(action="deactivate", tag=2, version=1))
    before = snapshot(db)
    for mid, choice, expected in ((2, {}, ("no_mail", 2)), (3, dict(remove=[1]), ("deleted_mail", 3)),
                                  (1, dict(add=[1, 99]), ("no_tag", 99)), (1, dict(add=[1, 2, 3]), ("inactive_tag", 2))):
        with connect() as outer:
            outer.execute("UPDATE customer SET name='바깥에서 고침' WHERE id=2")
            with pytest.raises(Refused) as refused:
                change_tags(outer, mid, **choice)
            assert (refused.value.reason, refused.value.id) == expected
            assert outer.execute("SELECT name,(SELECT count(*) FROM mail_tag) FROM customer WHERE id=2").fetchone() == ("바깥에서 고침", 1)
            outer.rollback()
    for mid, reason in ((2, "no_mail"), (3, "deleted_mail")):
        for lock in (False, True):
            with connect() as program, pytest.raises(Refused) as refused:
                mail_tags(program, mid, lock=lock)
            assert (refused.value.reason, refused.value.id) == (reason, mid)
    for mid, choice in (("1", {}), (True, {}), (1, dict(add=["발주요청"])), (1, dict(add="1")), (1, dict(add=[True])), (1, dict(remove=1)), (1, dict(add=[1, 3], remove=[3]))):
        with pytest.raises(ValueError):
            change(mid, **choice)
    with pytest.raises(ValueError):
        mail_tags(db, "1")
    # 이미 붙은 태그는 사용하지 않게 됐어도 거절하지 않는다.
    assert change(4, add=[2]) == {"added": [], "removed": []}
    reject(db, "tag_remove")
    with pytest.raises(psycopg.errors.CheckViolation):
        change(4, add=[1], remove=[2])
    assert {**snapshot(db), "sequences": 0} == {**before, "sequences": 0}


def test_caller_decides(db, mails):  # noqa: F811
    """저장은 호출자의 커밋 때다. 새 연결의 첫 호출이어도 호출자가 되돌리거나 다음 문장이 실패하면 태그와 이력이 함께 취소된다."""
    with connect() as program:
        assert change_tags(program, 1, add=[1, 2]) == {"added": [1, 2], "removed": []}
        assert done(db) == [] and mail_tags(db, 1)["attached"] == []
        program.rollback()
    with pytest.raises(psycopg.errors.DivisionByZero), connect() as program:
        change_tags(program, 1, add=[1])
        program.execute("SELECT 1/0")
    assert done(db) == [] and mail_tags(db, 1) == {"attached": [], "removed": []}
    # 잠가도 소용없는 연결은 거절한다. 자동 커밋 연결도 트랜잭션을 열면 쓸 수 있다.
    for call in (partial(mail_tags, lock=True), partial(change_tags, add=[1])):
        with pytest.raises(ValueError, match="트랜잭션 안에서"):
            call(db, 1)
        with connect() as program:
            program.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            with pytest.raises(ValueError, match="READ COMMITTED"):
                call(program, 1)
        with db.transaction(force_rollback=True):
            assert call(db, 1)
    assert done(db) == []


def test_removed(db, mails, send):  # noqa: F811
    """마지막 실제 변경이 떼기인 태그는 누가 뗐든 알린다. 누구든 다시 붙이면 빠지고, 한 번도 붙지 않은 태그와 다른 메일의 것은 들어가지 않는다."""
    act = lambda action, tag: send("/mail-tags", action=action, mail=1, tag=tag)[0]  # noqa: E731
    change(1, add=[1, 2])
    change(4, add=[1])
    assert act("remove", 1) == 204
    assert (mail_tags(db, 1), mail_tags(db, 4)) == ({"attached": [2], "removed": [1]}, {"attached": [1], "removed": []})
    # 직원이 뗀 것을 프로그램이 다시 붙이면 빠지고, 프로그램이 떼면 다시 들어간다. 바뀐 것이 없는 요청과 이름 바꾸기는 상관없다.
    change(1, add=[1])
    assert act("remove", 3) == act("add", 1) == 204
    assert mail_tags(db, 1) == {"attached": [1, 2], "removed": []}
    change(1, remove=[1, 2, 3])
    change(1, remove=[1])
    assert send("/tags", action="edit", tag=1, version=1, name="발주", description="")[0] == send("/tags", action="deactivate", tag=2, version=1)[0] == 204
    assert mail_tags(db, 1) == {"attached": [], "removed": [1, 2]}
    assert act("add", 1) == 204 and mail_tags(db, 1) == {"attached": [1], "removed": [2]}


def overlap(db, first, second, then=lambda holder: None):
    """first가 커밋하기 전에 second를 시작하고, second가 기다리는 동안 then을 한다. second의 결과를 돌려준다."""
    def late():
        with connect() as other:
            return second(other)

    # 검사가 떨어져도 holder부터 되돌려 기다리던 second가 끝나게 한다.
    with ThreadPoolExecutor(1) as pool, connect() as holder:
        # 열린 트랜잭션이 있어야 first의 변경이 holder의 커밋을 기다린다.
        holder.execute("SELECT 1")
        first(holder)
        waiting = pool.submit(late)
        while not db.execute("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid)))", (holder.info.backend_pid,)).fetchone()[0]:
            assert not waiting.done()
        then(holder)
        holder.commit()
        return waiting.result(timeout=10)


def classify(program, *chosen):
    """README의 차례대로 잠그고 읽어, 붙어 있거나 뗀 태그를 건너뛰고 붙인다."""
    now = mail_tags(program, 1, lock=True)
    return change_tags(program, 1, add=[tag for tag in chosen if tag not in now["attached"] + now["removed"]])["added"]


@pytest.mark.parametrize("actor,remove", [(STAFF, lambda other, tag: staff_change(other, dict(action="remove", mail=1, tag=tag))),
                                          (CLASSIFIER, lambda other, tag: change_tags(other, 1, remove=[tag]))], ids=["직원", "다른 프로그램"])
def test_removal_and_classifier(db, mails, actor, remove):  # noqa: F811
    """떼기가 먼저면 분류기는 기다렸다 건너뛴다. 분류기가 먼저면 떼기가 기다렸다 떼고, 다시 시도한 분류기도 되살리지 않는다."""
    change(1, add=[1])
    assert overlap(db, partial(remove, tag=1), lambda program: classify(program, 1)) == []
    assert mail_tags(db, 1) == {"attached": [], "removed": [1]}
    overlap(db, lambda program: classify(program, 1, 2), partial(remove, tag=2))
    assert mail_tags(db, 1) == {"attached": [], "removed": [1, 2]}
    with connect() as program:
        assert classify(program, 1, 2) == []
    assert done(db) == [(1, "tag_add", 1, CLASSIFIER), (1, "tag_remove", 1, actor), (1, "tag_add", 2, CLASSIFIER), (1, "tag_remove", 2, actor)]


def test_order(db, mails):  # noqa: F811
    """잠그고 읽은 뒤에는 붙였다 떼는 변경이 끼어들지 못한다. 그동안 직원이 메일을 여는 것은 막지 않고, 메일 삭제는 기다린다."""
    def back_and_forth(other):
        for action in ("add", "remove"):
            staff_change(other, dict(action=action, mail=1, tag=3))

    def meanwhile(program):
        # 막히면 멈추지 않고 떨어지도록 기다리는 시간을 정한다.
        assert ThreadPoolExecutor(1).submit(mails.post, "/messages/staff/1").result(timeout=10).status_code == 200
        assert db.execute("SELECT is_read FROM mailbox_entry WHERE mid=1").fetchone() == (True,)
        assert change_tags(program, 1, add=[3])["added"] == [3]

    overlap(db, lambda program: mail_tags(program, 1, lock=True), back_and_forth, meanwhile)
    assert done(db) == [(1, "tag_add", 3, CLASSIFIER), (1, "tag_remove", 3, STAFF)]
    gone = overlap(db, lambda program: change_tags(program, 2, add=[1]), lambda other: mails.delete("/records/mail/2", headers={"X-Item-Count": "0"}).status_code)
    assert gone == 200 and db.execute("SELECT count(*) FROM mail_tag").fetchone() == (0,)


def test_together(db, mails):  # noqa: F811
    """직원과 같은 태그를 함께 붙이면 연결과 이력이 하나이고 주체는 먼저 넣은 쪽이다. 분류기 둘이 반대 차례로 붙여도 멈추지 않는다."""
    by_staff = partial(staff_change, data=dict(action="add", mail=1, tag=1))
    by_program = partial(change_tags, mid=1, add=[1])
    assert overlap(db, by_staff, by_program) == {"added": [], "removed": []}
    assert done(db) == [(1, "tag_add", 1, STAFF)]
    change(1, remove=[1])
    overlap(db, by_program, by_staff)
    assert done(db)[2:] == [(1, "tag_add", 1, CLASSIFIER)] and mail_tags(db, 1)["attached"] == [1]
    assert overlap(db, partial(change_tags, mid=4, add=[1]), partial(change_tags, mid=4, add=[3, 1]), partial(change_tags, mid=4, add=[3])) == {"added": [], "removed": []}
    assert mail_tags(db, 4)["attached"] == [1, 3] and len(done(db)) == 5


def test_readme_example(db, mails, capsys):  # noqa: F811
    """README의 예제를 적힌 그대로 실행한다. 뗀 태그는 다시 붙지 않고, 거절되면 까닭을 알린다."""
    code, = (code for code in re.findall(r"```python\n(.*?)```", Path(__file__).with_name("README.md").read_text(), re.S)
             if "from mail_tags import" in code)
    tags.change_tag(db, dict(action="edit", tag=1, version=1, name="견적", description=""))
    exec(code, {"mid": 1})
    assert mail_tags(db, 1) == {"attached": [1], "removed": []}
    staff_change(db, dict(action="remove", mail=1, tag=1))
    exec(code, {"mid": 1})
    assert mail_tags(db, 1) == {"attached": [], "removed": [1]} and actions(db) == ["tag_add", "tag_remove"]
    exec(code, {"mid": 99})
    assert capsys.readouterr().out == "붙인 태그 [1]\n붙인 태그 []\nno_mail 99\n"
