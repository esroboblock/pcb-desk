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
| POST product-specs | product/사양/note | 204 |
| POST product-size | product/width/height | 204 |
| POST kits | id?(없으면 생성)/name/cols/rows/width/height/items[{product,quantity}] | 201 Location #kits/id |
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
