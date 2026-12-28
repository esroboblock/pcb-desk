"""사양서에 넣고 있는 수주 모델은 다른 화면에서 넣지 못한다. 저절로 풀리는 시간과 푸는 사람, 겹친 요청."""
import json
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen

import pytest

import app
import identity
from test_spec_sheet import body, models, states  # noqa: F401
from test_transactions import post

pytestmark = pytest.mark.integration
MINE, YOURS = "screen-mine", "screen-yours"


def desk(name="김담당"):
    actor = identity.Actor(name, name, identity.ALL_PERMISSIONS)
    return app.create_app(user_provider=lambda: actor).test_client()


def hold(user, screen, *models):  # noqa: F811
    """쥐지 못한 모델과 쥔 사람."""
    answer = user.post("/spec-holds", json={"screen": screen, "models": list(models)})
    assert answer.status_code == 200
    return {row["model"]: row["holder"] for row in answer.json["lost"]}


def held(db):
    return db.execute("SELECT model_id,screen,holder FROM order_model_hold ORDER BY model_id").fetchall()


def test_hold_and_save(db, models):  # noqa: F811
    """먼저 넣은 화면만 저장한다. 저장하거나 빼면 바로 풀리고 이력에는 남지 않는다."""
    a, b, c, d = models
    me, you = desk("김담당"), desk("이담당")
    assert hold(me, MINE, a, b) == {} and hold(you, YOURS, b, c) == {b: "김담당"}
    assert me.get("/products").json["holds"] == [{"model": a, "holder": "김담당"}, {"model": b, "holder": "김담당"}, {"model": c, "holder": "이담당"}]
    # 화면을 거치지 않았거나 화면의 값이 없는 요청도 막는다. 같은 사람의 다른 화면도 다른 화면이다.
    for user, more in ((you, {"screen": YOURS}), (you, {}), (you, {"screen": MINE}), (me, {"screen": "screen-other"}), (me, {})):
        answer = user.post("/specs", json=body(db, b, **more))
        assert answer.status_code == 409 and "‘나’ 모델은 다른 사양서에 넣는 중입니다. (사용 중 · 김담당)" in answer.json["message"]
    assert states(db) == [("대기", None)] * 4
    assert me.post("/specs", json=body(db, a, screen=MINE)).status_code == 201
    # 저장하면 이 화면이 쥔 것을 모두 푼다.
    assert held(db) == [(c, YOURS, "이담당")] and hold(you, YOURS, a, b, c) == {a: None}
    assert hold(you, YOURS, c) == {} and held(db) == [(c, YOURS, "이담당")]
    assert db.execute("SELECT DISTINCT area FROM business_history ORDER BY 1").fetchall() == [("orders",), ("specifications",)]
    # 있던 사양서에 더할 때도 같다. 쥐지 않은 모델은 전처럼 저장된다.
    assert me.post("/specs", json=body(db, a, c, sheet=1, version=1, screen=MINE)).status_code == 409
    assert me.post("/specs", json=body(db, a, d, sheet=1, version=1, screen=MINE)).status_code == 204


def test_who_can_release(db, models):  # noqa: F811
    """남의 화면 값을 알아도 풀거나 이어 쥐지 못한다. 틀린 요청과 권한이 없는 사람은 거절한다."""
    me, you = desk("김담당"), desk("이담당")
    hold(me, MINE, *models[:2])
    assert hold(you, MINE) == {} and hold(you, MINE, models[0]) == {models[0]: "김담당"}
    assert [row[0] for row in held(db)] == models[:2]
    for wrong in ({}, {"screen": MINE}, {"screen": "a b c d e f", "models": []}, {"screen": 12345678, "models": []},
                  {"screen": MINE, "models": ["1"]}, {"screen": MINE, "models": [2 ** 70]}):
        assert me.post("/spec-holds", json=wrong).status_code == 400, wrong
    viewer = identity.Actor("보는 사람", "보는 사람", identity.ALL_PERMISSIONS - {"specifications"})
    assert app.create_app(user_provider=lambda: viewer).test_client().post("/spec-holds", json={"screen": MINE, "models": []}).status_code == 403
    assert hold(me, MINE) == {} and held(db) == []


def test_after_the_time(db, models):  # noqa: F811
    """브라우저가 꺼져 남은 것은 시간이 지나면 풀린다. 다시 켠 화면은 그사이 넘어간 것만 알게 된다."""
    me, you = desk("김담당"), desk("이담당")
    hold(me, MINE, *models[:3])
    left = db.execute("SELECT min(until)-now(),max(until)-now() FROM order_model_hold").fetchone()
    assert all(240 < span.total_seconds() <= 300 for span in left)
    db.execute("UPDATE order_model_hold SET until=now()-interval '1 second'")
    assert me.get("/products").json["holds"] == []
    assert you.post("/specs", json=body(db, models[2], screen=YOURS)).status_code == 201
    assert hold(you, YOURS, models[0]) == {}
    # 시간이 지났어도 아무도 쓰지 않으면 그대로 저장되고, 그사이 다른 사람이 쓰면 알린다.
    assert me.post("/specs", json=body(db, *models[:2], screen=MINE)).status_code == 409
    assert me.post("/specs", json=body(db, models[1], screen=MINE)).status_code == 201
    assert hold(me, MINE, models[0], models[2]) == {models[0]: "이담당", models[2]: None}


def test_orders_are_not_blocked(db, models):  # noqa: F811
    """쥔 모델도 수주에서 수량과 납기를 고치고 취소하고 삭제할 수 있다."""
    me, you = desk("김담당"), desk("이담당")
    hold(me, MINE, *models)
    order = next(o for o in you.get("/products").json["orders"] if o["id"] == 1)
    rows = db.execute("SELECT id,product_id,spec FROM order_model WHERE order_id=1 ORDER BY id").fetchall()
    data = {"order": 1, "version": order["version"], "models": [
        {"id": mid, "product": pid, "type": "신규", "spec": spec, "quantity": 7, "due_date": "2027-03-03", "changed": False} for mid, pid, spec in rows]}
    assert you.post("/order-models", json=data).status_code == 204
    version, = db.execute("SELECT version FROM sales_order WHERE id=1").fetchone()
    assert you.post("/order-status", json={"model": models[0], "status": "취소", "reason": "중복", "version": version}).status_code == 204
    assert hold(me, MINE, *models) == {models[0]: None}
    assert app.delete_record(db, "orders", 2, 1)[0] == 200
    assert hold(me, MINE, *models[1:]) == {models[3]: None}


def test_at_the_same_time(db, models, web):  # noqa: F811
    """함께 골라도 한 화면만 쥔다. 쥐기와 저장, 수주 삭제가 겹쳐도 서로 기다리다 멈추지 않는다."""
    def take(screen, wanted):
        request = Request(web + "/spec-holds", data=json.dumps({"screen": screen, "models": wanted}).encode())
        with urlopen(request, timeout=10) as answer:
            return [row["model"] for row in json.load(answer)["lost"]]

    screens = [f"screen-{n:02}" for n in range(6)]
    with ThreadPoolExecutor(8) as pool:
        for turn in range(5):
            lost = list(pool.map(lambda n: take(screens[n], models[::-1] if n % 2 else models), range(6)))
            for mid in models:
                assert sum(mid not in missed for missed in lost) == 1
            list(pool.map(lambda screen: take(screen, []), screens))
        assert held(db) == []
        saves = [pool.submit(post, web + "/specs", body(db, mid, screen=screen)) for mid, screen in zip(models[:3], screens)]
        beats = [pool.submit(take, screen, models[:3]) for screen in screens[3:] * 2]
        gone = pool.submit(lambda: urlopen(Request(web + "/records/orders/2", method="DELETE", headers={"X-Item-Count": "1"}), timeout=10).status)
        done = [save.result() for save in saves]
        assert all(code in (201, 409) for code in done) and gone.result() in (200, 204)
        [beat.result() for beat in beats]
    assert db.execute("SELECT count(*) FROM order_model WHERE status='투입'").fetchone()[0] == done.count(201)
