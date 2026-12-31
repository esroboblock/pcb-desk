"""직원 메일함의 조회 조건: 주소와 구조의 해석과 거절, 조건마다의 판정, 보고 업무일의 구간, 조회 주소."""
import unicodedata
from datetime import date, datetime, timedelta, timezone

import psycopg
import pytest

import app
from backend import desk
from backend.common import workdays
from backend.common.documents import Invalid
from backend.common.workdays import KST
from backend.mail import routes, tags
from backend.mail.search import from_address, period_range, read_conditions, search, to_address
from backend.quote_requests.service import set_canceled
from mail_sync import enqueue, register
from mail_store import PostgresMailbox, works_version
from test_mail_sync import LETTER
from test_order import change, current_link, model, new_order
from test_permissions import client
from test_saved_filters import person
from test_virtual_mail import draft

pytestmark = pytest.mark.module
OURS = "sales@example.test"
NOW = datetime(2026, 12, 22, 9, tzinfo=KST)


def letter(db, title, **changes):
    """바깥에서 가져온 메일 한 통의 번호. 적지 않으면 우리 주소로 지금 받은 메일이다."""
    return register(db, **{**LETTER, "uid": title, "original_id": f"<{title}>", "title": title, "cc": (), "files": (), "in_reply_to": None, "refs": (),
                           "sent_at": None if not changes.get("sent") else NOW, "received_at": NOW, **changes})


def find(db, *, direction="received", **conditions):
    """조건에 맞는 메일의 제목."""
    found = search(db, {"direction": direction, **conditions}, addresses=[OURS.upper()], now=NOW)
    titles = dict(db.execute("SELECT id,title FROM mail").fetchall())
    assert found["ids"] == sorted(set(found["ids"]), reverse=True)
    return "".join(sorted(titles[mid] for mid in found["ids"]))


def test_tags(db):
    """모두 포함, 하나 이상 포함, 제외, 태그 없음. 이름을 바꾸거나 사용하지 않게 해도 같은 번호로 찾는다."""
    a, b, c, d = (letter(db, title) for title in "ABCD")
    request, urgent, old = (tags.add_tag(db, {"name": name, "description": ""}) for name in ("견적요청", "긴급", "옛 분류"))
    for mail, tag in ((a, request), (a, urgent), (b, request), (d, old)):
        tags.change_mail_tag(db, dict(action="add", mail=mail, tag=tag))
    tags.change_tag(db, dict(action="deactivate", tag=old, version=1))
    tags.change_tag(db, dict(action="edit", tag=urgent, version=1, name="급함", description=""))
    assert [find(db, tags=chosen) for chosen in ({"all": [urgent, request]}, {"any": [request, urgent]}, {"all": [request], "exclude": [urgent]}, {"none": True})] == ["A", "AB", "B", "C"]
    assert [find(db, tags=chosen) for chosen in ({"exclude": [request, old]}, {"all": [old]}, {"any": [urgent, old], "exclude": [request]})] == ["C", "D", "D"]
    assert (find(db), find(db, words="#급함"), find(db, words="긴급"), find(db, words="견적요청", tags={"exclude": [urgent]})) == ("ABCD", "A", "", "B")
    with pytest.raises(Invalid, match="없는 태그"):
        find(db, tags={"all": [request], "exclude": [10**30]})


def test_one_address(db):
    """보낸 사람, 받는 사람, 참조 가운데 하나와 주소 전체가 같은 메일. 받은 메일과 보낸 메일을 함께 찾을 때는 각자의 시각으로 기간을 본다."""
    early, late = NOW - timedelta(days=3), NOW
    letter(db, "A", sender_address="Buyer@Example.test")
    letter(db, "B", cc=["buyer@example.test"], received_at=early, sent_at=late)
    letter(db, "C", recipients=["other@example.test", "BUYER@example.test"], sent=True, received_at=None, sent_at=late)
    letter(db, "D", sender_address="xbuyer@example.test", recipients=["buyer@example.test.kr"], body="buyer@example.test")
    letter(db, "E", sent=True, cc=["buyer@example.test"], received_at=late, sent_at=early)
    db.execute("INSERT INTO mail(sender,title) VALUES ('옛 메일','F')")
    look = lambda direction, **more: find(db, direction=direction, address=" BUYER@Example.Test ", **more)  # noqa: E731
    assert (look("both"), look("received"), look("sent"), find(db, direction="both")) == ("ABCE", "AB", "CE", "ABCDEF")
    assert (look("both", words="본문", registered=False), look("both", period={"kind": "today"})) == ("ABCE", "AC")
    for wrong in ("receipt", "replied"):
        with pytest.raises(Invalid, match="받은 메일에서만"):
            find(db, direction="both", **{wrong: {"receipt": "cc", "replied": True}[wrong]})
    conditions = {"direction": "both", "address": "buyer+1@example.test"}
    assert to_address(conditions) == {"box": "all", "addr": "buyer+1@example.test"} and read_conditions(from_address(to_address(conditions).items())) == conditions
    for wrong in ("", " ", None, 1, "a b@example.test", "a\0@example.test", "\ud800@example.test", "a" * 250 + "@a.kr",
                  "not-an-address", "a@@b", "a@b@example.test", "@b", "a@", "@"):
        with pytest.raises(Invalid, match="주소"):
            read_conditions({"direction": "both", "address": wrong})


def test_refused_address(db):
    """주소가 될 수 없는 값은 조회도 필터의 저장도 400이다. 점이 없는 도메인이나 +가 든 주소는 받는다."""
    web, (send, shown) = client("mail"), person("a", "mail")
    status = lambda address: web.get("/messages/staff/search", query_string={"box": "all", "addr": address}).status_code  # noqa: E731
    save = lambda address: send("add", target="mail", name=address, conditions={"direction": "both", "address": address})[0]  # noqa: E731
    for wrong in ("a@@b", "not-an-address", "@b", "a@"):
        assert (status(wrong), save(wrong)) == (400, 400)
    assert shown() == []
    for right in ("buyer+1@example.test", "a@b"):
        assert (status(right), save(right)) == (200, 204)


def test_words_and_registration(db, quote):
    """화면의 찾기와 같은 칸에서 낱말이 모두 든 메일을 찾는다. 등록 여부의 수는 등록 여부만 빼고 센다."""
    letter(db, "A", body="할인 50%_이내\n" + unicodedata.normalize("NFD", "납기 문의"), sender="Kim")
    letter(db, "B", body="할인 500 이내", recipients=["Buyer@example.test"])
    letter(db, "C", body="납기는 다음 주")
    db.execute("INSERT INTO sales_order(customer_id,number) VALUES (1,'S-1')")
    db.execute("INSERT INTO order_mail(order_id,mid) SELECT 1,id FROM mail WHERE title='C'")
    assert [find(db, words=words) for words in ("50%", "%_", "납기", "문의 KIM", "buyer@EXAMPLE", "\\", " \n ")] == ["A", "A", "AC", "A", "B", "", "ABC견적 요청"]
    # 메일 1은 고객사가 '테스트 전자'인 견적요청이 있고, C는 그 고객사의 수주에만 이었다.
    assert find(db, words="테스트 전자") == "C견적 요청"
    found = search(db, {"direction": "received", "words": "이내"}, addresses=[], now=NOW)
    assert found["counts"] == {"미등록": 2, "등록 완료": 0} and found["conditions"] == {"direction": "received", "words": "이내"}
    assert (find(db, registered=True), find(db, registered=False)) == ("C견적 요청", "AB")
    assert search(db, {"direction": "received", "registered": True}, addresses=[], now=NOW)["counts"] == {"미등록": 2, "등록 완료": 2}


def test_order_customers(db, quote):
    """발주로만 등록한 메일을 수주의 고객사 이름으로 찾는다. 이름을 고쳐도 수주에 적힌 이름이 보이고 두 이름 모두로 찾는다. 수주를 취소해도 찾고, 메일을 빼면 찾지 않는다."""
    a, b, c = (letter(db, title) for title in "ABC")
    with db.transaction():
        first, second, third = (app.create_order(db, new_order(model(name), customer=customer, mails=mails))
                                for name, customer, mails in (("가", 2, (a, b)), ("나", 1, ()), ("다", 2, ())))
        for order in (second, third):
            app.link_mail(db, {"order": order, "mail": b, "action": "link"})

    def known():
        rows = PostgresMailbox(db, "staff").messages()
        assert len({row["id"] for row in rows}) == len(rows)
        return {row["title"]: sorted(k["name"] for k in row["order_customers"]) for row in rows if row["title"] in "ABC"}

    assert db.execute("SELECT count(*) FROM mail WHERE sender_company_id IS NOT NULL AND id=ANY(%s)", ([a, b, c],)).fetchone() == (0,)
    assert (find(db, words="다른 고객"), find(db, words="다른 테스트")) == ("AB", "B")
    # 같은 고객사의 수주 둘에 이은 메일에도 이름은 하나다.
    assert known() == {"A": ["다른 고객"], "B": ["다른 고객", "테스트 전자"], "C": []}
    assert search(db, {"direction": "received"}, addresses=[], now=NOW)["counts"] == {"미등록": 1, "등록 완료": 3}
    db.execute("UPDATE customer SET name='새 이름' WHERE id=2")
    change(db, db.execute("SELECT id FROM order_model WHERE order_id=%s", (first,)).fetchone()[0], "취소", "일정 변경")
    assert (find(db, words="다른 고객"), find(db, words="새 이름")) == ("AB", "AB")
    for order, mail in ((second, b), (first, a)):
        app.link_mail(db, {**current_link(db, order, mail), "action": "remove"})
    assert (find(db, words="새 이름"), find(db, words="테스트 전자"), known()["B"]) == ("B", "견적 요청", ["다른 고객"])
    # 가상 고객의 목록에는 싣지 않는다.
    db.execute("INSERT INTO mailbox_entry(mid,mailbox,sent) VALUES (%s,'guest@example.test',false)", (b,))
    row, = PostgresMailbox(db, "guest@example.test").messages()
    assert not {"order_customers", "ordered"} & set(row)


def test_works(db, quote):
    """이어진 업무가 하나라도 있으면 등록 완료다. 원본, 추가 자료, 수주를 가리지 않고 취소한 업무도 센다. 연결을 빼면 미등록으로 돌아온다."""
    a, b, c, d = (letter(db, title) for title in "ABCD")
    desk, (save, shown) = client("mail"), person("a", "mail")
    second = app.create_quote(db, b, 2)
    with db.transaction():
        order = app.create_order(db, new_order(model("보드"), mails=[b, c]))
    quotes, (number,) = dict(db.execute("SELECT id,number FROM quote").fetchall()), db.execute("SELECT number FROM sales_order").fetchone()
    first, other = {"id": 1, "name": "테스트 전자"}, {"id": 2, "name": "다른 고객"}

    def work(kind, wid, original=False):
        return {"kind": kind, "id": wid, "number": number if kind == "order" else quotes[wid], "original": original,
                "customer": other if (kind, wid) == ("quote", second) else first}

    def known():
        return {row["title"]: row["works"] for row in desk.get("/messages/staff/overview").json["messages"]}

    def version():
        """이어진 업무 전체의 표시값. 목록과 조회에 같은 값을 싣는다."""
        value, = {desk.get("/messages/staff/" + section).json["works_version"] for section in ("overview", "search?box=mail", "search?box=mail&q=없는말")}
        return value

    def waiting():
        """'미등록'으로 저장해 둔 필터로 찾은 메일."""
        address = shown()[0]["address"].replace("mail?", "box=mail&")
        return "".join(sorted(title for mid, title in db.execute("SELECT id,title FROM mail") if mid in desk.get("/messages/staff/search?" + address).json["ids"]))

    assert save("add", target="mail", name="접수 전", conditions={"direction": "received", "registered": False})[0] == 204
    # 원본은 접수만 해도, 품목을 넘겨 견적의 메일에 함께 든 뒤에도 하나다.
    expected = {"견적 요청": [work("quote", quote, True)], "A": [], "B": [work("quote", second, True), work("order", order)], "C": [work("order", order)], "D": []}
    assert (known(), waiting(), find(db, registered=True)) == (expected, "AD", "BC견적 요청")
    app.estimates.draft_from_items(db, quote, record=app.record)
    assert db.execute("SELECT mid FROM quote_mail").fetchall() == [(1,)] and known() == expected
    # 기존 견적 둘에 추가 자료로 이은 메일. 고객사도 그 견적의 이름으로 찾는다.
    before = version()
    db.execute("INSERT INTO quote_mail(quote_id,mid) VALUES (%s,%s),(%s,%s)", (second, a, quote, a))
    after = version()
    assert before != after == version()
    expected["A"] = [work("quote", quote), work("quote", second)]
    assert (known(), waiting(), find(db, words="다른 고객"), find(db, words="테스트 다른")) == (expected, "D", "AB", "AB")
    set_canceled(db, {"quote": second, "canceled": True, "reason": "중복"})
    PostgresMailbox(db, "staff").detail(d)
    tags.change_mail_tag(db, dict(action="add", mail=d, tag=tags.add_tag(db, {"name": "확인", "description": ""})))
    db.execute("UPDATE mail SET reply_to=%s WHERE id=%s", (d, letter(db, "답", sent=True)))
    # 연결이 그대로면 취소나 태그, 새 메일이 있어도 표시값은 같다.
    assert (known(), waiting(), version()) == ({**expected, "답": []}, "D", after)
    db.execute("DELETE FROM quote_mail WHERE mid=%s", (a,))
    assert version() == before
    app.link_mail(db, {**current_link(db, order, c), "action": "remove"})
    assert (known()["A"], known()["C"], waiting()) == ([], [], "ACD")
    # 가상 고객의 목록과 /data에는 없다.
    db.execute("INSERT INTO mailbox_entry(mid,mailbox,sent) VALUES (%s,'guest@example.test',false)", (b,))
    rows = PostgresMailbox(db, "guest@example.test").messages() + desk.get("/data").json
    assert len(rows) == 6 and not any("works" in row for row in rows)


def test_period(db, quote):
    """받은 메일은 수신 시각, 보낸 메일은 발신 시각으로 본다. 시작은 들고 끝은 들지 않는다. 시각을 모르는 메일은 빠지고 수로 알린다."""
    second = timedelta(seconds=1)
    for title, moment in (("a", datetime(2026, 12, 21, 17, tzinfo=KST) - second), ("b", datetime(2026, 12, 21, 17, tzinfo=KST)),
                          ("c", datetime(2026, 12, 22, tzinfo=KST) - second), ("d", datetime(2026, 12, 22, tzinfo=KST)),
                          ("e", datetime(2026, 12, 22, 17, tzinfo=KST) - second), ("f", datetime(2026, 12, 22, 17, tzinfo=KST)),
                          ("g", datetime(2026, 12, 23, tzinfo=KST) - second), ("h", datetime(2026, 12, 23, tzinfo=KST))):
        letter(db, title, received_at=moment, sent_at=moment - timedelta(days=9))
        letter(db, title.upper(), sent=True, sent_at=moment, received_at=None)
    for zone in ("Asia/Seoul", "America/New_York"):
        db.execute(f"SET TIME ZONE '{zone}'")
        for direction, change in (("received", str), ("sent", str.upper)):
            expected = (({"kind": "today"}, "defg"), ({"kind": "report"}, "bcde"), ({"kind": "report", "day": "2026-12-22"}, "bcde"), ({"kind": "report", "day": "2026-12-21"}, "a"), ({"kind": "report", "day": "2026-12-23"}, "fgh"), ({"from": "2026-12-21", "to": "2026-12-21"}, "abc"), ({"from": "2026-12-21", "to": "2026-12-22"}, "abcdefg"))
            assert [find(db, direction=direction, period=period) for period, _ in expected] == [change(titles) for _, titles in expected]
    found = search(db, {"direction": "received", "period": {"kind": "report"}}, addresses=[], now=NOW)
    assert (found["period"], found["undated"]) == ({"from": "2026-12-21T17:00:00+09:00", "to": "2026-12-22T17:00:00+09:00"}, 1)
    assert found["counts"] == {"미등록": 4, "등록 완료": 0}
    for conditions, undated in (({}, 0), ({"period": {"kind": "today"}, "registered": False}, 0), ({"period": {"kind": "today"}, "words": "제어"}, 1)):
        assert search(db, {"direction": "received", **conditions}, addresses=[], now=NOW)["undated"] == undated


def test_receipt(db, quote):
    """우리 주소가 참조에만 있을 때만 참조다. 가져온 계정이 주소면 그것도 우리 주소이고, 나머지는 모두 직접 받은 것이다."""
    letter(db, "A", recipients=["Sales@Example.test"], cc=["other@example.test"])
    letter(db, "B", recipients=["other@example.test"], cc=["SALES@example.test"])
    letter(db, "C", recipients=[OURS], cc=[OURS])
    letter(db, "D", recipients=["other@example.test"])
    letter(db, "E", recipients=["other@example.test"], cc=["Team@example.test"], account="team@example.test")
    letter(db, "F", recipients=["team@example.test"], cc=[OURS], account="team@example.test")
    assert (find(db, receipt="cc"), find(db, receipt="direct")) == ("BE", "ACDF견적 요청")


def test_replied(db):
    """직원 메일함에 원문과 이어진 보낸 메일이 하나라도 있으면 회신한 것이다. 조회 기간 뒤에 보낸 답장도 센다."""
    ids = {title: letter(db, title) for title in "ABCDE"}
    for title, parent, sent in (("답1", "A", True), ("답2", "B", True), ("답3", "C", False), ("답4", "A", True)):
        answer = letter(db, title, sent=sent, sent_at=NOW + timedelta(days=30), received_at=NOW + timedelta(days=30))
        db.execute("UPDATE mail SET reply_to=%s WHERE id=%s", (ids[parent], answer))
        if title == "답2":
            db.execute("DELETE FROM mailbox_entry WHERE mid=%s", (answer,))
    # 보내 달라고만 한 답장은 아직 회신이 아니다.
    enqueue(db, "staff", draft("d@example.test", files=[]), ids["D"], source="sample", account="staff-1", sender_address=OURS)
    today = {"kind": "today"}
    assert (find(db, replied=True, period=today), find(db, replied=False, period=today)) == ("A", "BCDE")


@pytest.mark.parametrize("moment,day,since", [
    ("2026-12-22T09:00+09:00", "2026-12-22", "2026-12-21"),
    ("2026-12-22T23:59+09:00", "2026-12-22", "2026-12-21"),  # 마감이 지나도 그날이다.
    ("2026-12-21T15:00+00:00", "2026-12-22", "2026-12-21"),  # 한국 시간으로는 다음 날이다.
    ("2026-12-21T09:00+09:00", "2026-12-21", "2026-12-18"),  # 금요일 마감부터 월요일까지
    ("2026-12-19T09:00+09:00", "2026-12-21", "2026-12-18"),  # 토요일에는 다음 근무일
    ("2026-02-16T09:00+09:00", "2026-02-19", "2026-02-13"),  # 설
    ("2026-09-28T09:00+09:00", "2026-09-28", "2026-09-23"),  # 추석
    ("2026-08-17T09:00+09:00", "2026-08-18", "2026-08-14"),  # 대체공휴일
    ("2027-01-01T09:00+09:00", "2027-01-04", "2026-12-31"),
])
def test_report_day(moment, day, since):
    found = workdays.report_day(datetime.fromisoformat(moment))
    assert found.isoformat() == day
    assert [end.isoformat() for end in workdays.report_range(found)] == [f"{since}T17:00:00+09:00", f"{day}T17:00:00+09:00"]


def test_chosen_report_day():
    """고른 보고일의 구간은 조회하는 때와 상관없이 같고, 이어지는 근무일의 구간은 표가 있는 두 해 내내 겹치지도 비지도 않는다."""
    chosen = {"kind": "report", "day": "2026-12-28"}
    for moment in (NOW, NOW + timedelta(days=400)):
        assert [end.isoformat() for end in period_range(chosen, moment)] == ["2026-12-24T17:00:00+09:00", "2026-12-28T17:00:00+09:00"]
    days = [date(2026, 1, 5) + timedelta(days=n) for n in range(726)]
    reports = [workdays.report_range(day) for day in days if workdays.is_workday(day)]
    assert days[-1] == date(2027, 12, 31) and len(reports) > 480
    assert all(before[1] == after[0] for before, after in zip(reports, reports[1:]))
    # 쉬는 날은 다음 근무일을 알리며 거절한다. 그대로 셈하면 다음 근무일의 보고와 겹친다.
    for day, following in (("2026-12-25(금)", "2026-12-28(월)"), ("2026-02-14(토)", "2026-02-19(목)"), ("2027-05-03(월)", "2027-05-04(화)")):
        with pytest.raises(workdays.NoReport) as refused:
            period_range({"kind": "report", "day": day[:10]}, NOW)
        assert str(refused.value) == f"쉬는 날은 보고일로 고를 수 없습니다: {day}. 다음 근무일은 {following}입니다."
        assert refused.value.next.isoformat() == following[:10]
    # 회사의 달력이 있으면 그것으로 본다.
    assert period_range({"kind": "report", "day": "2026-12-25"}, NOW, lambda day: True)[0].day == 24


def test_unknown_workdays():
    """공휴일을 모르는 해의 평일이 구간에 들면 셈하지 않고 알린다. 넘긴 함수가 있으면 표를 보지 않는다."""
    for moment in ("2028-01-01T09:00+09:00", "2028-03-02T09:00+09:00"):
        with pytest.raises(Invalid, match="2028년의 공휴일을 몰라"):
            workdays.report_day(datetime.fromisoformat(moment))
    for day, year in ((date(2026, 1, 2), 2025), (date(2028, 3, 2), 2028), (date(2028, 1, 1), 2028)):
        with pytest.raises(workdays.NoReport, match=f"{year}년") as refused:
            workdays.report_range(day)
        assert refused.value.next is None
    assert workdays.report_day(datetime(2028, 1, 1, tzinfo=timezone.utc), lambda day: day.day == 9) == date(2028, 1, 9)
    with pytest.raises(Invalid, match="근무일을 찾지 못해"):
        workdays.report_day(NOW, lambda day: False)


def test_address():
    """주소의 글은 저장할 수 있는 구조로 바뀐다. 읽을 수 없는 것은 빼지 않고 거절한다."""
    assert read_conditions(from_address({
        "box": "mail", "q": "도면 ", "state": "등록 완료", "tags": "4,1,4", "without": "3", "from": "2026-12-01", "to": "2026-12-28", "receipt": "cc", "replied": "no"}.items())) == {
        "direction": "received", "words": "도면 ", "registered": True, "tags": {"all": [1, 4], "exclude": [3]},
        "period": {"from": "2026-12-01", "to": "2026-12-28"}, "receipt": "cc", "replied": False}
    for query, expected in (({"tags": "1,4", "match": "any"}, {"tags": {"any": [1, 4]}}), ({"untagged": "1"}, {"tags": {"none": True}}),
                            ({"period": "report"}, {"period": {"kind": "report"}}), ({"day": "2026-12-28", "period": "report"}, {"period": {"kind": "report", "day": "2026-12-28"}}),
                            ({"q": " "}, {}), ({"state": "미등록"}, {"registered": False})):
        assert read_conditions(from_address({"box": "sent", **query}.items())) == {"direction": "sent", **expected}
    for query in ({"box": "both"}, {"color": "red"}, {"state": "대기"}, {"state": ""}, {"tags": ""}, {"tags": "1,"}, {"tags": "긴급"}, {"tags": "１"}, {"tags": "9" * 19}, {"match": "any"},
                  {"tags": "1", "match": "all"}, {"untagged": "0"}, {"untagged": "1", "tags": "1"}, {"tags": "1", "without": "1"}, {"period": "week"}, {"period": "today", "from": "2026-12-01"},
                  {"day": "2026-12-28"}, {"period": "today", "day": "2026-12-28"}, {"period": "report", "day": "2026-12-28", "from": "2026-12-01", "to": "2026-12-28"},
                  {"day": "2026-12-28", "from": "2026-12-01", "to": "2026-12-28"}, {"period": "report", "day": "2026-02-29"}, {"period": "report", "day": ""},
                  {"from": "2026-12-01"}, {"to": "2026-12-01"}, {"from": "2026-12-02", "to": "2026-12-01"}, {"from": "2026-02-29", "to": "2026-03-01"}, {"from": "0202-12-01", "to": "2026-12-01"},
                  {"from": "20261201", "to": "2026-12-01"}, {"receipt": "bcc"}, {"replied": "true"}, {"q": "가\0나"}, {"box": "sent", "receipt": "cc"}, {"box": "sent", "replied": "yes"}):
        with pytest.raises(Invalid):
            read_conditions(from_address({"box": "mail", **query}.items()))
    # 저장한 조건과 견줄 수 있게 언제나 같은 차례로 정리한다.
    assert list(read_conditions({"direction": "sent", "period": {"day": "2026-12-28", "kind": "report"}})["period"]) == ["kind", "day"]
    with pytest.raises(Invalid, match="두 번"):
        from_address([("q", "가"), ("q", "나")])


@pytest.mark.parametrize("wrong", [
    None, [], {}, {"words": "가"}, {"direction": "all"}, {"direction": ["sent"]}, {"color": "red"}, {"words": None}, {"words": 1}, {"words": "\ud800"}, {"registered": 1}, {"registered": "미등록"},
    {"tags": {}}, {"tags": [1]}, {"tags": {"all": []}}, {"tags": {"all": [True]}}, {"tags": {"all": ["1"]}}, {"tags": {"all": [1], "any": [2]}}, {"tags": {"any": [1], "exclude": [1]}},
    {"tags": {"none": False}}, {"tags": {"none": True, "exclude": [1]}}, {"tags": {"some": [1]}}, {"period": {}}, {"period": "today"}, {"period": {"kind": "week"}}, {"period": {"kind": "today", "to": "2026-12-01"}},
    {"period": {"kind": "report", "day": None}}, {"period": {"kind": ["report"], "day": "2026-12-28"}}, {"period": {"day": "2026-12-28"}},
    {"period": {"from": "2026-12-01", "to": None}}, {"receipt": None}, {"replied": None}], ids=repr)
def test_unreadable(wrong):
    """저장한 구조도 같은 규칙으로 거절한다."""
    with pytest.raises(Invalid):
        read_conditions({"direction": "received", **wrong} if wrong and "direction" not in wrong and "words" not in wrong else wrong)


def test_route(db, quote, monkeypatch):
    """조회만 되는 직원도 쓴다. 잘못된 조건은 까닭과 함께 400이고, 가상 고객의 메일은 나오지 않으며 가상 고객에게는 이 주소가 없다."""
    monkeypatch.setenv("MAIL_DEMO", "1")
    user = app.create_app().test_client()
    assert user.post("/messages/a@example.test", json=draft(cc="b@example.test")).json == 2
    assert user.post("/messages/staff", json=draft("a@example.test", reply_to=2)).json == 3
    monkeypatch.setattr(workdays, "now", lambda: NOW)
    ask = lambda query, who=client(): (lambda answer: (answer.status_code, answer.json))(who.get("/messages/staff/search?" + query))  # noqa: E731
    assert ask("box=mail&replied=yes&receipt=direct") == (200, {"ids": [2], "counts": {"미등록": 1, "등록 완료": 0}, "period": None, "undated": 0,
                                                               "conditions": {"direction": "received", "receipt": "direct", "replied": True}, "works_version": works_version(db)})
    assert (ask("box=mail")[1]["ids"], ask("box=sent")[1]["ids"]) == ([2, 1], [3])
    assert ask("box=mail&period=report")[1]["period"] == {"from": "2026-12-21T17:00:00+09:00", "to": "2026-12-22T17:00:00+09:00"}
    # 기간만 셈하지 못한 때는 고칠 길을 함께 알린다.
    assert ask("box=sent&period=report&day=2026-12-25") == (400, {
        "message": "쉬는 날은 보고일로 고를 수 없습니다: 2026-12-25(금). 다음 근무일은 2026-12-28(월)입니다.", "period": {"next": "2026-12-28"}})
    assert ask("box=mail&period=report&day=2028-03-02") == (400, {
        "message": "2028년의 공휴일을 몰라 보고 업무일을 셈할 수 없습니다. 기간을 직접 지정해 주세요.", "period": {}})
    assert ask("box=mail&color=red") == (400, {"message": "알 수 없는 조회 조건입니다: color"})
    assert ask("q=%EA%B0%80") == (400, {"message": "메일함 조건을 읽을 수 없습니다."})
    assert ask("box=mail&tags=7") == (400, {"message": "없는 태그가 들어 있습니다."})
    assert ask("box=mail&q=%00")[0] == 400
    assert user.get("/messages/a@example.test/search?box=mail").status_code == 404


def test_one_moment(db, quote, monkeypatch):
    """조회한 뒤 표시값을 셈하기 전에 연결이 바뀌어도 둘은 같은 때의 것이다. 어긋나면 화면이 옛 결과를 최신으로 안다."""
    a = letter(db, "A")
    app.estimates.draft_from_items(db, quote, record=app.record)

    def changed(module, address, statement):
        """표시값을 셈하기 직전에 다른 연결에서 statement를 저장한 응답. 표시값은 저장하기 전의 것이어야 한다."""
        def late(connection):
            db.execute(statement, (quote, a))
            return works_version(connection)
        before = works_version(db)
        with monkeypatch.context() as patched:
            patched.setattr(module, "works_version", late)
            answer = client().get(address).json
        assert answer["works_version"] == before != works_version(db)
        return answer

    link, remove = "INSERT INTO quote_mail(quote_id,mid) VALUES (%s,%s)", "DELETE FROM quote_mail WHERE quote_id=%s AND mid=%s"
    found = "/messages/staff/search?box=mail&state=등록 완료"
    assert [changed(routes, found, statement)["ids"] for statement in (link, remove)] == [[1], [a, 1]]
    linked = [{row["mid"] for row in changed(desk, "/products", statement)["mails"]} for statement in (link, remove)]
    assert [a in mids for mids in linked] == [False, True]


def test_our_addresses(db, monkeypatch):
    """사내 주소는 발신 주소, 메일을 가져온 계정 가운데 주소인 것, 가상 직원 주소다. 도메인은 앱을 띄우는 쪽이 넘긴 것뿐이다."""
    letter(db, "A", account="Team@example.test")
    letter(db, "B", account="staff-1")
    monkeypatch.setenv("MAIL_MODE", "external")
    for key, value in dict(MAIL_SOURCE="sample", MAIL_ACCOUNT="staff-1", MAIL_FROM="Sales@example.test").items():
        monkeypatch.setenv(key, value)
    ask = lambda **more: app.create_app(**more).test_client().get("/messages/staff/overview").json["our"]  # noqa: E731
    addresses = ["desk@example.test", "sales@example.test", "team@example.test"]
    assert ask() == {"addresses": addresses, "domains": []}
    assert ask(mail_domains=["Example.test", "example.test", "a-b.example.kr"]) == {"addresses": addresses, "domains": ["a-b.example.kr", "example.test"]}
    for wrong in ("example.test", ["@example.test"], ["example"], [None], ["example.test/"], None):
        with pytest.raises(app.StartupError, match="도메인"):
            app.create_app(mail_domains=wrong)


def test_given_workdays(db, quote, caplog):
    """앱을 띄우는 쪽이 넘긴 달력만 쓴다. 그 함수가 고장 나거나 근무일인지 답하지 않으면 짐작하지 않고 멈춘다."""
    ask = lambda workday: app.create_app(workday=workday).test_client().get("/messages/staff/search?box=mail&period=report")  # noqa: E731
    assert ask(lambda day: True).json["period"]["to"][:10] == workdays.now().date().isoformat()
    for broken in (lambda day: 1 / 0, lambda day: None):
        answer = ask(broken)
        assert (answer.status_code, answer.json) == (503, {"message": "근무일을 확인할 수 없습니다. 관리자에게 알려 주세요."})
    assert "근무일을 알려 주지 못했습니다" in caplog.text
    assert ask(lambda day: False).status_code == 400
    with pytest.raises(app.StartupError, match="근무일"):
        app.create_app(workday="월~금")
