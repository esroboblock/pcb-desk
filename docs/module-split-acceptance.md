# 모듈 분리 전체 인수

#63의 최종 인수 항목마다 무엇으로 확인했는지 적는다. 분리를 시작한 기준은
[기준선](foundation-baseline.md)의 `75ef7c6`이고, 결과는 정리를 마친 커밋 `cb8b5d1`의 것이다. PostgreSQL 18,
Playwright와 Chromium을 썼고 자료는 모두 합성이다. 업무마다의 근거는 각 검증 기록에 있다.

## 결과

| #63의 인수 항목 | 확인한 것 | 결과 |
|---|---|---|
| 화면·조작·입력 보존·API 결과, 저장·수정·삭제·롤백·동시성·권한·이력 유지 | 전체 pytest, 요청 비교, 화면 비교 | 기본 789개와 따로 지정하는 14개 모두 통과. 비교 결과는 아래 '앞뒤 비교' |
| app.py는 앱 생성과 실행 | 아래 '남은 책임' | 1,679줄에서 221줄. SQL과 경로가 없다(test_architecture) |
| index.html은 화면 골격 | 같은 곳 | 1,703줄에서 145줄. 스크립트는 `app.js`를 부르는 한 줄이다 |
| 이전한 중복 구현과 임시 연결 제거 | 각 모듈 문서가 #71로 넘긴 연결을 하나씩 대조 | 아래 '정리한 임시 연결' |
| WSGI 앱 생성, 사용자·후보 제공자 | test_wsgi, test_identity, check_gunicorn | 통과 |
| 메일 공개 함수 | test_mail_contract, test_mail_sync, browser_sync | 통과. 네 파일은 한 줄도 바꾸지 않았다 |
| 하위 경로의 정적 파일과 API | test_base_path, test_foundation, `/next/`의 요청·화면 비교 | 통과 |
| 독립 실행, Docker | test_wsgi의 cli, `docker compose up --build`로 빈 볼륨에서 시작 | 네 서비스가 정상이고 화면이 열린다. `app.py`는 받을 수 없다(404) |
| 기존 데이터와 마이그레이션 | 0003·0009·0013·0015·0020에서 떠 둔 데모 DB를 되살려 끝까지 올린 뒤 GET 경로를 읽음. 빈 DB도 처음부터 올림. test_migrations | 모두 0020이 되고 서버 오류가 없다 |
| 주요 브라우저 흐름 | test_flow_browser | `/`와 `/next/`에서 메일로 견적요청을 만들고 견적서, 발주, 사양을 거쳐 공정 과정에서 찾기까지 한 번에 잇는다 |

되살린 DB에서는 메일함과 본문, 발송 요청, 견적서와 수주의 모델, 공정, 업무 여덟 가지의 삭제 영향을 자료마다
읽었다. 저장은 하지 않았고, 첨부 내려받기와 QR은 이 방법으로 읽지 않았다. 둘은 test_preview와
test_mail_browser, test_spec_page가 새 DB에서 확인한다.

test_flow_browser는 망가뜨린 사본 여섯(사양서가 모델을 옮기지 않음, 통합 조회에서 사양서가 빠짐, 고객사를 넘기지
않음, 이력을 남기지 않음, 견적요청으로 가는 연결이 틀림, 하위 경로를 무시함)에서 모두 떨어진다. 여섯씩 함께
되풀이한 96번은 모두 통과했다.

## 앞뒤 비교

업무마다의 비교는 각 검증 기록에 있다. 아래는 마지막 정리의 것이다.

| 비교 | 방법 | 결과 |
|---|---|---|
| 요청 | 메일까지 나눈 main과 서버를 정리한 `414d51f`에 `/`와 `/next/`로 2,033개씩. 고객사·제품·KIT의 삭제 266개가 들어 있다. 한 요청씩 보냈다 | 응답과 헤더, 바뀐 행, 이력, 마지막 DB, SQL의 차례가 모두 같다 |
| 화면 | 견적서까지 나눈 main과 `cb8b5d1`의 화면 1,030가지의 HTML, 입력값, 초점, 주소, 보낸 요청 | 지운 script 태그 자리의 빈 줄 말고는 모두 같다 |
| 화면의 갈무리 | 같은 1,030가지 | 두 장이 같은 글자 하나의 가장자리(8×4 픽셀)에서 많아야 19, 43장이 가장자리에서 2(255 가운데) 이하로 다르고 나머지는 같다 |

`cb8b5d1`이 서버에서 바꾼 것은 정적 파일의 허용 목록에 `records.js`를 더한 것뿐이다.

## 구조

test_architecture가 지킨다. 새 업무를 더하거나 의존을 바꾸면 이 검사와 문서를 함께 고친다. 순환, app.py의 SQL,
HTML의 스크립트, 화면끼리의 import를 넣은 사본 넷에서 떨어지는 것을 확인했다.

- service는 Flask를 부르지 않고, common은 업무를 부르지 않는다. 모듈 사이에 순환이 없고 하나씩 따로 불러올 수 있다.
- app.py에는 SQL과 경로가 없다. HTML에는 module script 하나만 있다.
- 업무 화면은 자기 폴더와 common만 import한다. 다른 업무의 함수는 `app.js`가 넘긴다.
- 업무 서비스의 의존은 아래와 같고 이 밖의 것은 없다.

| 업무 | 부르는 업무 |
|---|---|
| customers, mail, processes, products | 없음 |
| kits | products |
| specifications | processes |
| quote_requests | customers, kits, products |
| estimates | customers, kits, mail, products, quote_requests |
| orders | customers, kits, mail, products |

여러 업무를 함께 다루는 것은 `backend/desk.py`와 `frontend/app.js`다. 둘은 업무를 부르지만 업무는 둘을
부르지 않는다.

## 정리한 임시 연결

| 연결 | 결과 |
|---|---|
| app.py에 있던 통합 조회, 기록 삭제, 화면 파일의 경로 | `backend/desk.py`로 옮김 |
| 고객사·제품·KIT에 따로 적힌 삭제 순서 | 없앰. 모두 `documents.delete_document`를 쓴다 |
| app.py가 읽어 두기만 하던 import | 없앰 |
| app.js의 짧은 이름(`renderCatalog`, `kitNo`, `customerLink` 등) | 없앰. 각 업무의 공개 함수를 바로 부른다 |
| app.js의 삭제 창과 기록 이름 | `frontend/records.js`로 옮김 |
| 창을 id로 읽던 견적서의 입력 표 | 없앰. 만들 때 넘겨받는다 |
| 받기만 하고 쓰지 않던 인자와 스타일(`.orderLines`) | 없앰 |
| `.models`의 스타일 | `orders/style.css`로 옮김 |

업무마다의 대조는 [견적요청](quote-requests-module.md), [견적서](estimates-module.md), [수주](orders-module.md),
[메일](mail-module.md)의 '임시 연결의 정리'에 있다. [고객사](customers-module.md)와
[제품·KIT](products-kits-module.md)의 문서는 옮길 때의 기록이라 고치지 않았다. 두 문서가 #71로 넘긴 전역 이름과
이름을 바꾼 함수, 통합 조회는 위의 표와 메일을 옮길 때 모두 없어졌다.

## 남은 책임

| 파일 | 남은 것 |
|---|---|
| app.py | `create_app`(기준 경로, 사용자 제공자, 메일 방식 읽기, blueprint 등록), `main`, `StartupError`, 옛 이름 |
| backend/desk.py | 통합 조회 `/products`, 공통 삭제 경로 `/records`, HTML과 정적 파일의 허용 목록 |
| frontend/app.js | 자료 읽기, 화면 그리기, 업무 화면의 조립, 메일에서 업무로 가는 단추 |
| frontend/records.js | 기록의 이름, 상세 화면의 삭제 단추와 삭제 창 |
| index.html | 골격, 여러 화면이 함께 쓰는 스타일 |

일부러 남긴 것
- **app.py의 옛 이름.** `app.create_quote`처럼 담당 서비스를 부르는 짧은 함수다. 검사와 samples.py, 문서가 이
  이름을 쓰고, 저장소 밖에서 쓰는 곳이 있는지 확인하지 못했다. 구현은 서비스 한 곳에만 있다.
- **맨 위의 메일 파일 넷.** 바깥 프로그램이 이름으로 부른다([메일 모듈](mail-module.md)).
- **index.html의 스타일.** 표, 창, 인쇄 화면의 틀처럼 대부분 두 업무 이상이 쓴다. 견적서 양식(`.sheet`, `.paper`)처럼
  한 업무만 쓰는 것도 있지만, 규칙의 차례가 모양에 영향을 주므로 옮기지 않았다.
- **견적서 표의 계산.** 서버와 화면에 모두 있고 test_sheet_rules가 같은 표로 견준다.

## 확인하지 않은 것

- 동시에 들어온 요청의 앞뒤 비교. 동시성은 test_transactions, test_mail_sync, check_gunicorn이 확인한다.
- 실제 메일 서버와 운영 자료, 바깥에서 도는 수집·발송 프로그램.
- Chromium이 아닌 브라우저, 한글을 조합하는 중에 화면이 다시 그려질 때의 입력.
- 실제 QR 스캐너와 프린터.
