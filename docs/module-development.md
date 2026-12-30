# 업무 모듈 개발 지침

화면을 추가하거나 바꿀 때는 [디자인 시스템](design-system.md)에서 화면 유형과 입력 방식을 고르고, 변경 범위에 맞는 검증 항목을 확인한다.

[기준선](foundation-baseline.md)과 [실행 검증](foundation-validation.md)을 함께 참고한다.
고객사 분리의 실제 구조·공개 함수·전수 조사·임시 연결·후속 절차는
[고객사 구현 사례](customers-module.md), 실행 근거는 [검증 기록](customers-validation.md)을 참고한다.

## 구조와 명명

```text
app.py                        # 앱 만들기와 실행, blueprint 조립, 옛 이름
backend/__init__.py           # Flask 앱 조립, blueprint 등록, 공통 HTTP 처리
backend/desk.py               # 여러 업무를 함께 다루는 경로: 통합 조회, 기록 삭제, 화면 파일
backend/common/responses.py   # HTTP 응답
backend/common/serialization.py # JSON 날짜 변환
backend/customers/service.py  # 실제 고객사 조회·샘플 생성·삭제
frontend/customers/view.js    # 실제 고객사 화면·데이터·공개 표시/선택 함수
backend/common/request.py     # 요청의 DB 연결·입력, 변경 권한, 업무 이력, 저장 응답(save)
backend/common/documents.py   # 문서 번호, 예외, 글 검사, 메모 저장, 삭제 순서 (Flask 없음)
backend/common/names.py       # 고객사와 태그, 저장 필터 이름의 정리와 비교 (Flask 없음)
backend/common/workdays.py    # 한국 시간의 오늘, 공휴일과 근무일, 보고 업무일의 구간 (Flask 없음)
backend/products/             # 제품: routes.py, service.py
backend/kits/                 # KIT와 조합: routes.py, service.py
backend/quote_requests/       # 견적요청: routes.py, service.py
backend/estimates/            # 견적서: routes.py, service.py, sheet.py(표의 규칙)
backend/orders/               # 수주와 발주 모델: routes.py, service.py
backend/mail/                 # 메일: routes.py, service.py(삭제, 문서에 잇기), tags.py(태그), search.py(조회 조건). 저장과 수집은 맨 위의 mail_store.py, mail_sync.py, 분류 프로그램이 부르는 함수는 mail_tags.py
backend/specifications/       # 사양서: routes.py, service.py, holds.py(다른 화면이 넣고 있는 모델)
backend/processes/            # 공정: routes.py, service.py
backend/saved_filters/        # 개인 저장 필터: routes.py, service.py. 조건의 확인은 조회하는 업무(지금은 메일)가 맡는다
frontend/app.js               # 자료 읽기, 화면 그리기, 업무 화면의 조립
frontend/records.js           # 기록의 이름과 상세 화면의 삭제 단추, 삭제 창
frontend/common/api.js        # 통신과 오류 메시지
frontend/common/navigation.js # 화면 전환과 미저장 보호, 지금 화면의 주소
frontend/common/page.js       # 권한과 글자 바꾸기
frontend/common/party.js      # 견적과 수주에 적힌 담당자를 보이고 고치는 칸
frontend/common/search.js     # 목록의 찾기와 거르기 (search.css)
frontend/common/finder.js     # 찾기 창
frontend/common/memo.js       # 견적요청과 수주가 함께 쓰는 업무 메모 칸
frontend/common/cancel.js     # 견적요청과 수주가 함께 쓰는 취소 창. 사유를 적거나 본다
frontend/common/common.css    # 공용 스타일
frontend/products/            # 제품 화면: view.js, editor.js, style.css
frontend/kits/                # KIT 화면: view.js, style.css
frontend/quote_requests/      # 제품 분석 화면: view.js(목록과 견적요청), analysis.js(발주의 신규 모델) (전용 CSS 없음)
frontend/estimates/           # 견적서 화면: view.js, sheet.js(표와 계산), style.css
frontend/orders/              # 수주 화면: view.js, style.css
frontend/mail/                # 메일 화면: view.js, linked.js(문서에 이은 메일), list.js(직원의 목록), conditions.js(조건 줄), filters.js(저장 필터), contacts.js(주소의 소속과 연락처), tags.js(태그), guest.js(가상 고객), style.css
frontend/specifications/      # 사양서 화면: view.js, holds.js(넣고 있는 모델을 알리기), ledger.js(엑셀 표에 붙여 넣을 내역), style.css
frontend/processes/           # 공정 화면: view.js, style.css
index.html                    # 골격과 여러 화면이 함께 쓰는 스타일
```

확정된 업무 이름은 양쪽에서 동일하게 쓴다.

| 업무 | 디렉터리 이름 | 이전 단계 |
|---|---|---|
| 고객사 | customers | #65 |
| 메일 | mail | #70 |
| 제품 | products | #66 |
| KIT | kits | #66 |
| 견적요청 | quote_requests | #67 |
| 견적서 | estimates | #68 |
| 수주 | orders | #69 |
| 제조사양 | specifications | #50 |
| 공정 | processes | #50 |

업무를 실제 이전할 때만 디렉터리를 만든다. 기존 HTTP 경로(`/quotes` 등)는
디렉터리 이름 변경과 무관하게 유지한다.

## 서버 책임과 의존

- `backend/<업무>/routes.py`: blueprint, HTTP 입력/출력, 사용자 문맥과 상태 코드.
  app.py의 조립 지점에서 blueprint를 명시적으로 등록한다. 고객사처럼 전용 경로가
  없으면 routes.py/빈 blueprint를 만들지 않고 `backend/desk.py`가 서비스를 호출한다. 등록된 모든 업무
  blueprint(중첩 포함)는 앱 수준의 사용자 식별, 이력 저장 실패 응답 및 200 응답의
  no-store 정책을 공유한다. 업무마다 이 정책을 복사하지 않는다.
  외부 사용자 제공자는 공개 app.create_app이 검증하고 앱 조립 단계에 전달한다.
  내부 create_application의 user_provider=None은 기존 독립 실행 사용자를 뜻한다. 미등록 경로와
  접두사 리다이렉트는 사용자 제공자를 호출하지 않고 기존 HTTP 응답을 유지한다.
  기존 삭제 경로는 오류 응답에도 no-store를 붙이는 별도 정책을 유지한다.
- `service.py`: Flask를 import하지 않는 업무 검증과 SQL. 연결을 인자로 받아
  호출자가 소유한 트랜잭션을 사용한다. 권한과 이력이 빠지지 않도록 이전 시
  사용자/권한 문맥을 명시적으로 전달하고 기존 검사를 함께 이전한다.
- `queries.py`: 복잡하거나 반복되는 조회에만 사용한다. 모든 SQL을 나누지 않는다.
- common은 업무 모듈을 import하지 않는다. 검색과 관련 업무 연결은 등록/주입으로
  연결한다. 업무 간 순환 의존도 금지한다. 지금의 의존 표는 [전체 인수](module-split-acceptance.md)에 있고,
  새 의존은 그 표와 test_architecture를 함께 고친다.

사양서와 공정의 의존은 specifications → processes 한 방향이다. 사양서 서비스는 공정에서 찍은
기록이 있는지와 모델이 잠겼는지를 공정 서비스에 묻고, 공정 서비스는 사양서 행을 읽고 잠그기만
한다. 수주 모델을 투입과 대기로 바꾸는 일은 app.py가 수주 서비스의 공개 함수(lock_models, move_models)를
사양서 서비스에 넘겨 맡긴다. 사양서는 수주를 import하지 않는다. 작지번호의 형식(make_number)도 app.py가 넘긴다.
화면도 같다. 공정 화면은 사양서 모듈을 import하지 않고, 양식을 그리는 함수(paper)를 app.js에서 넘겨받는다.

조회 JOIN은 허용하되 권한과 업무 판단은 담당 서비스가 보장한다. 다른 업무의
변경은 공개 서비스 함수를 호출하며 타 업무 테이블을 우회해 변경하지 않는다.
복합 변경은 바깥 호출자가 연 단일 트랜잭션/연결을 공유한다. 하위 서비스는
독자 커밋이나 새 연결로 부분 저장하지 않는다. 기존 잠금 순서·격리 수준·롤백을
유지한다. database.py, identity.py, history.py와 메일 공개 모듈을 재사용한다.
공통 HTTP 모듈은 업무 예외를 새로 해석하지 않는다.

## 화면과 ES Modules

`frontend/<업무>/view.js`는 화면과 이벤트를 소유하고 필요한 경우에만 `style.css`,
편집·출력 파일을 추가한다. 상대 import와 export를 사용하며 빌드 단계는 없다.
공통 모듈은 업무 배열이나 DOM 내부를 직접 수정하지 않는다. 업무 간 화면 이동과
조회/변경은 명시적 공개 함수 또는 등록한 콜백으로 연결한다.

`frontend/app.js`는 직원 화면의 유일한 진입점이고 가상 고객 화면은 `frontend/mail/guest.js`로
시작한다. classic script는 없다. 앱 초기 load와 hashchange/beforeunload 설치는 navigation이 한 번
담당한다. import를 여러 번 해도 module은 한 번 평가된다.

화면을 잇는 방법은 다음과 같다.

- app.js가 넘기는 load, unsaved, redrawHere 같은 함수는 여러 업무가 함께 쓰는 화면 상태를 다룬다.
  업무 화면은 app.js를 import하지 않고 넘겨받는다.
- `window.onhashchange`는 메일 화면이 다른 탭의 알림을 받았을 때 직접 부르므로 속성으로 둔다.
- 검사는 window에서 자료를 찾지 않는다. conftest의 `desk_value`와 `desk_wait`가 app.js를 import해
  지금 화면의 것을 읽는다.

새로운 전역은 만들지 않는다. 기존 전역 상태는 이전할 때 해당 view 내부로 옮기고
타 화면 DOM이나 내부 배열을 직접 바꾸지 않는다. 핸들러는 화면 수명에 맞춰 설치하고,
기존 입력 복원·미저장 확인·오래된 응답 폐기 로직을 유지한다.

저장의 답은 화면을 떠난 뒤에 올 수 있다. 보내기 전에 `redrawHere()`를 불러 두고 답이 오면
돌려받은 함수로 다시 그린다. 새 문서로 넘어갈 때는 `openSaved()`, 안내 글은 `tell()`을 쓴다.
떠난 화면은 건드리지 않고 자료만 읽으며, 실패와 새로 만든 문서는 알림창으로 알린다.
미저장 확인 함수는 보내고 답을 기다리는 값만 남았으면 `'saving'`을 돌려준다.
`load()`는 읽는 사이에 화면을 옮겼으면 그리지 않고 곧 올 hashchange에 맡긴다. 먼저 그리면 옮긴 화면을 두 번 그려
그사이 적은 값이 사라진다. 찾기와 삭제처럼 hashchange 없이 주소만 바꿀 때는 `setShown()`도 불러야 새 자료를 그린다.
이 동작은 test_late_reply가 화면으로 확인한다.

저장이 실패하면 다음 셋을 구분해 알린다. 자동으로 다시 보내지 않고 적은 값을 남긴다. test_outage_browser가 확인한다.

- 서버가 까닭을 적었으면 `reason()`이 그 글을 준다. 거절한 뒤 자료를 다시 읽지 못해도 이 까닭을 보인다.
- 까닭 없는 5xx는 중간에서 막힌 답일 수 있어 처리됐는지 모른다. `reason()`과 `requestJSON()`이 업무의 안내 대신
  서비스가 중단됐다는 글을 준다. 빈 글을 넘긴 곳은 스스로 모른다고 알리므로 빈 글을 그대로 받는다.
- 저장은 됐고 자료를 다시 읽지 못했으면 오류의 `saved`에 알릴 글이 있다. 새 문서를 만든 단추는 잠근 채로 두어
  한 번 더 눌러 둘이 되지 않게 한다.

공용 CSS는 기존 style보다 앞에 링크하여 cascade를 유지한다. 새 업무 전용 규칙은 그 업무의 style.css에
적는다. index.html의 스타일은 규칙의 차례가 모양에 영향을 주므로, 옮기려면 화면을 앞뒤로 견준다.
디자인 변경은 별도 작업이다.

## 경로와 패키징

HTML의 자산/API 주소는 `./`로, ES Modules의 import는 해당 파일을 기준으로 적는다.
`/products` 같은 절대 URL이나 `/next/` 하드코딩은 금지한다. 서버가 생성하는 Location은
url_for를 사용한다. 루트, /next/, 다중 단계 접두사에서 확인한다.
정적 파일은 명시적인 허용 목록으로만 제공한다. 저장소 루트를 static_folder로
노출하지 않는다. 새 자산을 추가하면 허용 목록을, 저장소 바로 아래에
실행 파일을 추가하면 runtime-files.txt, Dockerfile, .dockerignore를 함께 갱신한다. Python/설정 파일과 상위 경로 접근이 404인지 검사한다.

## 테스트 분류와 실행

기본 수집 패턴을 변경하지 않았다. 파일의 `pytestmark`로 주 분류를 선언하고 외부
사용자·복합 워커처럼 두 성격이 실제 겹칠 때만 복수 마커를 쓴다. 복수 마커가
있어도 한 번의 pytest 명령에서는 각 node ID가 한 번만 실행된다.

| 마커 | 현재 파일 |
|---|---|
| common | test_architecture, test_database, test_identity, test_permissions, test_history, test_migrations; test_foundation의 이력 트랜잭션 검사 |
| module | test_estimate, test_memo, test_new_estimate, test_preview, test_products, test_virtual_mail, test_customers, test_add_customer, test_contacts, test_contact_links, test_mail_tags, test_mail_classifier, test_mail_search, test_saved_filters, test_quote_requests |
| integration | test_combo, test_deletion, test_demo, test_kit_flow, test_order, test_related, test_transactions, test_spec_sheet, test_process |
| browser | test_product_dialog, test_foundation_browser, test_customers_browser, test_add_customer_browser, test_contacts_browser, test_contact_links_browser, test_products_kits_browser, test_quote_requests_browser, test_analysis_browser, test_cancel_browser, test_estimates_browser, test_orders_browser, test_mail_browser, test_mail_search_browser, test_mail_tags_browser, test_mail_contacts_browser, test_flow_browser, test_estimate_print, test_sheet_rules, test_spec_page, test_process_page, test_late_reply, test_outage_browser |
| contract | test_base_path, test_wsgi, test_mail_sync, test_mail_contract, test_foundation; test_identity도 포함 |

위 표의 test 파일은 `.py`를 생략했다. 별도 수집 파일은 browser_sync(browser/contract),
browser_permissions(browser/common), check_gunicorn(contract/integration)이다.
선택 실행이 별도 파일을 자동 포함하지 않으며 기본 전체 명령의 기존 범위를 보존한다.

README의 PostgreSQL 18 테스트 DB, pytest, Playwright/Chromium, 선택 Gunicorn을 준비한다.
모든 pytest DB 작업은 conftest의 임시 스키마를 유지한다.

```sh
python -m pytest --collect-only -q
python -m pytest -m common
python -m pytest -m module
python -m pytest -m integration
python -m pytest -m browser
python -m pytest -m contract
python -m pytest -m "not browser"
python -m pytest -q
python -m pytest -q browser_sync.py browser_permissions.py check_gunicorn.py
python -m pytest -m browser test_product_dialog.py test_foundation_browser.py browser_sync.py browser_permissions.py
python -m pytest -m contract test_wsgi.py test_identity.py test_base_path.py test_foundation.py test_mail_sync.py browser_sync.py check_gunicorn.py
```

browser_mail.py는 pytest 수집 검사가 아닌 CLI 검사다. README의 별도 빈 테스트 DB
초기화·합성 자료 준비 후 `python browser_mail.py / 18781`와
`python browser_mail.py /next/ 18782`를 각각 실행한다. 실제 메일 전송은 하지 않는다.

## 제품·KIT 이전 사례

#66의 책임·함수 대응표·공개 인터페이스·트랜잭션·편집창 재사용 및 #67 인계는
[제품·KIT 모듈](products-kits-module.md), 실제 검사 결과와 미검증 범위는
[검증 기록](products-kits-validation.md)을 참고한다. 제품/KIT의 서버는 Flask 없는
service와 기존 save 어댑터를 주입한 routes로 구성한다. products는 제품 필드를,
kits는 KIT/구성/조합을 변경한다. 기본 KIT와 제품 생성은 kits → products로 조립한다.
서비스 직접 호출은 호출자의 연결/권한/이력 문맥을 전달한다. 화면은 기존 생성자
주입 방식을 유지하고 products의 단일 editor와 kits의 단일 저장소를 사용한다.

## 견적요청 이전 사례

#67의 책임, 공개 함수, 공통으로 옮긴 것, 임시 연결의 정리는 [견적요청 모듈](quote-requests-module.md),
실행한 검사는 [검증 기록](quote-requests-validation.md)을 참고한다. 새로 옮기는 업무의 routes는
`backend.common.request`의 save를 바로 부르고, 201과 응답 헤더처럼 경로마다 다른 것은 인자로 적는다.
service에 Flask가 없는지, common이 업무를 부르지 않는지, 업무 사이에 순환이 없는지, 모듈이 따로
import되는지, 이미지와 허용 목록에 실제 파일이 모두 있는지는 test_architecture가 확인한다.

## 견적서 이전 사례

#68의 책임, 공개 함수, 임시 연결의 정리는 [견적서 모듈](estimates-module.md), 실행한 검사는
[검증 기록](estimates-validation.md)을 참고한다. index의 `estimates`는 배열이 아니라 모듈이므로
다른 화면은 `estimates.all()`로 읽는다. 계산 규칙은 서버와 화면에 모두 있고 test_sheet_rules가
같은 표로 두 곳을 견준다. 규칙을 고칠 때는 두 곳을 함께 고친다.

## 수주 이전 사례

#69의 책임, 공개 함수, 임시 연결의 정리는 [수주 모듈](orders-module.md), 실행한 검사는
[검증 기록](orders-validation.md)을 참고한다. index의 `orders`도 배열이 아니라 모듈이므로 다른 화면은
`orders.all()`로 읽는다. 제품 변경 권한처럼 저장하는 중에 정해지는 권한은 서비스에 확인하는 함수를
넘겨 본다.

## 메일 이전 사례

#70의 책임, 바깥 프로그램과의 계약, 임시 연결의 정리는 [메일 모듈](mail-module.md), 실행한 검사는
[검증 기록](mail-validation.md)을 참고한다. mail_store.py, mail_sync.py, mail_tags.py는 바깥 프로그램이 이름으로 부르므로
맨 위에 그대로 둔다. 함수의 모양을 바꾸면 test_mail_contract가 떨어진다.

## 점진 이전과 고객사 인계

#65에서 customers의 서버·화면·검사를 함께 옮겼다. 고객사 목록·선택·표시·기존
샘플 생성·삭제의 공개 인터페이스를 구현했다. 연락처/납품처 관리는 기존 구현이 없어
추가하지 않았다. 고객사 사례의 파일 수를 후속 업무에 강제하지 않는다. backend.create_application의 blueprints 목록은
app.py에서 조립한다. 업무 모듈은 common을 사용할 수 있다.
common은 개별 업무 모듈을 import하지 않는다. 기존 app 함수의
외부 사용처가 남으면 같은 import 경로에 재수출한다. API의 요청/응답·상태 코드와
사용자/이력 문맥은 유지한다. 기존 검사는 삭제/약화하지 않고 node ID 변화를 기록한다.
남은 연결과 중복, 의존 방향을 다시 점검한 결과는 [전체 인수](module-split-acceptance.md)에 있다.
