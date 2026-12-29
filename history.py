"""호출자가 소유한 업무 트랜잭션에 행위 한 건을 추가한다."""
import logging

import psycopg
from flask import has_request_context

import identity


AREAS = {
    "customer": "customers", "product": "products", "kit": "products",
    "quote": "quotes", "estimate": "estimates", "sales_order": "orders",
    "mail": "mail", "mail_dispatch": "mail", "tag": "mail",
    "spec_sheet": "specifications", "process_place": "processes",
}


class WriteError(RuntimeError):
    """웹 요청의 업무 입력 오류와 구분할 이력 저장 장애."""


def record(db, kind, target, action, *, related=None, attempt=None, actor=None):
    if actor is None:
        # 요청 밖에서 직접 호출하는 독립 메일함도 같은 기본 사용자를 쓴다.
        actor = identity.current_user() if has_request_context() else identity.DEFAULT_USER
    try:
        db.execute("""
            INSERT INTO business_history(area,target_kind,target_id,action,related_id,attempt,
                                         actor_kind,actor_id,display_name)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (AREAS[kind], "quote" if kind == "estimate" else kind, str(target), action, related, attempt,
              actor.kind, actor.actor_id, actor.display_name))
    except psycopg.Error as error:
        # DB 예외 상세에는 실패한 행의 사용자 정보가 포함될 수 있다.
        logging.getLogger(__name__).error("업무 이력 저장 실패 kind=%s action=%s sqlstate=%s",
                                          kind, action, error.sqlstate)
        if has_request_context():
            raise WriteError from error
        raise
