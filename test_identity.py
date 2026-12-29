from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from flask import request

from app import StartupError, create_app
from identity import (
    Actor, Candidate, CandidateError, DEFAULT_USER, MAIL_CLASSIFIER, MAIL_COLLECTOR, MAIL_SENDER, assignee_candidates, current_user,
)


pytestmark = [pytest.mark.common, pytest.mark.contract]


reader = Actor("a", "가상 독자", set())
editor = Actor("b", "가상 작성자", {"orders", "mail"})


def test_standalone(db):
    with create_app().test_client() as client:
        assert client.get("/").status_code == 200
        assert current_user() == Actor("standalone", "기본 사용자", {
            "customers", "products", "quotes", "estimates", "orders", "mail", "specifications", "processes",
        })
        assert assignee_candidates() == []
    with pytest.raises(RuntimeError):
        current_user()


def test_request_snapshot(db):
    permissions = {"orders"}
    users = iter([reader, Actor("a", "다른 이름", permissions), None, editor])
    app = create_app("/next/", user_provider=lambda: next(users))
    permissions.clear()
    with app.test_client() as client:
        assert client.get("/next").status_code == 308
        assert client.get("/products").status_code == 404
        assert client.get("/next/products?user=b", headers={"X-Permissions": "mail"}).status_code == 200
        first = current_user()
        assert first is reader
        assert current_user() is first
        assert client.get("/next/data").status_code == 200
        assert current_user() == Actor("a", "다른 이름", {"orders"})
        assert isinstance(current_user().permissions, frozenset)
        assert client.get("/next/").status_code == 401
        with pytest.raises(AttributeError):
            current_user()
        assert client.get("/next/").status_code == 200
        assert current_user() is editor


def test_concurrent_users(db):
    barrier = Barrier(2)
    users = {"a": reader, "b": editor}
    app = create_app(user_provider=lambda: users[request.environ["test.user"]])

    @app.before_request
    def overlap():
        barrier.wait(timeout=5)
        assert current_user() is users[request.environ["test.user"]]

    def fetch(key):
        with app.test_client() as client:
            assert client.get("/products", environ_overrides={"test.user": key}).status_code == 200
            return current_user()

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(fetch, users)) == [reader, editor]


@pytest.mark.parametrize("options", [
    {"user_provider": None}, {"user_provider": False}, {"candidate_provider": lambda user: []},
    {"user_provider": lambda: reader, "candidate_provider": None},
])
def test_invalid_configuration(options):
    with pytest.raises(StartupError):
        create_app(**options)


def broken(*args):
    raise RuntimeError("외부 오류 상세")


@pytest.mark.parametrize("provider,status", [
    (lambda: None, 401), (broken, 503), (lambda: {}, 503), (lambda: MAIL_SENDER, 503),
    (lambda: DEFAULT_USER, 503), (lambda: Actor("standalone", "외부", set()), 503),
    (lambda: Actor("", "이름", set()), 503), (lambda: Actor(1, "이름", set()), 503),
    (lambda: Actor("a", " ", set()), 503), (lambda: Actor("a", "이름", None), 503),
    (lambda: Actor("a", "이름", "mail"), 503), (lambda: Actor("a", "이름", {"unknown"}), 503),
])
def test_denied(db, quote, provider, status):
    client = create_app(user_provider=provider).test_client()
    for path in ("/", "/data", "/messages/staff", "/messages/staff/1/1/view"):
        assert client.get(path).status_code == status
    response = client.post("/estimates", json={"quote": quote, "user": "b", "permissions": ["estimates"]})
    assert response.status_code == status
    assert "외부 오류 상세" not in response.json["message"]
    assert db.execute("SELECT count(*) FROM estimate").fetchone() == (0,)
    assert client.delete("/records/products/1").status_code == status


def test_candidates(db):
    choices = [Candidate("a", "가상 독자"), Candidate("b", "가상 작성자")]
    results = iter([choices, [], None, [reader]])

    def candidates(user):
        assert user is reader
        return next(results)

    with create_app(user_provider=lambda: reader, candidate_provider=candidates).test_client() as client:
        assert client.get("/").status_code == 200
        assert assignee_candidates() == choices
        assert assignee_candidates() == []
        for _ in range(3):  # None, 잘못된 항목, 제공 함수 예외
            with pytest.raises(CandidateError):
                assignee_candidates()
        assert current_user() is reader


def test_system_actors():
    assert reader.kind == "user"
    assert MAIL_COLLECTOR.kind == MAIL_SENDER.kind == MAIL_CLASSIFIER.kind == "system"
    assert MAIL_COLLECTOR.actor_id == "system:mail-collector"
    assert MAIL_SENDER.actor_id == "system:mail-sender"
    assert MAIL_CLASSIFIER.actor_id == "system:mail-classifier"
    with pytest.raises(ValueError):
        Actor(MAIL_COLLECTOR.actor_id, "이름", set())
    with pytest.raises(ValueError):
        Candidate("standalone", "외부")
    with pytest.raises(ValueError):
        Candidate(MAIL_SENDER.actor_id, "이름")
    with pytest.raises(ValueError):
        Actor("b", "작업", set(), "system")
