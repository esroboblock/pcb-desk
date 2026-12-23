# Common foundation Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** 업무 코드를 옮기지 않고 공통 기반과 선택 실행을 제공한다.
**Architecture:** app.py의 공개 factory와 업무 blueprint를 유지한다. backend는 앱 조립·HTTP 응답·JSON 변환만 담당한다. frontend/app.js가 기존 classic script의 상태를 연결하고 공통 ES Modules가 통신과 화면 전환을 담당한다.
**Tech Stack:** Flask, PostgreSQL 18, Vanilla JavaScript, native ES Modules, pytest, Playwright/Chromium.
**Spec:** GitHub #63, #64 (최신 본문 및 댓글 확인); 후속 #65~#71.

## Global Constraints

- 업무 이전·규칙 변경·스키마 변경·새 의존성·빈 업무 모듈 생성 금지.
- create_app(base_path="/", ...), 사용자/후보 제공자, WSGI, 메일 import 경로 보존.
- 루트와 /next/, 독립 실행 및 Docker 지원. 기존 정적 파일 허용 범위를 유지.
- 격리된 테스트 DB와 합성 자료만 사용. 머지·배포·운영 DB·설정 변경 금지.

## Review Focus

- classic script와 ES Modules의 실행 순서: 초기 요청과 핸들러가 한 번만 실행.
- guest와 직원 화면의 공통 통신: 상대 경로와 오류의 status 보존.
- 정적 파일 요청: 새 디렉터리만 공개하고 Python·상위 경로 차단.
- 화면을 반복 방문한 후 저장과 미저장 입력 보호 유지.
- 기존 pytest node ID 보존 및 명시 실행 검사 누락 방지.

### Task 1: 기준선과 계획

**Files:** docs/foundation-baseline.md, docs/superpowers/plans/2026-12-23-common-foundation.md
**Interfaces:** 기존 API/함수/스크립트와 수집 목록을 다음 작업의 계약으로 제공.
- [x] 최신 이슈·지침·README와 앱/화면/메일/DB/테스트 구조 조사.
- [x] 기본 350개 및 별도 14개 수집 목록 기록. 격리 PostgreSQL 18에서 변경 전 전체·별도 검사 실행.
- [x] 공개 경로와 호출 관계 및 실행 파일 목록 기록.

### Task 2: 공통 기반

**Files:** backend/__init__.py, backend/common/{__init__,responses,serialization}.py, frontend/app.js, frontend/common/{api,navigation}.js, frontend/common/common.css, app.py, index.html, mail.js, Dockerfile, .dockerignore, test_foundation.py
**Interfaces:** backend.create_application(config, *, base_path, blueprints, user_provider=None); 기존 app.py 응답 함수 재수출. api.js reason(response,fallback), requestJSON(url,options,fallback); navigation.js startNavigation({load,unsaved,shownHash}).
- [x] 새 정적 파일 제공·접근 제한과 반복 초기화/화면 전환을 확인하는 테스트를 작성하고 실패 확인.
- [x] 기존 응답과 JSON 구현을 이동하고 앱 조립 factory를 연결. 업무/사용자/트랜잭션 로직 유지.
- [x] 공통 CSS를 기존 cascade 위치에 두고 app.js로 초기 load 및 navigation 소유권 이전. classic 전역은 명시된 어댑터에서만 연결.
- [x] Docker 복사 및 ignore 범위 수정. 루트·하위 경로와 기존 WSGI/브라우저 검증.

### Task 3: 분류·문서·인수

**Files:** pytest.ini, 기존 테스트 파일의 pytestmark, docs/module-development.md, docs/foundation-validation.md, README.md
**Interfaces:** common/module/integration/browser/contract pytest 마커. 기본 파일 수집 패턴 유지.
- [x] 각 파일에 명시적 마커를 부여하고 별도 파일도 분류. 수집 목록의 누락·중복 비교.
- [x] 9개 업무 이름·공개 함수·트랜잭션·ES Modules·이전 규칙 문서화.
- [x] 전체·각 마커·별도 검사, Playwright 루트/하위 경로, 독립·WSGI·Docker 실행 검증.
- [x] 별도 리뷰어에게 전체 diff/설계/검증 근거의 독립 리뷰 요청. 지적을 수정하고 관련 회귀 재실행.
- [x] 검증 결과와 미검증 범위를 기록하고 커밋·push·draft PR 생성.

최초 실행 완료: draft PR #72. 초기 독립 리뷰는 핵심 22개를 별도 재실행했다. 전체/선택/실행 결과는 docs/foundation-validation.md에 기록했다.

## 후속 리뷰 보완 계획

- [x] 새/중첩 blueprint의 사용자 식별·권한·이력·캐시와 미등록 경로 회귀 검사 작성, 수정 전 실패 확인.
- [x] 등록된 업무에 공통 앱 정책을 적용하고 기존 삭제 오류의 캐시 예외 유지.
- [x] common 의존 방향 문구 수정 및 실제 임시 DB 이력/롤백 검사 추가.
- [x] 전체/마커/별도 검사·Docker를 재검증하고 독립 리뷰 후 PR #72 갱신.
