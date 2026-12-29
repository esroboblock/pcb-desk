# 제품·KIT 모듈 조사와 경계

## 변경 전 조사 (main ca99e8e)

#63/#66 본문 및 댓글(없음), 선행 #72/#73의 최신 본문 및 댓글(없음)을 확인했다.
#67 요청 접수·품목·메모·상태, #68 견적 작성·발행·개정·출력, #69 수주 모델,
#70 메일, #71 최종 조립 정리는 이번 전면 이전 대상이 아니다.
README, module-development, customers-module/validation과 기존 공통/고객사 구현을 기준으로 삼는다.

| 책임/원래 함수 | 실제 데이터 및 호출 관계 | 이전 판단 |
|---|---|---|
| product_specs/name/note, dimensions | product 필드 검증. update_item/read_model/model_edits/샘플에서도 사용 | products 공개 검증 |
| insert_product, write_product_fields, update_specs, save_size | product INSERT/UPDATE. 요청/수주/샘플이 호출 | products 변경 및 이력 callback |
| create_product | 제품 INSERT 후 기본 kit/kit_product INSERT. samples 및 /products POST | 상위 호환 조립 → kits → products |
| model_edits | 수주 기준 사양과 잠근 제품의 병합, 제품 필드 정규화 | products 순수 함수. 수주 잠금/모델 저장은 유지 |
| parts, kit_snapshot | kit와 kit_product, product JOIN; 기존 견적 행 스냅샷 | kits 조회. 견적 문서/금액은 sheet/app 유지 |
| validate_grid, kit_size, save_kit | kit/kit_product 저장, 구성 순서/수량/치수 검사 | kits |
| save_combo | quote_combo INSERT/UPDATE/DELETE, quote_item.combo_id UPDATE; 기존 요청 잠금 필요 | app에서 lock_open_quote 후 kits 변경 함수 위임 |
| catalog | products/items/combos/customers/견적/수주 통합 | 통합 API/REPEATABLE READ 유지, products/kits 조회 위임 |
| deletion_info/delete_record | 제품 참조(구성/요청/견적 JSON/수주), KIT 참조(견적/수주)와 자식 수 | 업무별 서비스 위임, 공통 HTTP 유지 |
| product_row/estimate_product | 견적 고객사·최신 요청 사양 JOIN → sheet.product_rows, 초안 잠금 | 견적 책임으로 app 유지. 제품 변경 없음 |
| sheet.py/preview.py | 견적 스냅샷 표시/계산/문서 출력; 제품/KIT 테이블 변경 없음 | #68 유지 |
| samples.py | app의 공개 생성 함수를 호출 | 호환 경로 유지, 구현은 서비스 한 곳 |
| demo.py | 전체 합성 데모 초기화/시드 순서 | demo 책임 유지 |
| backend/customers | 고객사 식별·삭제; 제품/KIT 참조 SELECT만 존재 | 공개 get/find/list/options/link 재사용 |
| migrations | 테이블/FK/검사·기존 스냅샷 전환 | 변경 없음 |

데이터 소유자: product는 products; kit/kit_product/quote_combo와 조합 연결은 kits.
quote_item의 요청 소속/추가/삭제/ARRAY/구분은 요청 업무이며 조합 연결만 kits가 변경한다.
제품을 삭제할 때 KIT 참조는 단순 SQL 조회로 확인하여 products → kits import를 만들지 않는다.

## 기존 API 및 트랜잭션 기준선

| HTTP | 요청 | 응답 |
|---|---|---|
| GET products | 없음 | 기존 통합 JSON(products/items/combos/customers/estimates/revisions/mails/lines/orders/order_models/order_mails/kits). 빈 배열/정렬 그대로 |
| POST products | customer_id/name/제품 사양/cols/rows | 201 Location #products/id, 제품+기본 KIT |
| POST product-specs | product/사양/note/seen(화면이 읽은 값) | 204. 읽은 뒤에 바뀌었거나 삭제했으면 409와 까닭 |
| POST product-size | product/width/height | 204 |
| POST kits | id?(없으면 생성)/name/cols/rows/width/height/items[{product,quantity}]/seen(고칠 때 화면이 읽은 값) | 201 Location #kits/id. 고칠 때 읽은 뒤에 바뀌었거나 삭제했으면 409와 까닭 |
| POST quote-combos | quote/action(create,size,release)/items 또는 combo/kit_width/kit_height | 204 |
| GET/DELETE records/{products,kits}/id | DELETE X-Item-Count | 영향 JSON / 200, 없는 항목 404, 참조/개수 충돌 409 |

HTTP save의 with connect가 커밋/롤백을 소유한다. update_item/save_combo는 기존
lock_open_quote → quote FOR UPDATE, 제품 수정은 FOR UPDATE, 선택 추가는 FOR SHARE.
수주 prepare_models는 제품 id 순 FOR UPDATE와 문서 version 검사를 유지한다.
제품 사양/KIT 자체에는 원래 version 필드가 없어 새 충돌 정책을 도입하지 않는다.
삭제는 기존 db.transaction과 대상 FOR UPDATE, FK 제약과 개수 비교로 보호한다.
서비스에서 독립 commit/연결을 만들지 않는다. 실패는 기존 Invalid 400, Conflict/중복 409,
DB/자료 오류 400, 이력 WriteError 500. 같은 트랜잭션의 이력 실패는 업무 변경도 롤백한다.
사용자 식별은 공통 factory, products 경로와 KIT는 products 권한, 조합은 quotes 권한.
제품 생성/실제 변경 시 기존 require_change/record 문맥을 전달한다. 요청 밖 샘플에는
사용자 이력이 없고 HTTP의 작성자/행위/related/no-op 이력 억제는 그대로 보존한다.

## 화면 전수 조사

| 원래 코드 | 책임/호출처 | 판단 |
|---|---|---|
| specFields/detailFields/bindSpecs/readSpecs/submitProduct/openProductDialog | 단일 제품 창. 제품 목록, 고객사 상세, 요청 신규/수정/복사, 수주 신규/수정/복사/읽기 전용 | products/editor |
| productPanel/bindProducts/quoteScreen | 요청 품목 행/추가/삭제/조합 이벤트 | #67 요청 조립 유지, 제품 편집과 조합은 공개 인터페이스 |
| productTable/getProduct/productLabel/usesProduct/renderCatalog | 제품 표시·상세·고객사 목록·관련 문서 | products/view |
| findItem/bindSameName, search.matchesProduct/nameKey, related.productFacts | 선택/중복명/검색/요청·수주·견적 선택 | products 공개 함수; 문서별 add callback 유지 |
| kitSummary/kitNo/kitTitle/kitName/sizeFields/kitDiagram/kitTable/renderKits | KIT 목록·상세·편집·배치도·치수 | kits/view (실제 편집이 한 화면이라 추가 editor 파일 불필요) |
| frontend/app.js/customers/view.js | 기존 고객사 생성·연결 callback | 최신 products/kits 공개 목록/표/편집 callback 주입 |
| order.js | 발주 내부 모델 초안, toSpec/상태/수량; 제품 편집·선택 재사용 | 발주 규칙 유지, 공개 제품 호출 |
| sheet.js | 스냅샷 계산/문서 표/배치 수 계산 | #68 유지 |
| related.js | 문서 제품/모델 선택 및 사양 표시 | 선택은 products, 문서 연결/견적 행 추가는 유지 |
| mail.js | 관련 문서 검색/연결 | 제품/KIT 변경 없음, #70 유지 |

기존 rows/orders/estimates/quoteItems는 조립자가 소유한다. 제품과 KIT는 각 view의
단일 저장소로 이전하며 재조회 version 검사 이후 replace만 호출한다. 대화상자
DOM 골격은 index에 남겨 기존 dialog ID·포커스·미저장 이동/닫기 정책을 유지한다.
기존 테스트는 test_products, test_product_dialog, test_combo, test_kit_flow,
test_transactions, test_deletion, test_permissions, test_history, test_order,
test_related, test_customers(_browser), test_foundation(_browser), test_demo,
test_new_estimate/estimate/preview, contract 및 별도 14개를 포함한다.
실제 수집/실행 기준선과 이후 결과는 products-kits-validation에 기록한다.

## 최종 공개 인터페이스와 호출 방법

서버 products.service:
`list_products(db)` (기존 정렬 dict 목록), `dimensions/product_specs/product_name/product_note(data)`,
`insert_product(db, owner, name, specs, note, code=None, *, copy=False, authorize=None, record=None)`,
`write_product_fields(db, pid, values, action='edit', *, record=None)`,
`update_specs/save_size(db, data, *, record=None)`, `model_edits(product,before,spec)`,
`deletion_info(db,id,lock=False)` / `delete_product(db,id,count,record=None)`.
keyword-only 인자는 실제 함수 signature를 따른다.

서버 kits.service:
`parts/kit_snapshot(db,kid)`, `list_kits/list_combos(db)`, `validate_grid(cols,rows)` / `kit_size(data)`,
`create_product(db,data,owner,code=None,authorize=None,record=None)` (기존 제품+기본 KIT 생성 조립),
`save_kit(db,data,record=None)`, `save_combo(db,data,lock_open_quote=...,conflict=...,record=None)`,
`release_incomplete_combos(db,qid)`, `deletion_info(db,id,lock=False)` / `delete_kit(db,id,count,record=None)`.
기본 KIT 생성은 kits에서 products 공개 insert를 호출한다. products는 kits/app/Flask를
import하지 않는다. 양쪽 routes는 기존 save 어댑터를 주입받고 신규 Blueprint를 공통 factory에 등록한다.
API 경로·응답은 유지되며 새 Blueprint의 내부 endpoint 이름만 products/kits로 바뀐다.
Location은 기존 desk.index로 생성하여 접두사 계약을 유지한다.

HTTP 호출은 기존 app.require_change/record callback으로 보호한다. 서비스 직접 호출은
기존 샘플과 마찬가지로 호출자가 권한/이력 문맥을 소유한다. 일반 업무는 이미 문맥을
전달하는 app 호환 함수를 재사용하거나 동일 callback을 명시적으로 전달한다. 예:

```python
with db.transaction():
    # HTTP의 기존 연결 안에서 실행. 독립 연결이나 내부 commit을 만들지 않는다.
    app.write_product_fields(db, pid, validated_values)
    app.save_combo(db, payload)  # 기존 요청 잠금 후 kits 공개 함수 호출
```

프론트 products의 `createProductsView` 반환 객체:
`replace/all/get/table/label/ownerName/ownerLink/sizeText/uses/render/openEditor/find/findForEstimate/facts/specTable/nameKey/matches/requestPanel`.
편집 구현은 editor.js의 createProductEditor 한 곳에 있고
`openEditor({customer,request,order,item,copy=false,name=''})`는 종전 호출 계약을 그대로 사용한다.
요청은 quoteScreen의 add/create/used/onClose, 수주는 order.keep와 발주 초안 및 onClose를 주입한다.
제품 선택창의 `screen.onClose()`가 호출 화면의 초점 복귀를 담당한다. 제품 모듈은
수주 수량 입력이나 요청 화면 DOM을 직접 조회하지 않는다.
신규/수정/복사/잠금/조회 전용, same-name 선택, 검증 및 서버 오류의 입력 보존과
keepDrafts/load/취소·저장 후 복귀는 원래 구현을 이동했다.

프론트 kits의 `createKitsView` 반환 객체:
`replace(kits,combos)/all/get/combos/table/no/title/name/summary/diagram/render/arrayText/sizeText/comboCells/bindCombos`.
KIT와 조합 목록은 kits 안에만 보관한다. 배치 편집용 extra는 해당 편집 화면의 초안이다.
제품 목록은 products.all/get으로 읽고 수정하지 않는다. getter가 반환한 목록과 레코드는
소비자가 읽기 전용으로 취급한다. 배열의 filter/map으로 파생 표시만 만든다.
products의 KIT 표/조합/치수 표시 callback은 지연 호출되므로 생성 중 순환 초기화가 없다.
모든 import는 app → view, products/view → products/editor이고 kits → products는 주입 객체다.
common은 업무를 import하지 않는다. 신규 HTTP 조회나 브라우저 전역은 만들지 않았다.

## 유지 코드·임시 연결과 #67 인계

| 잔여 위치 | 이유 | 제거/인계 단계 |
|---|---|---|
| app 공개 products/KIT 이름 | 기존 테스트·samples·미이전 업무 import 호환. 모두 서비스 위임/재수출 | 공개 경로는 보존; 후속 업무는 서비스 또는 호환 함수 사용 |
| app.create_product/save_combo | 기본 KIT 복합 생성/기존 요청 잠금 callback 조립 | #67에서 요청 잠금 조립을 quote_requests로 이전 |
| app.update_item/prepare_models/write_models | 요청/수주의 소속·권한·잠금·복합 트랜잭션 | #67/#69에서 그대로 이전; 제품 변경은 products 공개 함수, 조합 정리는 kits |
| app.product_row/estimate_product | 견적 초안 잠금 및 sheet row 스냅샷 | #68 |
| app.catalog 및 index.readData | 견적/수주까지 포함한 통합 API와 오래된 응답 폐기 | #71 조립으로 이전, replace는 조립 전용 |
| index productPanel adapter/bindProducts/quoteScreen | 실제 표는 products.requestPanel, 조합 칸/이벤트는 kits. 요청 품목 추가/삭제와 미저장 초안 복귀는 요청 책임 | #67 quote_requests로 이동; 공개 products.openEditor/find 및 kits.bindCombos 연결 |
| index의 기존 products/kits binding 및 표시 wrappers | 미이전 classic 소비자가 기존 함수명 사용 | #67~#70 각 업무에서 주입, #71 불필요한 binding/wrapper 제거 |
| related/search의 최소 wrapper | 견적 행 삽입/사양 popover 및 검색 소비자 계약 | #68/#71; 검색·사양·제품 선택 구현은 products 한 곳 |
| order.js/related.js 문서 초안/선택 후 저장 | 문서 처리 규칙은 후속 범위 | #68/#69. 제품 창은 products.openEditor 한 곳 재사용 |
| index 공용 measure/fields/요청 표 CSS | 요청/수주/견적도 공유하며 업무 전용이 아님 | #71 실제 공용 스타일 정리 |

신규 업무 전용 제품 편집 스타일과 KIT composition/drawing 스타일만 별도 CSS로 이동했다.
원래 cascade 위치에 link를 넣고 나머지 공용/미이전 스타일 순서를 유지한다.
KIT 화면 안의 편집은 단일 함수이므로 빈 editor.js/queries.py를 만들지 않았다.
Docker 재귀 COPY 및 .dockerignore가 새 디렉터리를 포함하여 수정할 필요가 없다.
정적 파일은 5개 실제 신규 JS/CSS만 허용한다. Python·미등록 파일은 계속 404다.

## 최신 main 통합 (02f013c, #52)

후속 충돌 해결에서 main의 사양서·공정 기능을 유지했다. 공통 요청의
`connect/read_json/require_change/record`와 `Conflict/next_number`는 main의
backend.common 구현을 재수출한다. 같은 예외를 사양서와 기존 업무가 공유하며
제품/KIT Blueprint와 사양서/공정 Blueprint 및 실제 자산 허용 목록을 모두 등록한다.

main이 사양서와 제품에서 함께 쓰도록 확장한 `nameKey/matchesSpec` 검색 규칙을
search.js 한 곳에 유지하고 제품 view에 주입한다. 기존 products.nameKey/matches와
classic matchesProduct의 호출 계약은 유지한다. PSR/SILK 양면 표시 `bothSides`는
products 공개 순수 표시 함수로 제공하고 사양서 생성자에 전달한다. module 생성이
끝난 후에만 최초 navigation을 시작하므로 양쪽 화면이 준비된 자료를 사용한다.
