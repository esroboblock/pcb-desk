"""호출자가 소유한 업무 트랜잭션에 행위 한 건을 추가한다."""
from flask import has_request_context

import identity


AREAS = {
    "customer": "customers", "product": "products", "kit": "products",
    "quote": "quotes", "estimate": "estimates", "sales_order": "orders",
    "mail": "mail", "mail_dispatch": "mail",
}


def record(db, kind, target, action, *, related=None, attempt=None, actor=None):
    if actor is None:
        # 요청 밖에서 직접 호출하는 독립 메일함도 같은 기본 사용자를 쓴다.
        actor = identity.current_user() if has_request_context() else identity.DEFAULT_USER
    db.execute("""
        INSERT INTO business_history(area,target_kind,target_id,action,related_id,attempt,
                                     actor_kind,actor_id,display_name)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (AREAS[kind], kind, str(target), action, related, attempt,
          actor.kind, actor.actor_id, actor.display_name))
