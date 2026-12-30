"""바깥의 수집·발송 프로그램이 부르는 함수의 모양. 웹 화면과 상관없이 지켜야 한다."""
import inspect
import re
import subprocess
import sys
from pathlib import Path

import pytest

import app
import mail_store
import mail_sync
import mail_tags
import virtual_mail
from backend.mail import routes
from test_mail_sync import LETTER, external, submit  # noqa: F401
from test_virtual_mail import draft, read

pytestmark = pytest.mark.contract

ROOT = Path(__file__).parent
NONE = inspect.Parameter.empty
KEYS = {"request_id", "version", "requester", "source", "account", "state", "attempt", "updated", "result", "parent", "mid",
        "link_method", "quote_id", "estimate_id", "order_id", "matching_parent", "retry_blocked", "visible_parent",
        "sender_address", "title", "recipients"}


def shape(function):
    """이름만으로 부르는 인자는 앞에 *를 붙인다. 값은 기본값이고 없으면 NONE이다."""
    return [("*" * (p.kind is p.KEYWORD_ONLY) + p.name, p.default) for p in inspect.signature(function).parameters.values()]


def test_arguments():
    need = ["source", "account", "folder", "uid", "sender", "sender_address", "recipients", "title", "body", "sent"]
    optional = dict(sent_at=None, received_at=None, cc=(), original_id=None, in_reply_to=None, refs=(), files=(), uidvalidity="", recipient_names=(), cc_names=())
    assert shape(mail_sync.register) == [("db", NONE), *(("*" + name, NONE) for name in need),
                                         *(("*" + name, value) for name, value in optional.items())]
    assert shape(mail_sync.requests) == [("db", NONE), ("*limit", None)]
    assert shape(mail_sync.claim) == [("source", NONE), ("account", NONE)]
    assert shape(mail_sync.finish) == [("request_id", NONE), ("attempt", NONE), ("state", NONE), ("*result", "")]
    assert shape(mail_tags.active_tags) == [("db", NONE)]
    assert shape(mail_tags.mail_tags) == [("db", NONE), ("mid", NONE), ("*lock", False)]
    assert shape(mail_tags.change_tags) == [("db", NONE), ("mid", NONE), ("*add", ()), ("*remove", ())]


def test_one_conflict_class():
    """수집 프로그램이 잡는 예외와 화면이 409로 바꾸는 예외가 같은 것이어야 한다."""
    assert mail_sync.RetryConflict is virtual_mail.RetryConflict is routes.RetryConflict is mail_store.RetryConflict
    assert issubclass(mail_sync.LinkConflict, mail_store.RetryConflict)
    assert app.PostgresMailbox is mail_store.PostgresMailbox


def test_requests(external, web, db):  # noqa: F811
    first, second = submit(web), submit(web)
    items = mail_sync.requests(db)
    assert [item["request_id"] for item in items] == [second, first]
    assert all(item.keys() == KEYS and item["mid"] is None and item["state"] == "pending" for item in items)
    assert [item["request_id"] for item in mail_sync.requests(db, limit=1)] == [second]


def test_collector_runs_without_the_web(db):
    """웹 화면을 만드는 파일을 부르지 않고도 원문을 등록한다."""
    code = """if True:
        import sys
        from database import connect
        from mail_sync import register
        with connect() as db:
            print(register(db, source="sample", account="sales", folder="Inbox", uid="1", sender="문의자",
                           sender_address="buyer@example.test", recipients=["sales@example.test"], title="문의", body="본문", sent=False))
        assert not {"app", "backend"} & sys.modules.keys()"""
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert db.execute("SELECT title FROM mail WHERE id=%s", (int(result.stdout),)).fetchone() == ("문의",)


def test_names(db):
    """이름은 넘기지 않아도 되고, 다시 등록할 때 견주지 않는다. 비어 있던 이름만 채우고 이미 있는 이름은 바꾸지 않는다."""
    first = dict(recipient_names=[" 영업\n팀 "], cc_names=("",))
    letters = lambda **names: mail_sync.register(db, **LETTER, **names)  # noqa: E731
    stored = lambda: db.execute("SELECT recipient_names,cc_names FROM mail").fetchall()  # noqa: E731
    mid = letters()
    assert stored() == [(None, None)]
    assert letters(recipient_names=[""]) == mid and stored() == [(None, None)]
    assert letters(**first) == mid and stored() == [(["영업 팀"], None)]
    assert letters() == letters(recipient_names=["다른 이름"], cc_names=["<b>협력사</b>" + "가" * 300]) == mid
    assert stored() == [(["영업 팀"], [("<b>협력사</b>" + "가" * 300)[:200]])]
    shown = mail_store.PostgresMailbox(db, "staff").detail(mid)
    assert (shown["recipient_names"], shown["recipients"]) == (["영업 팀"], LETTER["recipients"]) and len(shown["cc_names"][0]) == 200
    for wrong in (dict(recipient_names=["가", "나"]), dict(cc_names=[None]), dict(cc_names="가"), dict(recipient_names=None)):
        with pytest.raises(ValueError, match="names"):
            letters(**wrong)
    assert db.execute("SELECT count(*) FROM mail").fetchone() == (1,)
    # 머리글을 못 읽어 생긴 글자 때문에 메일을 잃지 않는다.
    broken = mail_sync.register(db, **{**LETTER, "uid": "3"}, recipient_names=["영업\udceb팀"], cc_names=["\ud800"])
    assert db.execute("SELECT recipient_names,cc_names FROM mail WHERE id=%s", (broken,)).fetchone() == (["영업 팀"], None)
    # 새 메일은 처음부터 이름과 함께 저장한다.
    other = mail_sync.register(db, **{**LETTER, "uid": "2", "recipients": ["a@example.test", "b@example.test"], "cc": ()}, recipient_names=["", "나"])
    assert db.execute("SELECT recipient_names,cc_names FROM mail WHERE id=%s", (other,)).fetchone() == (["", "나"], None)


def test_readme_examples(external, monkeypatch, request, db):  # noqa: F811
    """README의 등록과 발송 예제를 적힌 그대로 실행한다."""
    monkeypatch.setenv("MAIL_ACCOUNT", "sales")
    web = request.getfixturevalue("web")
    collect, send = (code for code in re.findall(r"```python\n(.*?)```", (ROOT / "README.md").read_text(), re.S)
                     if "from mail_sync import" in code)
    names = {}
    exec(collect, names)
    assert db.execute("SELECT title,body,recipient_names FROM mail WHERE id=%s", (names["mid"],)).fetchone() == ("도면 문의", "견적 부탁드립니다.", ["영업팀"])
    payload = draft("visitor@example.test", mode="external", channel='["sample", "sales", "sales@example.test"]')
    key = read(web + "/messages/staff", payload)["request_id"]
    exec(send, names)
    assert names["item"]["request_id"] == key and names["item"]["result"] == "합성 접수"
