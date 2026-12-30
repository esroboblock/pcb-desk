# 수주 모듈

수주와 발주 모델의 저장, 상태, 업무 메모와 메일, 삭제를 `backend/orders`와 `frontend/orders`로 나눈
기록이다(#69). 화면, HTTP 주소와 응답, 권한, 이력, 잠금 순서, DB는 바뀌지 않았다. 실행한 검사는
[검증 기록](orders-validation.md)에 있다.

## 맡는 것

| 자료와 일 | 주인 |
|---|---|
| sales_order, order_model, order_counter와 이전 자료인 sales_order_item의 작성·저장·상태·메모·삭제 | orders |
| 사양서에 넣고 뺄 때 수주를 잠그고 모델의 상태를 바꾸는 것 | orders. 사양서는 그 함수를 넘겨받아 부른다 |
| 발주에서 제품을 새로 만들거나 고치기 | orders가 products의 `insert_product`, `write_product_fields`를 부른다 |
| order_mail에 메일을 잇고 메모를 고치고 빼는 것 | `backend/mail/service.py`. 수주를 잠그는 함수는 orders가 넘긴다 |
| 발주 모델을 견적서의 줄로, 견적서를 발주 모델로 바꾸기 | estimates. 수주 테이블은 읽고 잠그기만 한다 |
| 발주에 올린 신규 모델의 분석 | 서버와 상태는 orders, 화면은 `frontend/quote_requests/analysis.js`. [견적요청](quote-requests-module.md)의 목록에 함께 보인다 |
| 업무 메모 칸 | `frontend/common/memo.js`. 견적요청과 수주가 함께 쓴다 |
| 적힌 담당자 칸 | `frontend/common/party.js`. 견적과 수주가 함께 쓴다 |
| 취소 사유를 적고 보는 창 | `frontend/common/cancel.js`. 견적요청과 수주가 함께 쓴다 |

의존은 `orders → products, kits, customers, mail → common`이다. orders는 견적요청, 견적서, 사양서를
import하지 않는다. 견적서가 있는지 확인하고 잠그는 것은 SQL로 한다. 거꾸로 orders를 부르는 것은
조립하는 `app.py`와 `backend/desk.py`뿐이다.

## 서버

| HTTP | 함수 | 응답 |
|---|---|---|
| POST /orders | `create` | 201과 주소. 고객사, 업무 메모, 메일, 모델을 한 번에 저장한다 |
| POST /order-models | `save` | 204. 분석 중이거나 대기인 모델만 교체한다. 먼저 바꾼 사람이 있으면 409 |
| POST /order-status | `change_model` | 204. 모델을 투입, 취소, 대기로 바꾼다. 분석 중인 모델의 투입은 409 |
| POST /order-analysis | `analyze` | 204. 분석 중인 모델의 사양과 구분을 저장한다. `done`이면 분석을 마친다. 그 모델이 화면에서 읽은 것(`seen`)과 다르거나 분석 중이 아니면 409 |
| POST /order-mails | `link_mail` | 204와 `Mail-Version`. `order`만 받는다 |
| POST /order-memo | `save_memo` | 204. `order`만 받는다 |
| GET·DELETE /records/orders/번호 | `deletion_info`, `delete_order` | 공통 삭제 경로(desk.py)가 부른다 |

`/order-analysis`는 견적요청(quotes), 나머지 POST 다섯은 수주(orders) 변경 권한을 본다. 새 제품을 만들거나 제품의 값이 바뀌는 저장은 제품(products)
변경 권한도 본다. 서비스에는 Flask가 없다. 연결은 호출자가 넘기고 이력(`record`)과 제품 권한을 확인하는
함수(`authorize`)도 넘겨받는다. **넘기지 않으면 이력을 남기지 않고 권한도 보지 않으므로** 요청 안에서
부를 때는 `app.py`에 남긴 이름(`create_order`, `save_models`, `change_model`, `analyze_model`, `link_mail`, `save_memo`,
`save_spec`)을 쓴다. `lock_order`와 `lock_current_order`는 app에서 그대로 다시 내보낸다.

그 밖의 공개 함수는 `catalog(db)`(통합 조회에 담는 수주, 모델, 이은 메일), `lock_models(db, models)`,
`move_models(db, models, status, sid)`이다. 뒤의 둘은 사양서가 쓴다. app.py가 사양서 서비스에 넘기며,
사양서는 orders를 import하지 않는다.

지켜야 하는 차례
- 새 발주: 메일을 번호 순서로 잠그고 이미 올린 발주가 있는지 확인 → 고객사 → 제품 → 견적서 → 수주를
  넣고 이력 → 메일 잇기 → 모델 → 수주 번호.
- 고치기: 수주 잠금과 버전 확인 → 제품을 번호 순서로 잠금 → 견적서(FOR KEY SHARE) → 대기 모델 읽기 →
  뺀 모델 삭제 → 제품 저장 → 모델마다 저장과 이력 → 번호와 버전.
- 상태: 모델의 수주를 찾음 → 수주 잠금과 버전 확인 → 모델 읽기 → 저장과 버전 → 이력.
- 분석: 모델의 수주를 찾음 → 수주 잠금(버전은 보지 않음) → 모델 읽기 → 분석 중인지 → 화면이 읽은 값과 견주기 →
  제품 잠금 → 제품 저장 → 모델과 버전 → 이력(model_edit, model_analyze). 바뀐 것이 없으면 아무것도 저장하지 않는다.
- 사양서: `lock_models`로 수주를 번호 순서로 잠그고 버전을 올린 뒤 `move_models`로 상태를 바꾼다.
- 삭제: 수주 잠금 → 이어진 사양서 → 모델의 수 → 투입한 모델이 있는지 → 모델 → 이전 품목 → 수주 → 이력.

`catalog`가 내보내는 모델의 `status`는 저장한 값이 아니라 분석까지 보고 계산한 값(`STATUS`)이다. 화면은 이 값으로
분석 / 대기 / 투입 / 취소를 가른다. 분석이 필요한지는 `first_analysis`가 정하고 새 줄이거나 구분이 신규로 바뀔 때만 묻는다.

수주 번호는 모델을 처음 올릴 때 붙는다. 모델을 적지 않은 이전 발주에는 번호가 없을 수 있다.

## 화면

`createOrdersView({...})`가 돌려주는 것이다. index의 `orders`는 이제 배열이 아니라 이 모듈이다.

| 이름 | 하는 일과 쓰는 곳 |
|---|---|
| `replace(catalog)`, `all()` | 수주를 새로 받고 내놓는다. 견적서의 줄이 기억하는 모델 번호로 만든 견적서를 찾으므로 견적서 **다음에** 받는다 |
| `render(id)` | 목록, 새 발주(`new`), 상세를 그린다 |
| `menu(id)` | 함께 쓰는 상태 메뉴에 넣을 [이름, 할 일]. 취소 창도 연다 |
| `showReason(id)` | 목록과 상세에서 '취소'를 눌렀을 때 사유를 보여 준다 |
| `number`, `line` | 수주 번호, 다른 화면에 보이는 수주 한 줄. 메일, 견적서, 사양서, 제품 찾기가 쓴다 |
| `findModel`, `modelTexts`, `quantityText` | 모델 찾기, 찾을 때 읽는 글, 수량의 글. 견적서와 사양서가 쓴다 |
| `modelBadge`, `modelControl`, `toSpec` | 모델의 상태 글자와 `…`, 제품 창의 입력을 저장할 모양으로 바꾸기. 제품 분석이 쓴다 |
| `estimatePanel`, `bindEstimates` | 발주에 이어진 견적서와 [견적서 작성]. 발주 상세와 제품 분석이 쓴다. 수주 목록의 [견적서 작성]과 같은 함수로 만든다 |
| `estimatesOf`, `ordersOf`, `orderable`, `confirmQuoted` | 모델과 견적서의 연결, 발주에 넣을 수 있는 견적서인지, 이미 견적서가 있을 때의 물음. 견적서가 쓴다 |

`setKeys`(ARRAY와 KIT 크기의 이름)는 제품 화면을 만들 때 값으로 필요해서 함수 밖에 두고 내보낸다.
사양서 화면은 수주보다 나중에 만들어지므로 `getSpecs`로 받는다.

`style.css`에는 사양을 펼치는 단추와 줄, 발주를 적는 폼의 스타일이 있다. 취소 창은 견적서의 메모 창과
한 규칙을 쓰므로 index.html에 남겼다. 모델 표(`.models`)의 규칙은 파일의 끝에 있다. `.specRow`와 세기가 같아
순서로 정해지므로 앞으로 옮기지 않는다. 고르는 칸은 견적요청의 제품 표와 한 규칙이라 index.html에 있다.

저장할 때 지키는 것
- 새 발주를 올리는 동안에는 모델 표와 고객사, 메모, 메일을 모두 잠근다. 고칠 때는 모델 표만 잠근다.
- 저장하거나 상태를 바꿔 다시 그려도 저장하지 않은 업무 메모와 메일의 메모는 남는다.
- 다른 곳에서 먼저 바꿨으면 적은 값을 두고 알린다. DB와 이력은 그대로다.
- 저장하지 않은 모델이나 메모가 있으면 견적서를 만들지 않고 먼저 저장하라고 알린다.
- 업무 메모는 제품 분석에도 같은 칸이 있다. 한쪽에서 적다가 버린 메모를 다른 쪽으로 옮기지 않는다.
- 투입하거나 취소한 모델은 저장해도 바뀌지 않는다. 복사는 할 수 있다.
- 견적서에서 온 발주는 불러온 내용을 저장한 값으로 보아, 고치지 않고 나가면 묻지 않는다.
- 답이 오기 전에 떠났으면 옮겨 간 화면을 건드리지 않고, 새로 올린 발주는 번호로 알린다.
- 취소 창을 닫고 다른 모델의 창이나 사유를 보는 창을 연 뒤에 온 답은 그 창을 건드리지 않는다.
- 제품 창과 찾기를 닫으면 빈 수량으로, 없으면 [제품 찾기]로 돌아온다.
- 한글을 이어 치는 중의 Enter로는 고객사를 고르지 않는다.

## 임시 연결의 정리

| 연결 | 결과 |
|---|---|
| `.models`의 스타일 | `orders/style.css`의 끝으로 옮김 |
| 상태 메뉴 | 남김. 견적요청, 견적서, 수주가 메뉴 하나를 함께 쓴다. 업무는 `menu`로 넣을 것만 준다 |
| `#memo`, 취소 창의 스타일 | 남김. 업무 메모와 취소 창은 견적요청과, 취소 창의 규칙은 견적서의 메모 창과도 함께 쓴다 |
| app.py의 옛 이름 | 남김. 검사와 samples.py가 쓴다. 까닭은 [전체 인수](module-split-acceptance.md)에 있다 |
