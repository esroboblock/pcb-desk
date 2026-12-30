# 견적요청 모듈

견적요청의 접수, 품목, 업무 메모, 상태를 `backend/quote_requests`와
`frontend/quote_requests`로 나눈 기록이다(#67). 화면, HTTP 주소와 응답, 권한, 이력, 잠금 순서,
DB는 바뀌지 않았다. 실행한 검사는 [검증 기록](quote-requests-validation.md)에 있다.

## 맡는 것

| 자료와 일 | 주인 |
|---|---|
| quote, quote_item, estimate_counter의 접수·품목·메모·상태, `/quote-combos` 경로 | quote_requests |
| quote_combo의 저장과 KIT 크기 계산 | kits |
| 품목별 사양 | quote_requests가 제품의 입력 검사를 공유하고 품목에 저장한다 |
| 발주에 올린 신규 모델의 분석 | 화면은 이 모듈의 `analysis.js`, 저장과 상태는 [수주](orders-module.md)의 `/order-analysis` |
| 견적서 만들기, 요청 상세의 견적서 칸 | 아직 옮기지 않은 견적서 업무(#68). 화면에는 함수로 넘긴다 |
| 메일 목록에 실려 오는 요청 정보와 상태 계산 | [메일](mail-module.md)의 mail_store. SQL로 읽는 것을 그대로 두었다 |

의존은 `quote_requests → kits → products → common`과 `quote_requests → customers → common`이고,
메일을 잠글 때 mail_store의 `lock_incoming`을 쓴다. 견적서와 수주 메일은 SQL로 읽기만 한다.
거꾸로 이 모듈을 부르는 것은 견적서와, 조립하는 `app.py`와 `backend/desk.py`다.

## 서버

| HTTP | 함수 | 응답 |
|---|---|---|
| POST /quotes | `register` | 204. 접수 시 내부 ID로 연결하고 최초 발행할 때만 견적번호를 만든다. 이미 접수한 메일이면 고객사와 담당자가 저장된 것과 같을 때만 204이고, 다르면 먼저 접수한 견적의 번호나 내부 ID와 고객사를 알리는 409 |
| POST /quote-items | `update_item` | 204. 동일 제품과 사양이 중복되거나 고칠 품목이 화면이 읽은 뒤에 바뀌었으면 409 |
| POST /quote-review | `review_item` | 품목별 분석 판단과 제품 반영 선택을 저장한다. 승계는 화면의 `source`(kind, id)를 함께 보낸다. 의뢰 이후 또는 버전·근거 불일치 시 409 |
| POST /estimates (quote, version) | `confirm_items` → `draft_from_items` | quotes 권한으로 전체 검토·사양 확정·제품 반영·초안과 이력을 한 번에 저장한다. 성공 시 201 |
| POST /quote-combos | `save_combo` | 204 |
| POST /quote-memo | `save_memo` | 204. `quote`만 받고 `order`나 `estimate`가 함께 오면 400 |
| POST /quote-status | `set_canceled` | 204. 취소에는 `reason`이 있어야 하고(없으면 400), 이미 취소했으면 409로 먼저 적은 사유를 남긴다. 재개하면 사유를 지운다 |
| GET·DELETE /records/quotes/번호 | `deletion_info`, `delete_quote` | 삭제 요청은 발행 전에도 409로 거절한다 |

다섯 경로는 모두 견적요청(quotes) 변경 권한을 본다. `update_item`은 새 제품을 등록할 때만 `authorize("products")`로 제품 권한을 한 번 더 본다.

품목을 고칠 때(`update`)와 `POST /product-specs`, `id`가 있는 `POST /kits`는 화면이 읽은 행을 `seen`으로 함께 받는다.
- 보낸 값이 모두 지금 값과 같으면 그대로 성공이다. 답을 받지 못해 다시 보낸 저장을 거절하지 않는다. 일부만 같으면 다시 보낸 저장이 아니다.
- 저장할 칸의 `seen`이 지금 값과 다르면 아무것도 저장하지 않고 409로 바뀐 칸과 지금 값을 알린다. 품목 편집은 품목의 사양과 배열을 비교한다. 제품의 변경에는 영향을 받지 않는다.
- 조합하지 않은 품목으로 읽었는데(`seen.combo_id`가 비었음) 그사이 조합했으면, 새로 적은 KIT 크기는 저장할 곳이 없으므로 같은 방식으로
  거절한다. KIT 크기를 고치지 않았거나 조합인 것을 보고 연 화면은 그대로 저장한다.
- `seen`이 없으면 이 규칙이 생기기 전에 열어 둔 화면이므로 새로고침하라고 알린다.
- 화면은 저장한 뒤 보낸 값을 다음 `seen`으로 삼는다. 서버가 정리해 저장한 값과도 견주므로(`documents.changed_fields`) 다시 그리지 못한 채
  이어서 저장해도 막히지 않는다. 새로 읽은 값을 `seen`으로 바꾸면 그사이 남이 바꾼 것을 본 것으로 여기게 된다.

서비스에는 Flask가 없다. 연결은 호출자가 넘기고, 권한 확인(`authorize`)과 이력(`record`)도 넘겨받는다.
넘기지 않으면 권한을 보지 않고 이력도 남기지 않으므로, 요청 안에서 부를 때는 `app.py`에 남긴 옛 이름
(`create_quote`, `register_quote`, `update_item`, `set_canceled`, `save_combo`, `save_memo`)을 쓴다.
이 이름들은 `record`를 넣어 서비스를 부르기만 한다(`save_memo`는 수주의 메모도 함께 받는다).

그 밖의 공개 함수는 `receive(db, mid, customer_id)`(번호를 돌려주는 접수), `lock_quote`,
`lock_open_quote`(견적서를 만들 때도 쓴다), `list_items`(통합 조회의 품목)이다.

지켜야 하는 차례
- 품목 저장은 요청을 잠그고 품목의 사양과 화면이 읽은 값을 견준 다음 품목과 이력을 함께 남긴다. 등록된 제품을 추가할 때는 제품을 읽기 잠금하고 사양을 복사한다.
- 품목 삭제: 이력을 남긴 다음 하나만 남은 조합을 푼다.
- 접수: 메일 잠금 → 이미 접수했으면 그 번호 → 수주에 이어진 메일이면 409 → 번호 없이 접수. `register`는 돌아온 번호의 고객사와 담당자를 요청과 견준다. 담당자는 고르지 않은 것도 하나의 값이고, `contact`면 보낸 주소로 저장된 담당자와 견준다.

## 함께 쓰려고 공통으로 옮긴 것

| 자리 | 내용 |
|---|---|
| backend/common/documents.py | `Invalid`, `Conflict`, `next_number`, `read_text`, `read_cancel_reason`(견적요청과 발주 모델의 취소 사유), `read_memo`, `save_memo`(견적요청과 수주의 메모), `delete_document`(잠그고 영향 확인 → 비교 → 삭제 → 이력) |
| backend/common/request.py | `save(action, resource, area, *, created, duplicate, target, header)`. JSON 저장 한 건의 권한, 입력, 연결, 오류 응답 |
| backend/kits/service.py | `check_single_size`, `item_array` |
| backend/products/service.py | `item_type`, `ITEM_TYPES`, `ITEM_GONE` |

`save`는 어느 함수를 부르는지 보고 응답을 정하지 않는다. 201과 주소(`created`), 이미 있을 때의 글
(`duplicate`), 받을 문서(`target`), 응답 헤더(`header`)는 경로를 등록하는 곳에서 적는다.
제품, KIT, 사양서, 공정은 이제 견적서 표(sheet)를 부르지 않는다. 옛 이름은 sheet와 app에 남아 있다.

## 화면

탭의 이름은 ‘제품 분석’이다. 견적요청과, 발주에 올린 신규 모델을 확인하는 발주가 한 목록에 있다. 주소는 견적요청이
`#quotes/번호`, 발주가 `#quotes/o번호`이다. 견적요청은 `view.js`, 발주는 `analysis.js`가 그린다. 목록의 이름은
`frontend/records.js`의 `listNames`에 있고, 삭제 창과 다른 화면의 연결에는 문서의 이름인 ‘견적요청’을 쓴다.

`createQuoteRequestsView({...})`가 돌려주는 것이다. 요청의 목록은 받은 메일 목록에 실려 오므로
`getRows()`로 읽고, 이 모듈은 품목만 보관한다. 전용 CSS는 없다. 요청 표의 규칙을 발주 표도 쓴다.

| 이름 | 하는 일과 쓰는 곳 |
|---|---|
| `replace(items)`, `items()` | 품목을 새로 받고 내놓는다. 자료를 읽는 곳, 제품 화면 |
| `list()` | 번호가 큰 것부터 늘어놓은 견적요청. 고객사와 제품 상세 |
| `lines()` | 제품 분석 목록의 줄. 견적요청과 발주를 등록한 때의 내림차순으로 놓는다. 메뉴의 건수 |
| `table(list)` | 견적요청 표. 고객사, 제품, KIT 상세. 요청 칸과, 상태를 바꾸거나 취소 사유를 보는 단추는 없다 |
| `render(id)` | 목록 또는 상세를 그린다 |
| `menu(qid)` | 함께 쓰는 상태 메뉴에 넣을 [이름, 할 일]. 취소는 사유를 적는 창을 연다 |
| `showReason(qid)` | 목록과 상세에서 '취소'를 눌렀을 때 사유를 보여 준다 |
| `register(mid, customerId, contact, person)` | 메일 상세의 [견적요청 등록]. 409로 거절되면 까닭을 알린 뒤 true를 돌려준다 |
| `screen(request)` | 제품 찾기와 제품 창이 제품을 넣을 곳(used, create, add, onClose) |
| `typed()` | 품목 표에 적고 저장하지 않은 값이 있는지. 저장한 문서로 넘어가기 전에 본다 |

제품, KIT 모듈과 서로를 쓰므로 `frontend/app.js`는 함수를 화살표로 감싸 넘긴다. 만드는 동안에는
상대 모듈을 읽지 않는다.

다시 그릴 때 지키는 것
- 그리기 바로 전에 저장하지 않은 칸을 적어 두고, 그린 뒤 돌려주며 change를 다시 알린다.
  자료를 읽는 동안 적은 값까지 남는다.
- 저장한 칸만 새 값으로 바꾼다. 보낸 뒤에 고친 칸은 적던 값으로 남는다.
- 조합하려고 고른 제품, 업무 메모, 펼친 메일과 읽던 자리가 남는다.
- 상태를 바꾸면 그 단추로, 제품 찾기를 닫으면 [제품 찾기]로 초점이 돌아온다.
- 새 제품을 등록하거나 복사한 저장이 다시 그리는 동안에만 제품 창을 둔다. `productDialog.stay`에 그 화면의 주소를 적고
  끝나면(실패해도) 지운다. 그사이 다른 화면으로 옮기거나 다른 까닭으로 다시 그리면 창을 닫는다.
- 취소하지 못하면 다시 그리지 않고 창에 까닭을 적는다. 다시 그리면 창이 닫혀 적던 사유가 사라진다.
- 견적서를 만들기 전에 KIT 크기, 업무 메모의 순서로 저장하지 않은 값을 묻는다.

## 임시 연결의 정리

| 연결 | 결과 |
|---|---|
| 고객사·제품·KIT에 따로 있던 삭제 순서 | 없앰. 모두 `documents.delete_document`를 쓴다 |
| app.py의 통합 조회 | `backend/desk.py`로 옮김 |
| app.js의 `quoteRequests` | 남김. 업무 화면을 만들어 서로 이어 주는 것이 app.js의 일이다 |
| 상태 메뉴 | 남김. 견적요청, 견적서, 수주가 메뉴 하나를 함께 쓴다. 업무는 `menu`로 넣을 것만 준다 |
| `redrawHere` 안의 견적요청 예외 | 남김. 견적요청만 다시 그려도 적던 값이 남아, 열린 창이 닫힌 뒤 그릴지를 다르게 정한다 |
| `#products` 스타일 | 남김. 견적요청의 제품 표와 발주 폼이 함께 쓴다 |
