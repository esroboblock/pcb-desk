# Customers Module Implementation Plan

> **For agentic workers:** Execute the tasks in order in this session; use an independent reviewer after implementation and verification. User authorizes planning through draft PR without an intermediate approval gate.

**Goal:** #65의 기존 고객사 기능을 서버·화면·검사와 함께 분리하고 후속 업무의 실제 사례를 남긴다.

**Architecture:** 통합 HTTP 진입점과 공통 기반은 유지한다. customers 서비스는 전달받은 DB 연결에서 조회·생성·삭제 판단을 수행하고, 화면 모듈은 단일 고객사 배열과 공개 표시·선택 인터페이스를 소유한다. 미이전 화면의 호출은 기존 조립 지점에서 연결한다.

**Tech Stack:** Flask, psycopg, PostgreSQL 18, native ES Modules, pytest, Playwright/Chromium.

**Spec:** GitHub #63, #65, docs/module-development.md. 선행 #64/#72는 main a7ebdea에 반영됨. #63~#71 및 #72 댓글 없음.

## Global Constraints

- 기존 HTTP 경로·메서드·응답·권한·이력·트랜잭션·화면 동작 유지.
- 스키마·업무 규칙·디자인·프레임워크 변경 및 신규 관리 기능 제외.
- 격리 테스트 DB/합성 자료만 사용. 머지·배포·운영 DB 적용·저장소 설정 변경 금지.
- 전용 경로/스타일/복잡한 조회 책임이 없으면 routes.py/style.css/queries.py를 만들지 않는다.

## Review Focus

- sender_company_id와 customer_id가 같을 때 메일 중복 없이 한 번 집계.
- 전체 재조회 후 목록·상세·선택이 새 고객사명을 사용.
- 삭제 실패와 이력 실패 시 동일 트랜잭션 롤백, 권한 거부 시 변경 없음.
- 검색어·미저장 입력 및 반복 화면 이동의 이벤트 단일 실행 유지.
- / 및 /next/에서 직접 상세 진입·새로고침·자산 허용 목록·Docker 포함 확인.

### Task 1: 기준선과 백엔드 분리

**Files:** backend/customers/{__init__,service}.py, app.py, samples.py, test_customers.py.
**Interfaces:** list_customers(db) -> dict list; get_customer(db,id,lock=False) -> dict/None; find_customer(db,name) -> id/None; create_customer(db,name), find_or_create_customer(db,name) -> id; deletion_info(db,id,lock=False); delete_customer(db,id,count,record=callback).

- [x] 기본/명시 수집과 기존 전체 실행 결과를 기록한다.
- [x] 새 서비스의 빈 목록·정렬·ID/이름·한글/특수문자·삭제/롤백 검사를 먼저 실행해 미구현 실패를 확인한다.
- [x] 고객사 SQL/샘플 생성/삭제 판단을 서비스로 이전한다. 공통 API·권한/이력 adapter와 업무 JOIN은 유지한다.
- [x] 고객사 및 관련 권한·이력·삭제 검사를 실행한다. Expected: 전부 통과.

### Task 2: 고객사 화면 및 소비 인터페이스

**Files:** frontend/customers/view.js, frontend/app.js, index.html, order.js, app.py, test_customers_browser.py.
**Interfaces:** createCustomersView(dependencies) -> replace/get/search/options/link/render. 조립만 replace를 호출하며 다른 업무는 조회/표시 인터페이스를 사용한다. 필요한 데이터/렌더러/동작을 주입한다.

- [x] 기존 화면 동작의 브라우저 검사와 모듈 공개 인터페이스 검사를 작성한다. 새 자산이 없는 실패와 기존 동작 기준을 확인한다.
- [x] 화면·고객사 배열·링크·선택 옵션을 이전한다. 다른 업무의 조회를 공개 함수로 교체하고 기존 고객사 구현을 제거한다.
- [x] 반복 이동·검색·연결 건수·선택·새로고침·최신 자료·콘솔/자산 오류 검사를 양경로에서 실행한다. Expected: 전부 통과.

### Task 3: 사례 문서·전체 검증·독립 리뷰·PR

**Files:** docs/module-development.md, docs/customers-module.md, docs/customers-validation.md.

- [x] 전수 조사 분류와 임시 adapter의 이유·소비 업무·제거 단계·최종 인터페이스를 기록한다.
- [x] 수집 node ID 대조, 전체/관련/명시/CLI 브라우저 검사, WSGI/외부 사용자, 독립 실행, Docker 양경로를 실행한다. Expected: 기존 항목 누락 0, 통과 또는 정확한 미검증 사유.
- [x] 독립 리뷰어가 전체 diff와 #63/#65/개발 지침을 검토한다. P1/P2/P3 발견 사항 수정 후 관련 검사를 재실행한다.
- [x] 검증 근거와 잔여 위험을 문서/PR에 기록하고 커밋·push·draft PR 생성. Expected: 지정 제목, Closes #65, Refs #63, 머지 없음.

## Pre-flight

Task 1 catalog 고객사 JSON은 Task 2 replace 입력과 동일한 id/name 구조를 유지한다.
Task 2 get은 숫자 ID의 조회이며 기존 문자열 변환은 호출자가 유지한다.
Task 3은 1/2의 결과를 검증하고, 없는 기능의 인수 항목은 신규 구현 대신 범위 부재를 기록한다.

## Execution record

기준선 380/380, 변경 후 390/390 통과. 기존 node ID 누락/중복 0. 관련 150/150,
별도 14/14, CLI 및 Docker 양경로 통과. 상세 명령/근거는 docs/customers-validation.md.
정렬 기대값은 DB 로케일에 따라 원래 ORDER BY name과 비교하도록 수정했으며 운영 SQL은 유지했다.

Final review: 독립 리뷰 P2 테스트 화면 이동 동기화 1건을 두 번 재현 후 수정.
동일 관련 구성 69 passed (20.99s). 제품 코드 P1/P2/P3 회귀 및 미해결 지적 없음.
최종 전체 재검증: 390 passed in 115.38s (0:01:55). 지적 수정 완료 후 PR을 생성한다.

Draft PR: https://github.com/esroboblock/pcb-desk/pull/73
머지·배포·운영 DB 적용·저장소 설정 변경 없이 완료했다.
