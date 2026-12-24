# Products and KIT Module Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** #66 제품과 KIT의 기존 서버·화면·검사를 업무별로 이전한다.

**Architecture:** kits → products 단방향. 제품+기본 KIT 생성과 요청 잠금은 app의 상위 조립이 맡는다. 서비스는 기존 연결과 명시적 권한/이력 callback을 받아 Flask와 분리한다. frontend/app.js가 생성자를 연결하고 각 view는 자기 데이터만 소유한다.

**Tech Stack:** Python 3.13, Flask, PostgreSQL 18, classic JS + ES Modules, pytest, Playwright Chromium.

**Spec:** https://github.com/esroboblock/pcb-desk/issues/66 (상위 #63 및 사용자 상세 인수 조건).

## Global Constraints

- 기존 API·오류·정렬·권한·이력·잠금·트랜잭션 의미 보존.
- 신규 업무 규칙, 스키마, 마이그레이션, 프레임워크 도입 없음.
- #67~#71 전면 이전 제외. 머지·배포·운영 DB·저장소 설정 변경 금지.
- 합성 자료와 신규 격리 PostgreSQL 18만 사용.

## Review Focus

- KIT 구성 교체 중 FK/이력 실패: 원래 구성·치수·제품 보존.
- 요청 잠금 이후 사양 저장 실패: 제품/품목/조합의 부분 저장 없음.
- 제품 권한 없는 요청/수주 편집: 제품 변경 거부와 기존 개별 ARRAY 편집 허용.
- 재조회 이후 고객사·제품·KIT 참조: 최신 단일 저장소 사용.
- 양경로 반복 이동 및 편집 재실행: 단일 요청과 입력 복원 유지.

### Task 1: Backend ownership

**Files:** backend/products/{__init__,service,routes}.py, backend/kits/{__init__,service,routes}.py, app.py, test_products_kits_modules.py.

**Interfaces:** products.product_specs/name/note, insert_product, write_product_fields, update_specs, save_size, model_edits, list_products, deletion_info/delete_product. kits.parts/kit_snapshot/validate_grid/kit_size/save_kit/save_combo/list_kits/list_combos; create_default_kit composes products.insert_product. app.create_product/save_combo and existing Python names remain compatible wrappers. routes use injected existing save adapter; no app imports.

- [x] Write service isolation/roundtrip/rollback/permission/history regression tests; run and observe missing-module failures.
- [x] Move existing implementations and SQL, preserve shared transaction/lock order and HTTP contracts.
- [x] Run products/KIT/combo/order/deletion/permissions/history/transactions regression; commit.

### Task 2: Frontend ownership

**Files:** frontend/products/{view,editor,style}.js/css, frontend/kits/view.js/style.css, frontend/app.js, index.html, related.js, order.js, search.js, test_products_kits_browser.py, test_foundation.py.

**Interfaces:** createProductsView exposes replace/get/all/table/label/render/openEditor/find; createKitsView exposes replace/all/get/table/name/title/no/summary/diagram/render and combo display/binding. Editor accepts explicit live data getters and existing navigation/draft callbacks. customers uses public live functions. Existing classic consumers use minimal delegating wrappers until #67~#71.

- [x] Add browser tests for module interfaces/latest reload, KIT rejected save input preservation and product editor entry/reopen at / and /next/; observe missing module failures.
- [x] Move single editor and product selection, rendering, KIT display/editor; move product matching and presentation out of shared search/related; connect live getters and register explicit assets.
- [x] Run browser and static/contract tests, ensure no duplicated state or implementation; commit.

### Task 3: Acceptance and independent review

**Files:** docs/products-kits-module.md, docs/products-kits-validation.md, docs/module-development.md, regression tests as needed.

**Interfaces:** preserve all previous node IDs and API contracts; document public services and #67 handoff.

- [x] Compare before/after collection and run module/integration/browser/contract/full plus explicit 14 checks.
- [x] Run browser_mail CLI at both paths, Docker build/run and WSGI checks using isolated synthetic data.
- [x] Complete ownership/function/API/transaction mapping and acceptance evidence.
- [x] Request a separate reviewer to assess full branch and independently run relevant checks; fix findings and rerun affected/full checks.
- [x] Commit, push codex/66-products-kits and create draft PR with Closes #66, Refs #63, evidence and limitations. Attach PR and report SHA. Do not merge.

완료 PR: [#75](https://github.com/esroboblock/pcb-desk/pull/75) (draft).
