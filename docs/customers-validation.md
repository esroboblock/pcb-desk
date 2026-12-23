# 고객사 모듈 검증 기록

기준: main `a7ebdea` (선행 #72). Python 3.13, PostgreSQL 18,
Playwright/Chromium 156을 사용했다. 새 테스트 전용 PostgreSQL 컨테이너와 UUID 임시
스키마에서 합성 자료만 사용했으며 운영 DB/실제 메일 서비스에 접속하지 않았다.
테스트 DB의 비ASCII 정렬은 DB 로케일을 따르므로 원래 ORDER BY name 결과와 대조했다.

## 수집 및 전체 회귀

| 검사 | 변경 전 | 변경 후 |
|---|---:|---:|
| 기본 수집 | 380 | 390 |
| 전체 실행 | 380 passed (95.52s) | 390 passed (115.38s) |
| 별도 수집 | 14 | 14 |
| 별도 실행 | 14 passed (37.20s) | 14 passed (38.18s) |

기본 기존 node ID 누락 0, 중복 0, 신규 10개. 별도 항목 누락/추가/중복 모두 0.
pytest 기본 수집 패턴, 기존 마커, 기존 테스트 본문과 임시 스키마 격리를 보존했다.
새 자산을 기존 test_foundation의 허용/차단 검사에 추가했다.

```sh
python -m pytest --collect-only -q
python -m pytest --collect-only -q browser_sync.py browser_permissions.py check_gunicorn.py
python -m pytest -q
python -m pytest -q browser_sync.py browser_permissions.py check_gunicorn.py
python -m pytest -q test_customers.py test_customers_browser.py test_foundation.py
python -m pytest -q test_customers.py test_deletion.py test_permissions.py test_history.py test_transactions.py test_order.py test_related.py test_foundation.py test_identity.py test_base_path.py test_wsgi.py
```

선행 38개 관련 검사는 38 passed (7.02s). 이후 단건/정렬 자료와 제품 선택 연결 검사를
보강한 최초 전체 실행은 390 passed (116.20s), 리뷰 수정 후 최종 전체 실행은 표의 390 passed다. 마지막 관련 명령은 150 passed (28.13s)였다.

## 새 업무 검사와 변경 전후 비교

- 요청 문맥 없이 빈 목록, 한 건/여러 건, DB 정렬, ID/정확한 이름, 없는 고객사,
  한글/특수문자, 호출자 row_factory 독립성, 샘플 생성 재사용을 검사했다.
- 생성 실패 시 바깥 트랜잭션 롤백, 연결 없음/연결 존재/항목 수 충돌/없는 고객사 삭제를 검사했다.
- HTTP 양경로에서 통합 customers JSON/캐시, 권한 거부, 삭제 이력의 외부 사용자,
  이력 저장 실패 500과 삭제 롤백, 정상 삭제/404를 확인했다.
- 기존 test_deletion/test_order/test_related/test_history/test_permissions/test_transactions는
  제품/KIT/견적요청/견적서/수주/메일 참조, 복합 변경 실패·동시성·이력을 계속 검사한다.
- 새 모듈 작성 전 서비스 검사는 4 failed/2 passed였다. 미구현 서비스 import 실패이며
  기존 HTTP 동작 검사 2개는 통과했다. 화면 검사는 기존 표시/집계는 진행했으며
  공개 인터페이스 부재와 미접수 메일 대신 접수 메일을 사용한 검사 구성 때문에 4 failed였다.
- 중간 실패는 DB 로케일을 가정한 정렬 기대값, 이미 접수한 메일의 선택창 기대,
  여러 링크에 대한 strict selector, 수주 고객사 선택 후 미저장 확인창을 수락하지 않은
  검사 구성 문제였다. 원래 업무 동작을 바꾸지 않고 검사 자료/selector/동작 순서를 수정했다.
- 변경 전 전체 380개는 통과했고, 최종 전체에서 기존 실패 및 이번 변경의 회귀는 없었다.

## Playwright/Chromium

새 test_customers_browser는 /와 /next/에서 다음을 확인한다.
빈 고객사 메뉴/직접 경로/없는 ID 목록 복귀, 목록 검색과 상세의 검색어 복원,
연결 메일/견적요청/제품 건수와 빈 안내, 특수문자 이스케이프, 제품 등록의 고객사 고정 선택,
메일 관련 링크·거래 고객사 선택과 수주 이동/선택 표시, 제품 화면의 고객사 링크 왕복,
직접 상세 경로와 새로고침, 재조회 후 get/search/options/상세의 최신 이름을 검사했다.
발신 회사와 거래 고객사가 같은 메일은 한 번, 다른 경우는 각 회사에서 한 번 표시된다.
초기 overview/products 각 1회, entry 재import의 추가 요청 없음, 콘솔/정적 자산/요청 오류 없음도 확인했다.

기존 test_foundation_browser는 반복 7개 메뉴 이동, 전환당 overview/products 각 1회,
저장 POST 단일 실행, 실제 DB 저장, 미저장 이동 거부·허용을 양경로에서 계속 검사한다.
기존 제품 대화상자 전체 브라우저 검사도 최종 전체 실행에 포함된다.

별도 browser_mail.py CLI는 각 경로별 새 UUID 스키마에 마이그레이션과 samples.insert를
적용하고 실행 후 스키마를 삭제했다. 두 경로 모두 PASS/exit 0.

```sh
python browser_mail.py / 18781
python browser_mail.py /next/ 18782
```

## 구조·HTTP·실행 호환성

- 서비스의 AST import는 psycopg.rows뿐이다. 실제 서비스 검사는 Flask 요청 문맥 없이 실행했다.
- app → customers 단방향이며 customers → app/common 역방향 의존이 없다. 기존 backend
  조립과 common은 customers를 import하지 않는다. 프론트 view의 module import는 없으며
  app.js가 common/navigation과 customers를 조립한다. 공통 모듈은 고객사를 참조하지 않는다.
- 저장소 참조를 대조해 이전 renderCustomers/고객사 HTML 구현/고객사 샘플 SQL/삭제 SQL
  중복이 없는지 확인했다. index/order 소비자는 get/search/options/link만 호출하고
  고객사 배열을 직접 수정하지 않는다. replace는 readData의 조립 한 곳에서만 호출한다.
- 기준과 현재 app의 URL map(rule/methods/endpoint)을 실제 생성해 대조했고 완전히 동일했다.
- 전체/관련 WSGI·외부 사용자·후보 제공자·독립 실행·하위 경로 검사를 실행했다.
- 스키마/마이그레이션 변경 없음. 실제 외부 메일 대신 합성 공개 함수 계약을 검사했다.

## Docker

```sh
docker build -t pcb-desk:issue65-review .
docker run --rm --network <격리 테스트 네트워크> -e DATABASE_URL='<새 테스트 DB DSN>' pcb-desk:issue65-review python -m alembic upgrade head
docker run --network <격리 테스트 네트워크> -p 127.0.0.1::8765 -e DATABASE_URL='<새 테스트 DB DSN>' -e MAIL_MODE=off pcb-desk:issue65-review python app.py --host 0.0.0.0
docker run --network <격리 테스트 네트워크> -p 127.0.0.1::8765 -e DATABASE_URL='<새 테스트 DB DSN>' -e MAIL_MODE=off pcb-desk:issue65-review python app.py --host 0.0.0.0 --base-path /next/
```

빌드/마이그레이션 exit 0, nobody 사용자 실행. 새 DB에 합성 샘플을 넣고 두 실제
컨테이너에서 HTML, products/overview API, module/import/CSS의 200 및 no-store,
Python 파일·상위 경로·미허용 자산의 404, 고객사 직접 상세/새로고침/없는 ID,
7개 메뉴 2회 전환을 HTTP와 Playwright로 확인했다. 두 경로 모두 PASS이며 콘솔/
정적 파일/요청 오류가 없었다. 기존 Dockerfile의 backend/frontend 재귀 COPY와
.dockerignore의 backend/**/frontend/** 허용이 새 업무 파일을 이미 포함하여 변경이 불필요했다.

## 독립 리뷰

전체 구현·검증 후 별도 리뷰어가 기준 `a7ebdea..8c9712a`의 전체 변경분과
#63/#65/개발 지침, 조사·계획·검증 문서를 독립 대조했다. 잔여 SQL/화면 참조,
권한/이력/트랜잭션, 단일 상태와 갱신, 의존 방향/순환, 정적 파일/Docker 포함,
범위와 임시 연결/후속 사례를 확인했고 제품 코드의 구체적 회귀는 발견하지 못했다.

| 우선순위 | 발견 | 수정/검증 |
|---|---|---|
| P2 | 새 브라우저 테스트가 이전 화면 DOM의 동일 제목을 보고 화면 이동 완료를 오판. 재import 전후에 앞선 overview/products 요청이 도착하여 요청 수 검사가 간헐적으로 실패 | 제품/고객사 각각의 location.hash와 shownHash 일치를 기다린 뒤 요청 수를 기록하도록 강화. 임의 sleep이나 검사 조건 완화 없음 |

리뷰어의 독립 관련 실행은 **68 passed/1 failed**, 고객사 브라우저 별도 재실행은
**3 passed/1 failed**였다. 두 번 모두 같은 경쟁 조건을 재현했다(요청 수 58 != 56).
수정 후 동일 관련 구성은 **69 passed (20.99s)**였다. 최종 전체 재실행은 **390 passed in 115.38s (0:01:55)**였다.
P1/P3 및 미해결 지적은 없다. 리뷰어는 기존 전체/별도/Docker/CLI 통과 로그도 직접
확인했지만 Docker/CLI를 독립 재실행한 것은 아니다. 실제 메일/운영 DB는 허용된
검증 범위 밖이며 판단하지 않았다.

## 미검증 범위와 잔여 위험

실제 메일 서비스·운영 자료·운영 DB 적용은 범위 밖이다. 고객사 신규 등록/수정 UI 및
연락처/납품처 관리가 기존에 없어 신규 기능으로 검증하지 않는다. 모든 UI 조합의
전수 자동화는 아니며 위에 명시한 흐름과 기존 전체 회귀를 실행했다. 별도 14개 및
browser_mail CLI는 종전처럼 명시 실행해야 한다. 미이전 classic adapter는
customers-module의 단계별 제거 계획에 따라 #66~#71에서 정리한다.
