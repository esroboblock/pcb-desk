# 고객사 모듈 구현 사례와 이전 조사

상위 #63, 구현 #65, 선행 #64/#72를 기준으로 main `a7ebdea`에서 시작했다.
#63~#71 및 #72의 최신 본문과 댓글을 확인했으며 댓글은 없었다.
후속은 #66 제품/KIT, #67 견적요청, #68 견적서, #69 수주, #70 메일, #71 최종 정리다.

## 저장소 전수 조사와 책임 판단

`rg -n -i 'customer|고객사|연락처|납품처'`로 서버·화면·검사·마이그레이션·샘플을 조사했다.

| 코드/책임 | 분류와 결과 | 판단 근거 |
|---|---|---|
| app.catalog 고객사 SELECT/정렬 | customers 서비스로 이전 | 고객사 목록 데이터 접근 |
| register_quote의 고객사 조회 | 화면이 보낸 번호는 customers.get_customer, 이름은 customers.find_customer 호출 | 이름 식별은 고객사 책임, 접수는 견적요청 책임 |
| create_estimate/create_order의 단건 고객사 조회·잠금 | customers.get_customer 호출 | 고객사 조회는 공개 함수, 기존 KEY SHARE 잠금/오류/권한은 호출 업무가 유지 |
| RECORDS 고객사 관계 확인·실제 삭제 | customers.deletion_info/delete_customer로 위임 | 공통 URL은 여러 업무를 처리하므로 그대로 유지 |
| samples.find_customer와 insert의 고객사 생성 | 서비스 공개 함수 사용, find_customer import 경로 재수출 | 기존 샘플 생성만 이전, 신규 고객사 관리 API를 만들지 않음 |
| index.renderCustomers/customerLink/고객사 배열 | frontend/customers/view.js | 목록/검색/상세/연결 건수/링크는 고객사 화면 책임 |
| 메일 접수 및 제품 편집의 고객사 option | customers.options | 공통 선택 표시, 선택 후 업무 동작은 원래 화면 책임 |
| 수주/빈 견적의 고객사 찾기, 고객사명 표시 | customers.get/search | 다른 업무가 고객사 배열을 직접 다루지 않음 |
| backend/common, frontend/common | 기존 기반 재사용 | 응답/오류/통신/화면 전환/공용 스타일 복제 없음 |
| mail_store의 발신 회사/거래 고객사 LEFT JOIN | 기존 메일 위치 유지 (#70) | 한 번의 통합 조회와 NULL 처리 유지, N+1 방지 |
| 제품/KIT/견적/수주 소유권 SQL과 복합 JOIN | 기존 업무 위치 유지 (#66~#69) | 해당 업무 판단이며 고객사 단건 조회로 분해하지 않음 |
| mail.js 검색의 company/customer, 관련 업무 선택 | 기존 위치 유지 (#70) | 메일 검색/연결 업무, 고객사 상태 직접 접근 없음 |
| sheet.js company/person/contact | 기존 위치 유지 (#68) | 견적서에 저장한 문서 머리글이며 고객사 연락처 관리가 아님 |
| identity 권한, history.AREAS, database 스키마 검사 | 공통에 유지 | 기존 공통 정책·스키마 계약 |
| demo.reset와 migration/fixture의 직접 SQL | 기존 위치 유지 | 전체 합성 데모 초기화·DB 버전·독립 검사 준비이며 런타임 업무 변경 인터페이스가 아님 |
| productTable/kitTable/quoteTable/제품 등록 동작 | 조립 callback으로 임시 연결 | 표의 실제 소유 업무는 후속 이전 대상 |
| 고객사 전용 CSS | 없음 | detail/empty/productTitle/표/버튼 모두 타 업무와 공유 |

분리할 때(#65) customer 테이블은 id/name이고 샘플 생성 및 공통 삭제만 실제 변경
기능이었으며, 새 관리 기능이나 DB 스키마 변경을 추가하지 않았다. 고객사 등록·이름
수정(`0029`)과 담당자 관리(`0028`, `0030`)는 그 뒤에 더했다. 납품처 관리는 없다. 기존 고객사 전용 테스트 파일도 없었으므로
공통/통합 검사는 유지하고 업무별 서비스 및 화면 검사를 추가한다.

## 실제 구조와 HTTP 조립

```text
backend/customers/__init__.py
backend/customers/routes.py
backend/customers/service.py
frontend/customers/view.js
test_customers.py
test_customers_browser.py
app.py             # 공통 HTTP/미이전 업무/고객사 서비스 호출
frontend/app.js    # 화면 생성·데이터/동작 주입
index.html         # 미이전 업무와 최소 호환 연결
order.js           # 공개 get/search/link 소비
```

고객사 전용 HTTP 경로는 routes.py의 Blueprint에 있고 모두 POST와 customers 권한이다.
/customers는 등록, /customer-names는 이름 수정, /customer-contacts는 담당자 추가·수정·삭제다.
/products GET의 customers·contacts 필드와 /records/customers/<id> GET/DELETE는 원래 desk
Blueprint에 남긴다. 기존 backend.create_application의 사용자 식별·오류 응답·캐시
정책을 그대로 적용한다. 전용 경로가 실제 있는 후속 업무는 module-development의
blueprints 목록에 등록한다. 복잡하거나 반복되는 조회 책임이 없어 queries.py도 없다.

## 백엔드 공개 함수와 트랜잭션

`backend.customers.service`의 공개 함수:

- `list_customers(db)` → id/name/version dict 목록, 기존 `ORDER BY name` 유지.
- `get_customer(db, cid, *, lock=False)` → dict 또는 None. lock=True는 기존 FOR KEY SHARE.
- `find_customer(db, name)` → ID 또는 None. 이름은 정확히 비교하며 정규화하지 않는다.
- `add_customer(db, data, *, record=None)` → 새 ID. 이름은 NFC로 바꾸고 앞뒤 빈칸을 없애고 가운데 빈칸을 하나로 줄인다.
  대소문자와 빈칸 개수만 다르면 같은 이름이며(유일 색인 `customer_same_name`), 이미 있으면 그 ID를 담은 Conflict다.
- `rename_customer(db, data, *, record=None)` → 같은 ID의 이름을 고친다. 화면이 읽은 version이 아니면 Conflict이고, 고치면 version이 오른다.
- `list_contacts(db)` / `change_contact(db, data, *, record=None)` → 담당자 목록 / 추가(새 ID)·수정·삭제. 수정과 삭제는 담당자의 version을 본다.
- `save_contact(db, cid, name, address, *, record=None)` / `contact_at(db, cid, address)` → 메일의 보낸 사람을 담당자로 저장 / 그 주소의 담당자 ID 또는 None.
- `choose_contact(db, cid, contact)` → 고른 담당자의 이름과 전화. 그 고객사의 담당자가 아니면 Conflict이고 고객사를 FOR KEY SHARE로 잠근다.
- `create_customer(db, name)` / `find_or_create_customer(db, name)` → ID. 기존 합성 샘플 호출용.
- `deletion_info(db, cid, *, lock=False)` → 기존 links와 함께 지울 담당자 수(count) 또는 None. 삭제 시 FOR UPDATE.
- `delete_customer(db, cid, count, *, record=None)` → 기존 (status, info).

Flask/request/current_app/app.py import가 없다. 새 연결/commit을 만들지 않는다.
연결은 호출자가 전달하고 삭제 내부 transaction은 기존 delete_record와 같은
중첩 가능한 psycopg transaction/savepoint다. SQL 결과가 호출자의 row_factory에
흔들리지 않도록 cursor의 row_factory를 명시한다. 기존 관계 검사 순서와 직접 참조만
보존한다. 견적요청을 통한 간접 견적 참조를 별도로 더하지 않는다.

공통 record_action이 기존 customers 권한을 검사하고 app.delete_record가 서비스로
위임한다. app.record callback을 전달하여 요청 밖 샘플/직접 호출은 종전처럼 사용자
이력이 없고, HTTP 요청은 동일 연결/트랜잭션에 사용자 이력을 남긴다. 이력 저장 실패는
기존 공통 500 응답을 사용하고 고객사 삭제도 롤백한다. 다른 업무의 권한/예외 의미는
호출 업무가 보장한다. 기존 app.delete_record/deletion_info 외부 경로도 유지한다.

## 프론트엔드 공개 인터페이스

frontend/app.js가 `createCustomersView`를 import하고 기존 classic script 평가 후
명시적 callback으로 생성한다. 기존 navigation.startNavigation 전에 연결하므로 첫
load부터 준비된다. 데이터 저장소는 view 인스턴스의 고객사와 담당자 배열뿐이다.

- `replace(data, people)`: 고객사와 담당자. 통합 데이터 조립에서만 호출. 기존 readData의 version 검사 뒤에 갱신.
- `get(id)`: 숫자 ID 표시 정보 또는 undefined.
- `search(words)`: 주입된 기존 hasWords 규칙으로 찾은 고객사 목록.
- `options(selected)`: 기존 option 표시/이스케이프/선택 규칙. 빈 안내 option은 호출 화면의 문구.
- `link(id, name)`: 기존 #customers/<id> 링크와 safe 처리.
- `addButton()`/`bindAdd(el, name, done)`: 고객사를 고르는 화면의 [＋ 고객사 추가]. 추가했거나 이미 있는 고객사의 ID를 done에 넘긴다.
- `contact(id)`/`contactPicker(el, options)`/`contactSelect(id, selected)`/`addContactButton()`/`openContact(options)`: 담당자 한 명과 담당자 고르기·추가.
- `suggest(mail)`/`senderName(id, mail)`/`contactChoice(el, mail, given)`: 메일 주소로 고객사 골라 두기, 보낸 사람의 이름, 담당자로 저장할지 묻는 칸.
- `render(id, requests)`: 목록/상세. 관련 rows/products/kits는 호출 시 getRelatedData로 읽는다.

화면에 필요한 app DOM, safe/searchList/backLink, 권한 확인, quote/product/kit 렌더러,
제품 등록 callback만 전달한다. 미이전 업무 전역을 view에서 직접 읽지 않는다.
모듈은 저장할 때만 HTTP를 쓰고 조회는 별도로 하지 않고 기존 readData의 overview/products 두 요청을
재사용한다. get/search/options는 매 호출 최신 배열을 읽어 재조회 후 참조를 보존하지
않는다. 이벤트는 렌더링한 버튼에 onclick을 대입하여 누적하지 않는다.

메일은 보낸 회사(sender_company_id), 견적요청의 고객사(customer_id), 연결된 수주의 고객사(order_customers)
가운데 하나라도 같으면 넣는다. 여러 경로가 맞아도 메일 한 통은 한 번만 센다. 요청은 전달된 기존 qid 정렬 목록, 제품/KIT는 기존
배열 순서를 유지한다. 공용 검색어 URL/목록 복귀·navigation 미저장 보호는 유지한다.
전용 스타일은 없으며 기존 common.css와 inline 업무 공유 스타일을 재사용한다.

## 임시 호환 연결과 제거 계획

| 연결 | 필요한 이유/사용 업무 | 제거 단계 및 최종 인터페이스 |
|---|---|---|
| index의 기존 customers binding | 미이전 제품/견적/수주/메일 소비자가 module import를 아직 사용하지 않음. 배열 대신 공개 객체만 참조 | #66~#70에서 명시 import/주입으로 이전, #71 binding 제거 |
| index.customerLink wrapper | 기존 견적요청·제품·메일·수주의 호출명 보존. HTML 구현은 모듈 한 곳 | #66~#70에서 customers.link 직접 주입, #71 wrapper 제거 |
| readData의 customers.replace | 통합 조회와 오래된 응답 폐기가 아직 classic 조립에 있음 | #71 최종 app.js 데이터 조립으로 이동, 공개 replace 호출은 조립에만 유지 |
| app.js의 getRelatedData 및 타 업무 렌더 callback | 제품/KIT/견적요청 구현을 조기에 옮기지 않고 고객사 연결 화면 유지 | #66/#67에서 해당 공개 renderer import, #71 classic callback 제거 |
| samples.find_customer 재수출 | 기존 샘플 호출 경로 유지 | 공개 호환 경로 유지, 생성 구현은 service 한 곳 |
| app.deletion_info/delete_record 분기 | 기존 여러 업무 공통 API와 직접 Python 호출 호환 | 공통 진입점 유지. 후속 업무도 공개 서비스로 위임 |

## 검사와 후속 구현 절차

기존 루트 test_*.py 배치와 pytest 마커를 유지한다. test_customers.py는 module,
HTTP/트랜잭션 성격의 검사는 integration도 갖고, test_customers_browser.py는 browser다.
관련 기존 test_deletion/test_history/test_permissions/test_order/test_related 등을
삭제하거나 약화하지 않는다. 수집 전후 및 실제 실행 근거는 customers-validation.md에 기록한다.

```sh
python -m pytest -q test_customers.py
python -m pytest -q test_customers_browser.py
python -m pytest -q test_customers.py test_deletion.py test_history.py test_permissions.py test_transactions.py
python -m pytest -q test_foundation.py test_wsgi.py test_identity.py test_base_path.py
python -m pytest -q
python -m pytest -q browser_sync.py browser_permissions.py check_gunicorn.py
```

후속 #66은 제품/KIT의 공개 renderer 및 변경 함수를 정의하고 현재 고객사 callback을
그 인터페이스로 대체한다. 고객사 목록을 복사해 보관하지 말고 get/search/options/link를
사용한다. 제품과 KIT의 변경은 담당 모듈 함수를 거치고 복합 변경은 같은 연결을 쓴다.

다른 업무에 일반화할 원칙은 실제 책임만 파일로 만들기, 조회 JOIN 보존, HTTP 조립과
서비스 분리, 호출자 트랜잭션, 명시적 화면 의존 주입, 이전 코드 제거, 계약/업무/화면
검사를 함께 옮기기다. 분리할 때 고객사의 전용 routes/스타일 부재와 단순 id/name 구조는
고객사에 해당하며 복잡한 후속 업무의 구조를 제한하지 않는다.
