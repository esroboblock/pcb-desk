"""요청 사용자와 자동 작업이 공유하는 주체 정보."""
from dataclasses import dataclass

from flask import current_app, request


ALL_PERMISSIONS = frozenset({"customers", "products", "quotes", "estimates", "orders", "mail", "specifications", "processes"})


def check_identity(actor_id, display_name, kind):
    if not all(isinstance(s, str) and s.strip() == s and s.isprintable() and s for s in (actor_id, display_name)):
        raise ValueError("고유 ID와 표시 이름을 확인하세요.")
    if kind == "user" and not actor_id.startswith("system:"):
        return
    if kind == "system" and actor_id.startswith("system:") and actor_id.removeprefix("system:").strip():
        return
    raise ValueError("주체 유형과 ID를 확인하세요.")


@dataclass(frozen=True)
class Actor:
    actor_id: str
    display_name: str
    permissions: frozenset[str]
    kind: str = "user"

    def __post_init__(self):
        check_identity(self.actor_id, self.display_name, self.kind)
        if not isinstance(self.permissions, (set, frozenset)):
            raise ValueError("권한 집합이 필요합니다.")
        permissions = frozenset(self.permissions)
        if not permissions <= ALL_PERMISSIONS:
            raise ValueError("알 수 없는 업무 권한입니다.")
        object.__setattr__(self, "permissions", permissions)


@dataclass(frozen=True)
class Candidate:
    user_id: str
    display_name: str

    def __post_init__(self):
        check_identity(self.user_id, self.display_name, "user")
        if self.user_id == DEFAULT_USER.actor_id:
            raise ValueError("독립 실행 전용 ID입니다.")


DEFAULT_USER = Actor("standalone", "기본 사용자", ALL_PERMISSIONS)
MAIL_COLLECTOR = Actor("system:mail-collector", "메일 수집기", frozenset(), "system")
MAIL_SENDER = Actor("system:mail-sender", "메일 발송기", frozenset(), "system")
MAIL_CLASSIFIER = Actor("system:mail-classifier", "메일 분류기", frozenset(), "system")


def current_user() -> Actor:
    return request.desk_user


class CandidateError(RuntimeError):
    pass


def assignee_candidates() -> list[Candidate]:
    user = current_user()
    provider = current_app.config["CANDIDATE_PROVIDER"]
    if provider is None:
        return []
    try:
        candidates = provider(user)
        if isinstance(candidates, list) and all(isinstance(c, Candidate) for c in candidates):
            return candidates
    except Exception:
        pass
    raise CandidateError("담당자 후보를 조회할 수 없습니다.")
