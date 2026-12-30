# 견적서 모듈

견적서의 작성과 복사, 표와 단가, 상태와 리비전, 인쇄를 `backend/estimates`와
`frontend/estimates`로 나눈 기록이다(#68). 화면, HTTP 주소와 응답, 권한, 이력, 잠금 순서,
가격과 발행본 자료는 [수량별 가격](../ENTITIES.md#수량별-가격)을 참고한다. 실행한 검사는 [검증 기록](estimates-validation.md)에 있다.

## 맡는 것

| 자료와 일 | 주인 |
|---|---|
| quote, quote_revision, quote_send, quote_unsend, estimate_item, estimate_counter의 작성·저장·상태 | estimates |
| quote_mail과 order_mail에 메일을 잇고 메모를 고치고 빼는 것 | `backend/mail/service.py`. 문서를 잠그는 함수는 견적서와 수주가 넘긴다 |
| 제품을 견적서의 줄로 바꾸기 | estimates. 제품은 읽기만 한다 |
| 발주 모델을 견적서의 줄로, 견적서를 발주 모델로 바꾸기 | estimates. 수주 테이블은 SQL로 읽고 잠그기만 한다 |
| 모델이 어느 견적서에 이어졌는지, 발주에 넣을 수 있는 견적서인지 | [수주](orders-module.md) 화면 |
| 메일의 보관과 수집, 메일 상세 | [메일](mail-module.md) |

의존은 `estimates → quote_requests → kits → products → common`,
`estimates → customers → common`, `estimates → mail → common`이다. 메일 서비스는 메일을 문서에 잇는 것과
삭제만 하고 mail_store와 mail_sync를 부르지 않는다. 거꾸로 견적서를 부르는 것은 조립하는 `app.py`와
`backend/desk.py`뿐이다. `sheet.py`가 쓰는 `migrations/order_numbers_0015.py`는 이미 적용한
마이그레이션도 함께 쓰므로 옮기거나 고치지 않는다.

## 서버

| HTTP | 함수 | 응답 |
|---|---|---|
| POST /estimates | `create` | 201과 `#quote/{id}` 주소. 견적의뢰는 같은 견적을 인계하며 고객사, 복사, 발주 모델로 시작하면 번호 없는 새 초안을 만든다. 최초 발행 시 번호를 발급한다. 취소했거나 분석 중인 모델이 있으면 409 |
| POST /estimate-sheet | `save_sheet` | 기본 204. `return_rows: true`이면 200과 저장한 행(품목·가격 ID 포함). 먼저 저장한 사람이 있으면 409 |
| POST /prices | `save_prices` | 204. 이전 키트 견적서의 수량과 단가 |
| POST /estimate-status | `change_status` | 204. 취소, 재개, 완료, 발신 기록과 되돌리기, 새 리비전, 새 리비전 취소 |
| POST /quote-party | `correct_party` | 204. `quote`, `version`, `person`, `email`, `phone`을 받는다. 견적에 적힌 담당자만 바로잡고 `version`을 올린다. 다른 화면에서 먼저 바꿨거나 취소한 견적이면 409 |
| POST /estimate-mails | `link_mail` | 204와 `Mail-Version`. `estimate`만 받는다. 취소한 견적이면 409이고 나머지 단계는 모두 된다 |
| GET /estimate-rows/번호/제품 | `product_row` | 200. 견적서의 한 줄. 다른 고객사의 제품이면 404 |
| GET /estimate-rows/번호/orders/모델 | `order_model_row` | 200. 취소한 모델이면 404, 분석 중인 모델이면 409 |
| GET /estimate-models/번호?revision=n | `models` | 200. `revision`이 없으면 마지막으로 보낸 것, 없으면 마지막으로 완료한 것. 완료한 리비전이 없거나 취소한 견적서면 409, 번호가 잘못되면 400 |
| GET·DELETE /records/estimates/번호 | `deletion_info`, `delete_estimate` | 삭제 요청은 발행 전에도 409로 거절한다 |

POST 다섯은 견적서(estimates) 변경 권한을 본다. 메일 연결만 견적요청(quotes) 권한으로도 된다. GET 셋은 로그인한 사람이면 읽는다.

서비스에는 Flask가 없다. 연결은 호출자가 넘기고 이력(`record`)도 넘겨받는다. 넘기지 않으면 이력을
남기지 않으므로 요청 안에서 부를 때는 `app.py`에 남긴 옛 이름(`create_estimate`, `copy_estimate`,
`insert_estimate`, `save_sheet`, `save_prices`, `change_status`, `link_mail`)을 쓴다. 이 이름들은 `record`를
넣어 서비스를 부르기만 한다. 이력을 남기지 않는 `insert_line`, `product_row`, `order_model_row`,
`estimate_models`, `ESTIMATE_STATUS`, `LATEST_REVISION`은 app에서 그대로 다시 내보낸다.

그 밖의 공개 함수는 `catalog(db)`(통합 조회에 담는 견적서, 리비전, 되돌린 발신 기록, 이은 메일, 키트 견적서의 품목),
`lock_estimate`, `lock_editable`, `lock_draft`이다.

지켜야 하는 차례
- 고치기: 견적 잠금(FOR UPDATE) → 상태와 버전 확인 → 저장 → 이력.
- 여러 표를 잠글 때는 메일 → 견적 → 제품 → 발주 모델의 차례이고 같은 표에서는 번호 순서다. 견적서의 저장과 완료, 발주의 등록과 저장, 메일을 새로 잇는 것이
  이 차례를 지켜야 겹쳤을 때 서로를 기다리다 한쪽이 실패하지 않는다(#157, #184).
- 발주 모델로 만들기: 고른 모델의 발주를 번호 순서로 잠근 뒤 모델을 읽는다.
- 메일 연결: 문서 잠금 → 연결의 버전 확인 → 저장 → 이력. 새로 이을 때는 메일(FOR SHARE)을 문서보다 먼저 잠근다. 발주를 올릴 때와 같은 차례다.
  연결은 견적서의 내용이 아니므로 견적서의 버전을 올리지 않는다.
- 발신은 대상 `revision`과 현재 견적 버전을 확인한다. 정정은 발행본과 `send_id`가 일치하는 유효 기록만 받는다. 화면에서 확인하지 못한 발주가 있으면 409와 현재 발주를 반환한다. 정정 후에는 남은 유효 발신 시각을 다시 계산한다. 이전 발행본과 개정 중인 초안의 상태에는 영향을 주지 않는다.
- 원본 메일과 견적은 해제하거나 삭제할 수 없다.
- 화면의 연결된 메일은 취소한 견적에서만 읽기 전용이다. 견적서를 만들기 전에는 제품 분석 상세에 같은 칸이 있고, 다른 화면은 `mailsOf(번호)`로 읽는다.

## 계산이 두 곳에 있는 까닭

ARRAY와 KIT 수량, 공급가액의 규칙은 `backend/estimates/sheet.py`와 `frontend/estimates/sheet.js`에
모두 있다. 하나로 합치지 않았다. 화면은 적는 동안 바로 계산해 보여 주어야 하고, 서버는 화면이 보낸
자동 계산 값을 쓰지 않고 다시 계산하기 때문이다. 대신 같은 표를 두 곳에 넣어 값과 합계, 빠진 칸이
같은지 견주는 검사(test_sheet_rules)를 두었다. 한쪽의 규칙만 고쳐 값이 달라지면 이 검사가 떨어진다.

## 화면

`createEstimatesView({...})`가 돌려주는 것이다. index의 `estimates`는 이제 배열이 아니라 이 모듈이다.

| 이름 | 하는 일과 쓰는 곳 |
|---|---|
| `replace(catalog)`, `all()` | 견적서를 새로 받고 내놓는다. 받은 메일과 고객사를 새로 읽은 다음에 받는다. 메일, 수주, KIT 화면이 읽는다 |
| `render(id, revision)` | 목록, 상세, 지난 리비전을 그린다 |
| `print(id, revision)` | 견적서 보기와 PDF |
| `menu(id)` | 함께 쓰는 상태 메뉴에 넣을 [이름, 할 일] |
| `links(request, ready)`, `issue(qid, button)` | 견적요청 상세의 견적서 칸과 [견적서 생성] |
| `bindRows(...)` | 찾기 창에서 고른 것을 서버에서 한 줄로 받아 표에 넣는다. 제품 찾기도 쓴다 |
| `number`, `revisionName`, `modelsOf`, `subject`, `itemCount` | 번호, 리비전 이름, 모델명, 건명, 종류 수. 수주 화면이 쓴다 |

`sheet.js`는 계산, 읽기 전용 표, 입력 표, 쪽 나누기이고 이 모듈만 쓴다. `style.css`에는 견적서만 쓰는
스타일이 있다. 인쇄 화면의 틀(`#papers`, `.printBar`)은 사양서도, 사양 표(`.specs`)는 수주도 쓰므로 index.html에
남겼다. 양식(`.sheet`)과 종이(`.paper`)는 견적서만 쓰지만 규칙의 차례가 모양에 영향을 주어 함께 두었다.

인쇄용 표의 칸 너비(`printWidths`, 합 100)는 맑은 고딕을 기준으로 정했다. 바꾸면 맑은 고딕이 있는 곳에서
`test_estimate_print.py`의 `test_values_fit`을 돌린다. 글꼴이 없으면 이 검사는 통과가 아니라 건너뜀(skipped)으로 나온다.
한 장에 들어가지 않는 견적서는 그 견적서의 값보다 넓은 칸에서 남는 자리를 재어 줄이 바뀐 칸에 나누어 준다
(`sharedWidths`). 짧은 값의 칸은 한 줄이 될 만큼 줄 수 있을 때만 받고, 모델명과 특이사항은 남은 만큼 받는다.
받지 못한 칸의 줄 나눔은 그대로다. 처음 너비, 나누어 준 너비, 칸을 좁히기 전의 너비(`formerWidths`) 가운데
쪽이 가장 적은 것으로 그리므로 칸을 좁히기 전보다 쪽이 늘지 않는다. 모든 쪽의 너비는 같다.

저장할 때 지키는 것
- 표를 다시 그리지 않는다. 고른 칸과 되돌리기가 남고, 상태 표시와 아래의 수주 칸만 바꾼다.
- 답을 기다리는 동안 찾기 창으로 넣은 줄은 남기고, 저장하지 않은 것으로 보아 다시 저장하라고 알린다.
- 다른 곳에서 먼저 저장했으면 적은 값을 두고 [최신 내용 확인]과 [최신 내용으로 다시 열기]를 보인다.
- [견적서 보기 · PDF]는 누른 즉시 새 탭을 열고 저장한다. 저장한 뒤에 열면 브라우저가 팝업으로 보고 막는다.
- 답이 오기 전에 떠났으면 옮겨 간 견적서의 상태와 단추를 건드리지 않는다.
- 찾기 창은 넣은 뒤에도 열려 있고, 닫으면 마지막에 넣은 줄로 간다.
- 인쇄 화면의 제목은 파일 이름이 된다. 떠나면 제목과 가로 방향이 돌아온다.

## 임시 연결의 정리

| 연결 | 결과 |
|---|---|
| 창을 id로 읽던 `memoDialog` | 없앰. 입력 표가 넘겨받는다 |
| 쓰지 않던 app.py의 import | 없앰 |
| app.py의 옛 이름 | 남김. 검사와 samples.py가 쓴다. 까닭은 [전체 인수](module-split-acceptance.md)에 있다 |
| `.sheet`·`.paper`·인쇄 스타일 | 남김. 인쇄 화면의 틀은 사양서도 쓰고, 규칙의 차례가 모양에 영향을 준다 |
| 메일 목록에 실려 오는 요청 정보와 상태 계산 | 남김. [메일](mail-module.md)의 mail_store가 SQL로 읽는다 |
