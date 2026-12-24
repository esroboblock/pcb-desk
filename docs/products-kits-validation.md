# 제품·KIT 모듈 검증 기록

기준선은 최신 main `ca99e8e` (#73 반영), 구현 브랜치는 `codex/66-products-kits`다.
Python 3.13, 신규 PostgreSQL 18 테스트 컨테이너, UUID 임시 스키마, Playwright와
Chromium 156을 사용했다. 합성 자료만 사용했으며 실제 메일 서비스와 운영 자료에는
접속하지 않았다. 테스트 컨테이너 외의 DB나 실행 설정은 변경하지 않았다.

## 수집 및 실행

| 검사 | 변경 전 | 변경 후 |
|---|---:|---:|
| 기본 수집 | 390 | 414 |
| 별도 명시 수집 | 14 | 14 |
| 기본 전체 실행 | 390 passed (103.66s) | 414 passed (168.25s) |

기존 기본 node ID 누락 0, 신규 24, 중복 0. 별도 항목은 변경/누락/중복 0이다.
기존 테스트 파일 이동과 node ID 변경은 없으므로 별도 대응표가 필요하지 않다.
변경 전 390개는 docs/testing/products-kits-baseline.txt에 기록했다.
새 18개 서비스/통합 검사는 module과 integration, 새 6개 화면 검사는 browser다
(최초 4개와 독립 리뷰 후 초점 복귀 2개).
기존 테스트 삭제/조건 완화/수집 패턴 변경이 없다. 기존 자산 허용/차단 검사에 새 파일을 추가했다.

```sh
python -m pytest --collect-only -q
python -m pytest --collect-only -q browser_sync.py browser_permissions.py check_gunicorn.py
python -m pytest -q -m module
python -m pytest -q -m integration
python -m pytest -q -m browser
python -m pytest -q -m contract
python -m pytest -q
python -m pytest -q browser_sync.py browser_permissions.py check_gunicorn.py
```

| 선택/관련 실행 | 결과 |
|---|---|
| 기본 전체 `python -m pytest -q` | 414 passed (168.25s) |
| 별도 `browser_sync.py browser_permissions.py check_gunicorn.py` | 14 passed (44.05s) |
| module | 134 passed (38.28s) |
| integration | 83 passed (20.47s) |
| browser (독립 리뷰 수정 후 최종) | 38 passed (68.02s) |
| contract | 144 passed (27.32s) |
| test_products_kits_modules + 기존 제품/조합/KIT/수주/삭제/권한/이력/트랜잭션 | 최초 분리 93 passed (22.47s) |
| test_products_kits_modules + test_combo (조합 정리까지 위임 후) | 22 passed (3.85s) |
| test_products_kits_browser + test_product_dialog + test_customers_browser + test_foundation_browser + test_foundation | 62 passed (44.52s) |
| test_products_kits_browser (모든 신규 진입 경로 포함) | 4 passed (5.96s) |
| test_foundation (추가 정적 경계 포함) | 28 passed (1.49s) |

서비스 검사 RED는 새 모듈 부재로 6 failed, 최초 화면 RED는 기존 배열에 공개 get이
없어 2 failed였다. 구현 후 모두 통과했다. 추가 HTTP 이력 검사의 최초 실패 10개는
기존 오류 JSON 키를 error로 가정한 검사 오류였고 실제 계약인 message로 수정했다.
업무 구현의 오류 응답을 바꾸지 않았다. 프론트 이전 중 classic findItem adapter의
위임명과 plainText 주입 누락을 코드 대조로 수정하고 관련/전체 브라우저 검사를 실행했다.

## 업무·실패·동시성 근거

| #66 인수 항목/상세 요구 | 자동화/실행 근거 |
|---|---|
| 제품 등록·수정·복사·재조회, 고객사/사양/특이사항 보존 | test_products, test_products_kits_modules의 public roundtrip, test_product_dialog 및 새 editor_entrypoints |
| 빈 제품·KIT/조합과 기존 통합 조회 | empty_public_lists, 기존 test_catalog, 고객사/기반 브라우저 및 API 계약 |
| 단일/혼합 KIT, 구성 순서·행열·치수·제품 크기 입력 순서 | test_products, test_kit_flow, public roundtrip, 새 KIT 브라우저 |
| 기존 조합 등록·치수·해제/삭제 후 정리 | test_combo 전체, kits.release_incomplete_combos, 기존 test_copy_combo |
| 잘못된 구성/수량/치수/고객사 관계/없는 제품 | 기존 제품·조합·KIT 검사 및 kit_replacement_failure(reference/grid) |
| 복합 생성/교체 중 실패 후 전체 자료 보존 | product_and_default_kit_share_transaction, kit_replacement_failure, 기존 test_failed_writes_roll_back/주문 실패 검사 |
| 동시 수정 충돌 및 중복 이력 없음 | combo_concurrent_conflict_preserves_single_history, 기존 test_transactions/test_history/test_order 및 Gunicorn 명시 검사 |
| 기존 잠금/트랜잭션/권한·이력 유지 | 양경로 5개 신규 Blueprint 경로별 권한 403·이력 INSERT 실패 500·전체 스냅샷 보존·재시도 단일 이력/작성자 검사, 기존 history/permissions/identity |
| 참조 제품/KIT 삭제 제한 및 이력 롤백 | 공개 deletion roundtrip, test_deletion/test_history, 기존 고객사/제품/KIT 참조 그래프 검사 |
| 단일 제품 편집창/초안·취소·복귀 | 기존 test_product_dialog + 새 양경로 editor_entrypoints_and_returns와 고객사 브라우저 |
| 실패 후 KIT 편집 구성/치수 유지, 배치도·재조회 일치 | 양경로 products_kits_modules_and_rejected_edit: 409 거부→입력값 유지→저장→SVG 라벨 및 kits.get 크기 일치, 2회 반복 |
| 연결 고객사/요청/견적/수주/관련 검색/샘플 | test_customers(_browser), test_product_dialog, test_related, test_order, test_demo, test_new_estimate/estimate, browser_mail CLI |
| 기존 독립 실행/외부 사용자/WSGI/접두사/정적 자산 | contract, test_foundation, 별도 browser_permissions/check_gunicorn, Docker 양경로 및 browser_mail 양경로 |

제품 사양/KIT 테이블은 종전부터 version 기반 거절이 없다. 임의의 낙관 잠금 정책을
추가하지 않았다. 기존 요청/수주/견적의 잠금·version 검사와 조합 충돌 결과를 보존했다.
배치도는 원래 수량 순 예시 표시이며 칸보다 큰 제품은 축소/회전해 보여 준다.
화면에 없는 물리적 충돌 검증이나 새로운 조합 제한을 도입하지 않았다.

## 공개 경로와 Python 호환성

기준 app 소스와 현재 factory를 별도로 생성해 URL/메서드 집합을 대조했다.
루트 36개와 /next/ 37개 규칙이 각각 완전히 동일했다. 내부 Blueprint endpoint 이름은
문서에 기록한 5개 POST만 변경하며 기존 Location과 외부 주소는 보존한다.
조사 대상 기존 Python 공개 함수 17개의 inspect.signature도 모두 동일했다
(product_specs/name/note, insert_product/create_product/write_product_fields,
save_size/save_kit/kit_size/save_combo/kit_snapshot/parts, product_row/model_edits,
estimate_product/deletion_info/delete_record). 서비스 구현에 app/Flask 역참조가 없고
products → kits import나 common → 업무 import를 추가하지 않았다.

## 브라우저와 입력 보존

Playwright는 완료된 응답, 표시된 DOM, location.hash와 shownHash 일치를 기다린다.
임의 sleep을 추가하지 않았다. 새 검사는 /와 /next/ 각각에서 다음을 확인한다.

- 제품/KIT 공개 조회, KIT 구성 편집 실패 409 시 입력 유지, 저장 후 데이터와 SVG 치수 일치.
- 반복 KIT 편집·재실행과 4회 클릭에 정확한 POST 4회, 재import 시 추가 초기화/조회 없음.
- 재조회 후 제품 이름 및 공개 get이 최신 값, 페이지 JS 오류 없음.
- 제품 목록 신규 창/취소, 고객사 상세의 고객사 고정 등록 및 저장 후 제품 상세 복귀.
- 요청 신규/복사/수정, 저장 충돌 409 후 입력 유지·재시도 후 DB 특이사항과 호출 표 갱신.
- 수주 기존 모델 보기/복사/신규 창과 취소 후 복귀, 취소된 요청의 읽기 전용 창.

기존 전체 브라우저는 제품 값/사양·구분/조합/복사, 서버 실패 후 초안/선택 보존,
미저장 이동 거부·허용, 고객사 연결, 견적·수주·메일 편집과 관련 선택을 유지한다.
기반 브라우저는 7개 메뉴 반복 이동, 최초 및 전환별 overview/products 단일 조회,
저장 POST 단일 실행, module 재import, 콘솔/정적 파일 오류를 양경로에서 계속 검사한다.

## Docker·독립 CLI

```sh
docker build -t pcb-desk:issue66-review .
# 아래 실행은 새 테스트 DB의 각각 별도 UUID 스키마에서 수행했다.
python browser_mail.py / 18881
python browser_mail.py /next/ 18882
docker run --rm --network host -e DATABASE_URL='<격리 테스트 DSN>' pcb-desk:issue66-review python -m alembic upgrade head
docker run --network host -e DATABASE_URL='<격리 테스트 DSN>' -e MAIL_MODE=off pcb-desk:issue66-review python app.py --host 127.0.0.1 --port 18866
docker run --network host -e DATABASE_URL='<별도 격리 테스트 DSN>' -e MAIL_MODE=off pcb-desk:issue66-review python app.py --host 127.0.0.1 --port 18867 --base-path /next/
```

빌드 exit 0, 테스트 DB 마이그레이션 exit 0, browser_mail CLI 두 경로 PASS/exit 0.
컨테이너 nobody 사용자로 양경로 실행했다. HTML, 통합 products와 모든 신규 JS/CSS
200/no-store, Python·미등록 KIT editor·상위 경로 404를 확인했다. Chromium에서 7개
메뉴 각 2회 전환, 제품 실제 등록/저장 후 상세·기본 KIT 배치도 재조회·새로고침,
JS 오류 없음이 양경로 PASS다. 실행 컨테이너와 CLI 스키마는 검증 후 제거했다.
Dockerfile의 재귀 COPY/.dockerignore는 변경하지 않아도 새 모듈을 포함한다.

## 독립 리뷰

구현·검증 후 별도 리뷰어가 `ca99e8e..647da3c`의 전체 구현/계획/문서를 대조했다.
제품/KIT 책임, 원래 SQL·잠금·저장 순서, 권한/이력 callback, Blueprint 공통 정책,
단일 상태/지연 초기화, 기존 공개 import/API 및 정적 경계를 확인했다.

독립 실행:

```sh
python -m pytest -q test_products_kits_modules.py test_products_kits_browser.py test_products.py test_combo.py test_kit_flow.py test_deletion.py test_permissions.py test_history.py test_transactions.py test_customers_browser.py test_foundation.py test_identity.py test_base_path.py test_wsgi.py
```

**145 passed (33.90s)**. 리뷰 당시 전체 412개/별도 14개/Docker/CLI는 기존 로그를 검토했고
독립 재실행하지는 않았다. 판단을 유보한 별도 행동은 없었다.

| 우선순위 | 발견 | 수정과 검증 |
|---|---|---|
| P2 | products.findItem의 닫기 처리가 수주 `#orderForm` 수량 DOM을 직접 조회 | screen.onClose 공개 callback으로 전환. order.js가 자기 수량/찾기 버튼 초점을 처리하고 quoteScreen이 요청 버튼 초점을 처리 |

새 양경로 `test_product_selection_returns_via_public_callback`으로 소비자 callback
호출과 요청/수주 초점 복귀를 검사했다. 수정 전 **2 failed (61.86s)** → 수정 후
**2 passed (1.88s)**. 제품 모듈의 수주 DOM 직접 접근을 제거했으며 다른 기능 회귀는
발견하지 못했다. 수정 후 `test_order.py test_related.py test_products_kits_modules.py`는
**60 passed (16.89s)**, browser 선택 실행은 **38 passed (68.02s)**였다.
Docker를 재빌드하고 양경로 실행/실제 저장·배치도 및 browser_mail CLI 양경로를
재실행하여 모두 PASS를 확인했다. 전체/별도 최종 결과는 위 수집/실행 표에 기록한다.

## 미검증 범위와 잔여 위험

실제 메일 서비스·운영 자료·운영 DB 적용, 배포와 저장소 설정 변경은 수행하지 않는다.
모든 사양 값/권한 조합/브라우저의 전수 조합은 아니며 위 흐름과 기존 회귀를 검증했다.
원래 없는 제품/KIT version 정책, 물리적 배치 충돌 거절, 제품 관리 상세의 제품명 편집
등을 신규 기능으로 추가하거나 검증하지 않았다. 제품 상세는 기존 사양 편집 폼을 유지한다.
공개 조회 결과는 읽기 전용 계약이며 classic 어댑터/요청·견적·수주 조립은 #67~#71의
이전 대상이다. #67은 products.openEditor/find/requestPanel과 kits.comboCells/bindCombos,
서버 제품 변경/조합 공개 함수 및 호출자 트랜잭션을 그대로 사용해 착수할 수 있다.
