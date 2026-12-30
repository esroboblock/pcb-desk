"""사양서에 넣었지만 아직 저장하지 않은 수주 대기 모델. 다른 화면에서 고르지 못하게 잠시만 기록한다."""
import re

SCREEN = re.compile(r"[A-Za-z0-9-]{8,64}")
# 화면은 1분마다 다시 알린다. 브라우저가 꺼지면 이 시간이 지난 뒤에 저절로 풀린다.
LASTS = "interval '5 minutes'"


def read_screen(value):
    if not isinstance(value, str) or not SCREEN.fullmatch(value):
        raise ValueError
    return value


def lock(db):
    """저장과 쥐기를 한 번에 하나씩 처리한다. 저장은 수주를 잠근 뒤에 부르고, 쥐기는 이 뒤에 아무것도 기다리지 않는다."""
    db.execute("LOCK TABLE order_model_hold IN SHARE ROW EXCLUSIVE MODE")


def hold(db, data, actor):
    """이 화면이 쓰는 모델 전체를 받아 빠진 것은 풀고, 쥐지 못한 모델과 쥔 사람을 돌려준다. 이미 쥔 것은 시간을 늘린다."""
    screen, models = read_screen(data["screen"]), data["models"]
    if not isinstance(models, list) or any(type(mid) is not int for mid in models):
        raise ValueError
    lock(db)
    db.execute("""DELETE FROM order_model_hold WHERE until<=clock_timestamp()
                  OR screen=%s AND actor_id=%s AND NOT model_id=ANY(%s::bigint[])""", (screen, actor.actor_id, models))
    # 지우는 중인 모델은 기다리지 않고 건너뛴다. 지우지 못했으면 다음에 알릴 때 쥔다.
    held = {row[0] for row in db.execute(f"""
        INSERT INTO order_model_hold(model_id,screen,actor_id,holder,until)
        SELECT id,%s,%s,%s,clock_timestamp()+{LASTS} FROM (
            SELECT id FROM order_model WHERE id=ANY(%s::bigint[]) AND NOT EXISTS (SELECT FROM spec_claim WHERE model_id=order_model.id) AND status='대기' AND analysis<>'분석' ORDER BY id FOR KEY SHARE SKIP LOCKED) m
        ON CONFLICT(model_id) DO UPDATE SET until=excluded.until
        WHERE (order_model_hold.screen,order_model_hold.actor_id)=(excluded.screen,excluded.actor_id)
        RETURNING model_id""", (screen, actor.actor_id, actor.display_name, models))}
    holders = others(db, models, screen, actor)
    return {"lost": [{"model": mid, "holder": holders.get(mid)} for mid in models if mid not in held]}


def others(db, models, screen, actor):
    """다른 화면이 쥐고 있는 모델과 쥔 사람의 이름."""
    return dict(db.execute("""SELECT model_id,holder FROM order_model_hold WHERE model_id=ANY(%s::bigint[]) AND until>clock_timestamp()
                              AND (screen,actor_id) IS DISTINCT FROM (%s,%s)""", (list(models), screen, actor and actor.actor_id)).fetchall())


def release(db, models, screen, actor):
    """저장한 모델과 이 화면이 쥔 것을 모두 푼다."""
    db.execute("DELETE FROM order_model_hold WHERE model_id=ANY(%s::bigint[]) OR screen=%s AND actor_id=%s",
               (list(models), screen, actor and actor.actor_id))


def current(db):
    """지금 쓰고 있는 모델마다 쥔 사람의 이름."""
    return db.execute("SELECT model_id AS model,holder FROM order_model_hold WHERE until>clock_timestamp() ORDER BY model_id").fetchall()
