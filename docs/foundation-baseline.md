# 공통 기반 변경 전 기준선

기준 커밋: `75ef7c673a44de04229512ea59679bf72281b93c` (main).
#63~#71의 최신 본문과 댓글을 확인했다. 댓글은 모두 0개였다.
#65 고객사, #66 제품/KIT, #67 견적요청, #68 견적서, #69 수주,
#70 메일, #71 최종 정리가 후속 단계이며 이번에는 업무를 이전하지 않는다.

## 서버

app.py는 업무 규칙·SQL(제품/KIT/견적요청/견적서/수주/삭제), HTTP blueprint,
JSON/응답, 명시적 정적 파일 제공, 앱 factory와 CLI를 포함한다.
`create_app(base_path="/", *, user_provider=..., candidate_provider=...)`가 DB 버전을
검사하고 메일 모드·사용자 제공자를 구성한다. Flask의 자동 static은 꺼져 있다.
`web` blueprint는 기준 경로 아래 등록되며 `id18` 변환기는 1~18자리 ID를 받는다.
접두사만 있는 주소는 쿼리를 보존해 308로 끝의 /를 붙인다.

`app.connect()`는 앱 설정의 DSN으로 연결하고 각 HTTP 작업의 `with connect()`가
트랜잭션을 소유한다. `database.connect()`는 환경 DSN을 쓰는 외부/독립 작업용이다.
identity.Actor/current_user와 제공자 snapshot, require_change의 업무 권한 검사를 쓴다.
record는 HTTP 문맥에서만 history.record를 호출한다. 이력 실패는 500 JSON이며
업무와 같은 트랜잭션에서 롤백한다. 이 책임은 이번에 변경하지 않는다.

공개 Python 경로: app.create_app/StartupError/main, database.connect,
identity.Actor 및 기존 identity/history 함수, mail_sync.register/requests/claim/finish,
mail_store의 예외와 mailbox, virtual_mail의 가상 배달 함수. samples.py와 기존 검사는
app의 업무 함수를 직접 사용한다. 함수의 이름·인자·위치는 유지한다.

## HTTP 계약

모든 주소는 기준 경로에 상대적이다. 기본은 GET/POST/DELETE만 허용하며 그 외는
501, 모르는 경로/잘못된 메서드는 기존 404/삭제 주소 400 규칙을 사용한다.

| 경로 | 메서드 | 입출력 |
|---|---|---|
| /, /guest | GET | HTML; guest는 MAIL_DEMO에서만 허용 |
| /data | GET | 받은 메일 JSON 목록 |
| /products | GET | products/items/combos/customers/estimates/revisions/mails/lines/orders/order_models/order_mails/kits JSON 객체 |
| /estimate-rows/<eid>/<pid>, /estimate-rows/<eid>/orders/<mid> | GET | 견적 행 JSON |
| /estimate-models/<eid> | GET | 수주에 불러올 견적 모델 JSON |
| /records/<kind>/<id> | GET, DELETE | 영향 조회 JSON; DELETE는 X-Item-Count, 성공 JSON |
| /messages/<box> | GET, POST | 메일 목록 JSON; JSON 발송 요청과 결과 |
| /messages/<box>/bodies | GET | 본문 검색 JSON |
| /messages/<box>/<mid> | POST | 메일 상세/읽기 JSON |
| /messages/<box>/<mid>/<fid>[/view] | GET | 첨부 다운로드/미리보기 |
| /messages/staff/{progress,overview,requests,history} | GET | 발송 진행·요약·요청·전체 내역 JSON |
| /products, /product-specs, /kits, /product-size | POST | 기존 제품/KIT JSON 작업 |
| /orders, /order-models, /order-status, /order-mails, /order-memo | POST | 기존 수주 JSON 작업 |
| /estimates, /estimate-sheet, /estimate-status, /estimate-mails, /prices | POST | 기존 견적서 JSON 작업 |
| /quotes, /quote-items, /quote-combos, /quote-memo, /quote-status | POST | 기존 견적요청 JSON 작업 |

저장 JSON의 필드와 검증은 기존 각 action 함수 및 테스트를 계약으로 유지한다.
신규 문서는 201과 기준 경로를 포함한 Location, 기타 저장은 204이며 메일 연결은
Mail-Version을 돌려준다. 업무 오류는 {message: ...}, 충돌은 409이다.
날짜 JSON은 datetime의 초 단위 문자열과 date의 ISO 문자열이다.
기존 정적 허용 목록은 mail.css/mail.js/order.js/related.js/search.js/sheet.js뿐이다.

## 화면과 호출 관계

index.html은 화면 골격·대화상자, inline CSS 및 업무 JS를 포함한다.
classic script는 search → sheet → related → order → mail → inline 순서다.
search는 route/shownHash/searched와 검색 상태를, sheet는 행 편집을,
related는 연결 메일/finder를, order는 발주 모델 화면을 제공한다.
mail은 safe/can/mailRequest/showMailbox와 BroadcastChannel을 제공하며 guest.html도 사용한다.
inline은 업무 배열(kits/combos/orders/estimates/rows/products/quoteItems/customers),
unsaved, load/refresh/readData/render/renderPage 및 편집창을 소유한다.
서로의 함수와 global lexical bindings, HTML id의 named window 접근을 사용한다.
관련/수주 함수가 inline 함수를 참조하는 것은 호출 시점이 초기 정의 이후이기 때문이다.

기존 초기화는 마지막 load() 한 번, hashchange는 미저장 확인 후 load(),
beforeunload는 미저장 확인이다. readData는 overview와 products를 병렬로 읽고
loadVersion/lastDraw로 오래된 응답을 버린다. 화면 상태/입력 복원 로직은 그대로 둔다.

## 검사와 실행 패키지

기본 `python -m pytest --collect-only -q`: 350개. 기본 test_*.py 수집 패턴을 유지한다.
별도 `browser_sync.py browser_permissions.py check_gunicorn.py`: 14개.
`browser_mail.py`는 pytest 함수가 없는 별도 CLI 인수 검사이다.
conftest.empty_database는 TEST_DATABASE_URL에 UUID 임시 스키마를 만들고 삭제한다.
web fixture는 그 스키마로 스레드 WSGI 서버를 띄운다.
기본 브라우저 검사는 test_product_dialog.py에 포함된다.

독립 실행: app.py; WSGI: app:create_app(). Docker는 requirements, migrations,
alembic.ini, 모든 런타임 Python 파일, index/guest HTML과 허용된 JS/CSS를 복사한다.
.dockerignore가 기본 전체 제외이므로 새 디렉터리는 명시적으로 허용해야 한다.
compose는 합성 데모 전용이다. 검증은 별도로 만든 PostgreSQL 18 컨테이너의 테스트
DB와 임시 스키마만 사용하며 실제 메일 전송은 하지 않는다.

기본 node ID 목록: [350개](testing/pytest-baseline.txt), 명시 실행 목록: [14개](testing/pytest-explicit-baseline.txt). 변경 후에는 이 목록과 집합 및 중복을 대조한다.
