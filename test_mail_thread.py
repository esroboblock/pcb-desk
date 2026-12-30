"""답장으로 이어진 대화와 첨부 zip: 잇는 규칙, 메일함의 경계, 길이 제한, zip 안의 이름과 실행 파일."""
import io
import json
import unicodedata
import zipfile
from datetime import timedelta
from urllib.error import HTTPError
from urllib.parse import quote as encoded
from urllib.request import urlopen

import pytest

from backend.common.workdays import KST
from backend.mail import thread as module
from backend.mail.thread import thread
from test_mail_search import NOW, letter
from test_virtual_mail import draft
from virtual_mail import PostgresMailbox as VirtualMailbox

pytestmark = pytest.mark.module


def titles(db, mid, box="staff"):
    return [row["title"] for row in thread(db, box, mid)["messages"]]


def remove(db, mid, box="staff"):
    db.execute("DELETE FROM mailbox_entry WHERE mid=%s AND mailbox=%s", (mid, box))


def test_headers(db):
    """받은 메일, 우리 답장, 다시 받은 메일이 어느 것을 열어도 시각 순서로 이어진다. 가운데가 없어도 References로 이어진다."""
    third = letter(db, "셋", in_reply_to="<둘>", refs=["<하나>", "<둘>"], received_at=NOW + timedelta(hours=2))
    first = letter(db, "하나")
    second = letter(db, "둘", in_reply_to="<하나>", refs=["<하나>"], sent=True, sent_at=NOW + timedelta(hours=1), received_at=None)
    letter(db, "Re: 하나")
    assert [titles(db, mid) for mid in (first, second, third)] == [["하나", "둘", "셋"]] * 3
    found = thread(db, "staff", first)
    assert found["more"] is False
    assert {k: v for k, v in found["messages"][1].items() if k != "id"} == {
        "title": "둘", "sender": "합성", "sent": True, "is_read": True, "attached": False,
        "time": f"{(NOW + timedelta(hours=1)).astimezone(KST):%Y-%m-%d %H:%M:%S}"}
    # 대화를 보는 것만으로는 읽음이 되지 않는다.
    assert db.execute("SELECT is_read FROM mailbox_entry WHERE mid=%s", (third,)).fetchone() == (False,)
    remove(db, second)
    assert titles(db, third) == ["하나", "셋"]
    with pytest.raises(LookupError):
        thread(db, "staff", second)
    # 원문이 우리에게 온 적이 없어도 같은 원문에 답장한 메일끼리는 이어진다.
    a, _ = letter(db, "가", in_reply_to="<없음>"), letter(db, "나", refs=["<없음>"])
    assert titles(db, a) == ["가", "나"]


def test_strange_headers(db):
    """서로를 가리키거나 Message-ID가 겹쳐도 한 번씩만 들고, 빈 머리글로는 잇지 않으며 다른 계정과 섞이지 않는다."""
    a = letter(db, "A", original_id="<겹침>", in_reply_to="<B>")
    letter(db, "B", in_reply_to="<겹침>", refs=["<겹침>", "<겹침>", "<B>"])
    letter(db, "C", original_id="<겹침>")
    other = letter(db, "다른 계정", original_id="<겹침>", account="staff-2")
    source = letter(db, "다른 곳", original_id="<겹침>", source="다른 프로그램")
    empty = [letter(db, name, original_id=value, in_reply_to=value) for name, value in (("빈1", ""), ("빈2", ""), ("칸1", " "), ("칸2", " "), ("없음1", None), ("없음2", None))]
    assert titles(db, a) == ["A", "B", "C"]
    assert [len(titles(db, mid)) for mid in (other, source, *empty)] == [1] * 8


def test_words_in_headers(db):
    """머리글의 주석과 설명은 잇지 않는다. 같은 원문을 가리키면 주석이나 꺾쇠가 달라도 잇는다."""
    a = letter(db, "A", in_reply_to="<p@one.test> (parent)")
    b = letter(db, "B", in_reply_to="<q@two.test> (parent)")
    letter(db, "A2", in_reply_to="(other (parent) <q@two.test>) <p@one.test>")
    letter(db, "A3", refs=["<x@one.test>(parent)", "p@one.test"])
    letter(db, "A4", original_id="p@one.test")
    # 수집할 때 빈칸에서 나뉜 주석도 잇지 않는다.
    cut = [letter(db, name, refs=[f"<{name}@x.test>", "(mail", "from", "sales@one.test", "again)"]) for name in ("조각1", "조각2")]
    old = [letter(db, name, in_reply_to="Your message of Mon, 28 Dec 2026 from sales@one.test (parent)") for name in ("옛1", "옛2")]
    odd = [letter(db, name, original_id=f"<foo({name})@x.test>") for name in ("괄호1", "괄호2")]
    letter(db, "괄호1의 답", in_reply_to="<foo(괄호1)@x.test>")
    assert titles(db, a) == ["A", "A2", "A3", "A4"]
    assert [titles(db, mid) for mid in (b, *cut, *old, *odd)] == [["B"], ["조각1"], ["조각2"], ["옛1"], ["옛2"], ["괄호1", "괄호1의 답"], ["괄호2"]]


def test_boxes(db, monkeypatch):
    """저장된 답장 관계로도 잇는다. 가상 고객은 자기 메일함에 있는 메일만 본다."""
    monkeypatch.setenv("MAIL_DEMO", "1")
    guest, other = "guest@example.test", "other@example.test"
    first = VirtualMailbox(db, guest).send(draft(title="문의"))
    second = VirtualMailbox(db, "staff").reply(first, draft(to=guest, title="답"))
    # 직원이 같은 대화에서 다른 고객에게만 보낸 메일은 첫 고객에게 보이지 않는다.
    third = VirtualMailbox(db, "staff").reply(first, draft(to=other, title="다른 곳에 물음"))
    VirtualMailbox(db, guest).reply(second, draft(title="다시"))
    assert titles(db, second) == ["문의", "답", "다른 곳에 물음", "다시"]
    assert titles(db, first, guest) == ["문의", "답", "다시"] and titles(db, third, other) == ["다른 곳에 물음"]
    with pytest.raises(LookupError):
        thread(db, guest, third)
    assert [row["sent"] for row in thread(db, guest, first)["messages"]] == [True, False, True]
    remove(db, second)
    assert titles(db, first) == ["문의", "다른 곳에 물음"]
    assert titles(db, first, guest) == ["문의", "답", "다시"]


def test_long(db, monkeypatch):
    """대화가 길면 연 메일과 최근 메일을 합쳐 정한 수만 싣는다."""
    monkeypatch.setattr(module, "LIMIT", 3)
    mids = [letter(db, name, refs=["<같음>"], received_at=NOW + timedelta(minutes=i)) for i, name in enumerate("ABCDE")]
    assert (titles(db, mids[0]), titles(db, mids[2]), titles(db, mids[4])) == (["A", "D", "E"], ["C", "D", "E"], ["C", "D", "E"])
    assert thread(db, "staff", mids[0])["more"] is True
    remove(db, mids[1])
    remove(db, mids[2])
    assert thread(db, "staff", mids[0])["more"] is False


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_download(db, web):
    """zip 안의 이름은 폴더 밖으로 풀리지 않고 겹치지 않으며 실행 파일은 빠진다. 대화의 주소도 함께 본다."""
    files = [("도면.pdf", b"1"), ("도면.pdf", b"2"), ("도면.PDF", b"3"), (unicodedata.normalize("NFD", "도면.pdf"), b"4"), ("도면 (2).pdf", b"5"),
             ("설치.exe", b"MZ"), ("이름 없음", b"6"), ("이름 없음", b"7"), ("a:b?.txt", b"8"), ("...", b"9"), (".설정", b"10"), (".설정", b"11")]
    mid = letter(db, "견적/요청\n도면 ", files=files)
    # 예전에 저장된 이름에는 폴더가 있을 수 있다.
    db.execute("INSERT INTO mail_file(mid,filename,content) VALUES (%s,'../../밖.txt',%s),(%s,'C:\\폴더\\안.txt',%s)", (mid, b"12", mid, b"13"))
    program, plain = letter(db, "프로그램", files=[("설치.exe", b"MZ")]), letter(db, "없음")
    with urlopen(f"{web}/messages/staff/{mid}/files.zip") as response:
        body, headers = response.read(), response.headers
    with zipfile.ZipFile(io.BytesIO(body)) as saved:
        assert saved.testzip() is None
        assert {info.filename: saved.read(info) for info in saved.infolist()} == {
            "도면.pdf": b"1", "도면 (2).pdf": b"2", "도면 (3).PDF": b"3", "도면 (4).pdf": b"4", "도면 (2) (2).pdf": b"5", "이름 없음": b"6", "이름 없음 (2)": b"7",
            "a_b_.txt": b"8", "첨부": b"9", ".설정": b"10", ".설정 (2)": b"11", ".._.._밖.txt": b"12", "C__폴더_안.txt": b"13"}
        assert all(info.flag_bits & 0x800 for info in saved.infolist() if not info.filename.isascii())
    assert headers["Content-Type"] == "application/zip" and headers["X-Content-Type-Options"] == "nosniff" and "sandbox" in headers["Content-Security-Policy"]
    assert headers["Content-Disposition"] == "attachment; filename*=UTF-8''" + encoded("견적_요청_도면.zip")
    with urlopen(f"{web}/messages/staff/{mid}/thread") as response:
        assert [row["id"] for row in json.load(response)["messages"]] == [mid]
    assert not db.execute("SELECT is_read FROM mailbox_entry WHERE mid=%s", (mid,)).fetchone()[0]
    for path, code in ((f"staff/{program}/files.zip", 403), (f"staff/{plain}/files.zip", 404), ("staff/999/files.zip", 404), ("staff/999/thread", 404),
                       (f"a@example.test/{mid}/files.zip", 404), (f"a@example.test/{mid}/thread", 404)):
        with pytest.raises(HTTPError) as caught:
            urlopen(f"{web}/messages/{path}")
        assert caught.value.code == code, path
        assert code != 403 or "실행 파일" in json.load(caught.value)["message"]
