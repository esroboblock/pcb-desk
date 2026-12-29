# 메일 모듈

메일의 HTTP 경로와 삭제, 화면을 `backend/mail`과 `frontend/mail`로 나눈 기록이다(#70). 함께 쓰던 찾기와
찾기 창을 `frontend/common`으로 옮기고, index.html에 남아 있던 스크립트를 `frontend/app.js`로 옮겨
classic script를 모두 없앴다. 화면, HTTP 주소와 응답, 권한, 이력, 잠금 순서, DB는 바뀌지 않았다.
실행한 검사는 [검증 기록](mail-validation.md)에 있다.

## 맡는 것

| 자료와 일 | 주인 |
|---|---|
| 메일함, 본문, 첨부, 발송 요청의 HTTP 경로 | `backend/mail/routes.py` |
| 메일 삭제, 견적서와 수주에 메일을 잇는 것 | `backend/mail/service.py`. 문서를 잠그는 함수는 견적서와 수주가 넘긴다 |
| 태그의 추가·고치기·사용 여부, 메일에 붙이고 떼기 | `backend/mail/tags.py`. Flask를 쓰지 않고 이력을 남기는 함수를 넘겨받는다 |
| 직원 메일함의 조회 조건과 조회 | `backend/mail/search.py`. Flask를 쓰지 않는다. 오늘과 보고 업무일, 보고일의 구간, 근무일 달력은 `backend/common/workdays.py` |
| 메일의 저장과 읽기, 답장할 수 있는지 | `mail_store.py` |
| 바깥 메일의 등록, 발송 요청의 선점과 결과, 원본 대조 | `mail_sync.py` |
| 바깥의 분류 프로그램이 태그를 읽고 붙이고 떼기 | `mail_tags.py`. 규칙은 `backend/mail/tags.py`의 함수를 그대로 부른다 |
| 가상 메일, 첨부 미리 보기 | `virtual_mail.py`, `preview.py` |
| 메일을 견적요청으로 등록하기 | 견적요청. 메일을 잠그는 것은 `mail_store.lock_incoming`이 한다 |

mail_store.py, mail_sync.py, virtual_mail.py, preview.py는 저장소의 맨 위에 그대로 두고 한 줄도 바꾸지
않았다. 바깥의 수집·발송 프로그램이 `from mail_sync import register, claim, finish`로 부르고 README에도
그 이름으로 적혀 있다. 옮기고 이름만 이어 두면 `RetryConflict`가 두 클래스가 되어 바깥 프로그램이
예외를 놓칠 수 있다. 분류 프로그램은 `from mail_tags import Refused, active_tags, change_tags, mail_tags`로 부른다.
`Refused`는 화면이 409로 바꾸는 `Conflict`의 하위 클래스라 화면의 글과 응답은 그대로이고, 바깥에서는
`reason`과 `id`로 까닭을 구분한다. 함수의 인자와 기본값, 예외, 요청의 키와 차례는 test_mail_contract가 지킨다.

## 서버

| HTTP | 응답 |
|---|---|
| GET /messages/주소 | 메일함의 목록. 본문은 싣지 않는다 |
| GET /messages/주소/bodies | 찾을 때 쓰는 본문 |
| POST /messages/주소/번호 | 메일 하나. 직원이 읽은 것으로 표시한다 |
| GET /messages/주소/번호/첨부 | 내려받기. 뒤에 `/view`를 붙이면 미리 보기 |
| POST /messages/주소 | 보내기, 답장, 다시 보내기(`retry`), 원본 견주기(`compare`)와 잇기(`link`) |
| GET /messages/staff/overview, progress, requests, history | 직원 화면의 메일과 발송 요청 |
| GET /messages/staff/search | 조건에 맞는 메일 모두의 번호와 등록 여부마다의 수, 실제 기간. [아래](#조회-조건) |
| POST /tags | 태그의 추가(`add`), 고치기(`edit`), 사용 안 함(`deactivate`), 다시 사용(`activate`). 추가하면 번호를 `Tag-Id` 헤더로 알린다 |
| POST /mail-tags | 메일에 태그 붙이기(`add`)와 떼기(`remove`) |
| GET /data | 받은 메일의 목록 |
| GET·DELETE /records/mail/번호 | 공통 삭제 경로(desk.py)가 `deletion_info`, `delete_mail`을 부른다 |

주소는 직원(`staff`)이거나 가상 고객의 메일 주소다. 가상 고객은 `MAIL_DEMO`를 켰을 때만 열린다. 보내기,
다시 보내기, 원본 잇기, 삭제, 태그를 바꾸거나 붙이고 떼는 것은 메일(mail) 변경 권한을 본다. 견주기는 로그인한 사람이면 할 수 있다.

지켜야 하는 것
- 예외를 응답으로 바꾸는 차례. `LinkConflict`는 `RetryConflict`를 이어받으므로 먼저 잡아야 까닭을 알린다.
- 가상 메일을 쓰는지, 발신 계정이 무엇인지는 앱마다 다르므로 요청 때 `current_app.config`에서 읽는다.
- 실행 파일은 내려받기도 막는다. 미리 보기의 종류는 서버가 정하고 `nosniff`를 붙인다.
- 삭제는 메일을 잠그고 직원이 받은 메일인지, 이어진 견적요청·견적서·수주와 답장이 있는지 본다. 바깥 메일과
  가상 메일, 발송 요청이 답장하는 메일은 원문을 두고 직원 메일함에서만 뺀다.
- 태그는 overview의 응답에만 싣는다. `tags`는 태그 전부와 메일 수, `mail_tags`는 메일마다 붙은 태그의 번호다.
  목록을 읽는 `mail_store.messages()`에는 넣지 않으므로 가상 고객의 응답과 `/data`에는 태그가 없다.

### 조회 조건

조건의 판정은 `search.py` 한 곳에서 한다. 주소로 온 조건은 `from_address`가 아래의 구조로 바꾸고, `read_conditions`가
구조를 확인한다. 조건을 저장해 두었다가 다시 쓰거나 집계와 인쇄에 쓸 때도 같은 구조로 `search`를 부르면 같은 메일이 나온다.

| 구조 | 주소 | 뜻 |
|---|---|---|
| `direction`: `received`, `sent` | `box=mail`, `sent` | 받은 메일, 보낸 메일. 꼭 있어야 한다 |
| `words` | `q` | 띄어 쓴 낱말이 모두 든 메일. 보낸 사람, 주소, 고객사, 제목, 본문, 받는 사람, `#태그 이름`에서 찾는다 |
| `registered`: `false`, `true` | `state=미등록`, `등록 완료` | 견적요청으로 등록했거나 수주에 이은 메일이 등록 완료다 |
| `tags.all`, `tags.any` | `tags=1,4`, 여기에 `match=any` | 고른 태그가 모두 붙은 메일, 하나라도 붙은 메일. 둘을 함께 쓸 수 없다 |
| `tags.exclude` | `without=3` | 하나라도 붙은 메일을 뺀다. 이것만 쓸 수도 있다 |
| `tags.none`: `true` | `untagged=1` | 태그가 한 개도 없는 메일. 다른 태그 조건과 함께 쓸 수 없다 |
| `period.kind`: `today`, `report` | `period=today`, `report` | 오늘, [보고 업무일](../README.md#보고-업무일과-근무일-달력). 조회할 때마다 셈한다 |
| `period.kind`: `report`, `period.day` | `period=report&day=2026-12-28` | 고른 보고일의 구간. 언제 조회해도 같다. 쉬는 날은 고를 수 없다 |
| `period.from`, `period.to` | `from=2026-12-01&to=2026-12-28` | 시작일 0시부터 종료일 다음 날 0시 전까지 |
| `receipt`: `direct`, `cc` | `receipt=direct`, `cc` | 우리 주소가 참조에만 있으면 `cc`, 나머지는 모두 `direct`. 받은 메일에만 쓴다 |
| `replied`: `true`, `false` | `replied=yes`, `no` | 원문에 이어진 보낸 메일이 직원 메일함에 하나라도 있는지. 받은 메일에만 쓴다 |

- 서로 다른 조건은 모두 맞아야 한다. 없는 조건으로는 결과를 제한하지 않는다.
- 모르는 이름이나 값, 두 번 적은 이름, 함께 쓸 수 없는 조건, 없는 태그는 빼지 않고 까닭과 함께 400으로 거절한다. 빼고
  조회하면 더 많은 메일이 조건에 맞는 것처럼 보인다.
- 조건은 읽었지만 보고의 구간을 셈하지 못하면(쉬는 날, 공휴일을 모르는 해) 400에 `period`를 더 싣는다. 화면은 이것이 있으면
  나머지 조건을 둔 채 [조건]에서 기간만 고치게 하고, `period.next`(다음 근무일)가 있으면 그 보고로 가는 단추를 둔다.
- 태그는 번호로 고르므로 이름을 바꿔도 그대로다. 사용하지 않는 태그도 고를 수 있다.
- 기간은 받은 메일은 수신 시각, 보낸 메일은 발신 시각으로 본다. 시각이 없는 옛 메일은 기간을 고르면 빠지고, 나머지
  조건에 맞는 그런 메일의 수를 `undated`로 알린다.
- 우리 주소는 `MAIL_FROM`, 가상 메일함의 직원 주소, 그 메일을 가져온 계정(주소일 때)이다. 숨은 참조로 왔거나 참조
  칸이 없던 옛 메일은 참조로만 받았는지 알 수 없으므로 직접 수신으로 본다.
- 회신은 답장을 보낸 때를 가리지 않는다. 보내 달라고만 한 발송 요청은 회신이 아니다.
- 응답의 `ids`는 쪽을 나누지 않은 전부이고 목록과 같은 차례다. `counts`는 등록 여부만 빼고 나머지 조건에 맞는 수다.
  가상 고객의 주소에는 이 조회가 없다.

### 저장 필터

조회 조건에 이름을 붙여 저장하는 개인 필터는 `backend/saved_filters/`가 맡는다. 여러 업무가 함께 쓸 수 있도록 메일과 나누었고
지금의 조회 대상은 `mail` 하나다. 조건은 위의 구조 그대로 저장하며 저장할 때와 읽을 때 모두 `read_conditions`와 `check_tags`로 확인한다.
메일함뿐이고 다른 조건이 없는 것도 전체 조회가 되므로 두 때 모두 거절한다.

| HTTP | 하는 일 |
|---|---|
| GET /saved-filters/mail | 내 필터를 이름순으로. `id`, `name`, `version`, `conditions`. 읽을 수 없으면 `conditions` 대신 까닭(`problem`)을 싣고 나머지 필터는 그대로 보인다 |
| POST /saved-filters | 추가(`add`: `target`, `name`, `conditions`), 이름 고치기(`rename`), 조건 바꾸기(`update`), 삭제(`delete`). 추가한 뒤의 셋은 `filter`(번호)와 화면이 읽은 `version`을 함께 보낸다 |

- 소유자는 `identity.current_user().actor_id`다. 요청에 적힌 소유자는 보지 않는다. 남의 필터와 없는 필터는 글자까지 같은
  409(`missing`)로 답해 있는지도 알리지 않는다.
- 자기만 쓰는 설정이라 변경 권한을 보지 않고 업무 이력에도 남기지 않는다. `save()`에 권한의 영역을 주지 않는 곳은 여기뿐이고 test_permissions가 지킨다.
- 먼저 저장한 것이 있으면 나중의 저장과 삭제를 409(`stale`)로 거절한다. 저장한 뒤의 번호와 버전은 `Saved-Filter: 3-2` 헤더로 알린다.
  목록을 다시 읽어 알아내면 그 사이 다른 탭이 저장한 버전을 제 것으로 여길 수 있다. 값이 같으면 바꾸지 않고 버전도 그대로다.
- 받은 메일과 보낸 메일은 조건의 `direction`으로 나뉘고 조회 대상은 같으므로 둘 사이에서도 이름이 겹칠 수 없다.
- 결과로 나온 메일의 번호, 쪽, SQL은 저장하지 않는다. 오늘과 보고 업무일은 그대로 저장해 열 때마다 셈하고, 직접 지정한 기간과 보고일은 날짜로 저장한다.
- 고른 보고일이 쉬는 날인지는 저장할 때 보지 않고 조회할 때 알린다. 달력은 나중에 바뀔 수 있고, 회사의 달력이 고장 나도 목록은 열려야 한다.

삭제가 모두 각 업무의 서비스에 있으므로 `backend/desk.py`의 `RECORDS`에는 주소의 종류마다 이력에 적는 종류와
영향 조회, 삭제 함수를 잇는 표만 남았다.

## 화면

| 파일 | 하는 일 |
|---|---|
| `mail/view.js` | 메일함, 읽기, 쓰기, 첨부 창과 새 탭, 발송 요청, 원본 고르기. 직원과 가상 고객 화면이 함께 쓴다 |
| `mail/linked.js` | 견적서와 수주 아래의 연결된 메일, 견적요청에 펼쳐 두는 메일. `createLinkedMails`가 만든다 |
| `mail/list.js` | 직원 메일함의 목록과 조회 조건, 쪽 넘기기. `createMailList`가 만든다. 가상 고객의 목록은 `common/search.js`를 그대로 쓴다 |
| `mail/tags.js` | 메일 목록과 상세의 태그, 고르는 창, 태그 관리 화면(`#tags`). `createMailTags`가 만들고 직원 화면에만 있다 |
| `mail/guest.js` | 가상 고객 화면(guest.html)의 시작 |
| `mail/style.css` | 메일과 첨부 창의 스타일 |
| `common/search.js`, `common/search.css` | 목록의 찾기와 거르기, 낱말과 사양을 견주는 규칙, 조사 |
| `common/finder.js` | 제품, 견적서, 메일 찾기가 함께 쓰는 찾기 창 |
| `common/page.js` | 권한(`can`)과 글자 바꾸기(`safe`) |
| `common/navigation.js` | 지금 그린 화면의 주소(`shownHash`)와 주소 읽기(`route`, 끝에 남긴 조건은 `hashQuery`)를 더 맡는다 |
| `app.js` | 자료 읽기, 화면 그리기, 상태 메뉴, 저장한 뒤 다시 그리기, 메일에서 업무로 가는 단추 |

메일 화면이 다른 업무에서 읽는 것(관련 업무를 고르는 목록과 번호, 저장한 뒤 다시 그리기)은 app.js가
`connect`로 넘긴다. 가상 고객 화면은 넘기지 않으며, 그 화면에서는 이것을 쓰는 곳에 가지 않는다. 메일에서
업무로 가는 단추(`mailActions`)는 여러 업무를 함께 보므로 app.js에 있다.

지켜야 하는 것
- 목록에는 본문이 없다. 가상 고객의 목록과 견적서·수주에 이을 메일 찾기는 처음 찾을 때 본문을 한 번 읽고, 읽지 못하면 알린다.
- 직원 메일함의 조건은 화면에서 판정하지 않는다. 주소의 조건을 그대로 서버에 묻고 돌아온 번호의 메일만 보인다. 조건이 없을
  때만 묻지 않고 다 보인다. 메일을 이을 때의 찾기(`mailTexts`)는 서버의 찾기와 같은 곳을 보아야 하며 검사가 둘을 견준다.
- 칩은 서버가 돌려준 `conditions`로 만든다. 새 답을 기다리는 동안에는 앞의 목록과 칩을 두고 `aria-busy`로 알리며, 늦게 온 옛 답은
  버린다. 답을 받지 못하면 메일도 통수도 보이지 않는다.
- 답에 화면이 모르는 메일이 있으면 overview를 한 번 새로 읽은 뒤 다시 묻는다.
- 메일을 보내거나 원본을 이으면 같은 주소를 연 다른 탭에 알린다. 받은 탭은 메일함을 새로 읽는다. 답장을
  적고 있거나 거래 고객사를 고른 화면은 그대로 둔다. 알림은 `window.onhashchange`를 부르므로 이것을
  `addEventListener`로 바꾸면 안 된다.
- 태그를 저장한 뒤에는 overview만 읽고 상세의 태그 줄과 목록(`redrawList`)만 다시 그린다. 조건이 있으면 새로 묻고, 그 답까지 그린 뒤에 끝난다. 화면을 다시 그리면 고른 고객사와
  담당자, 스크롤이 사라진다. overview를 읽은 곳이 어디든 app.js가 `replace`로 태그를 넘기므로 다른 읽기에
  밀려도 옛 태그가 남지 않는다. 태그의 알림(`tags`)을 받은 탭도 태그만 새로 읽는다.
- 최근 발송 요청은 기다리는 것이 있을 때만 2초마다 상태를 묻고, 바뀌었을 때만 다시 읽는다.
- 첨부 창은 화면을 다시 그리지 않고 연다. 견적서와 수주에 적던 값과 펼친 메일이 남는다.
- 첨부에서 온 글자는 글자로만 넣는다.

## classic script가 없어진 뒤

- index.html에는 골격과 스타일, `app.js`를 부르는 한 줄만 있다. 화면의 자료와 상태는 window에 없다.
- 검사가 자료나 상태를 볼 때는 conftest의 `desk_value`와 `desk_wait`를 쓴다. 이미 떠 있는 `app.js`를 다시
  import해 그 화면의 것을 읽으며 새로 시작하지 않는다. `desk_wait`에 async 함수를 넘기면 늘 참으로
  읽혀 기다리지 않으므로 넘기지 않는다.
- 이 파일들은 같은 이름을 서로 전역으로 읽고 있어 하나씩 나누어 옮길 수 없었다. 그래서 한 커밋이다.

## 임시 연결의 정리

| 연결 | 결과 |
|---|---|
| app.js의 짧은 이름(`renderCatalog`, `kitNo`, `customerLink` 등) | 없앰. 각 업무의 공개 함수를 바로 부른다 |
| 삭제 창과 기록의 이름 | `frontend/records.js`로 옮김 |
| 통합 조회와 `RECORDS` | `backend/desk.py`로 옮김 |
| 창을 id로 읽던 `memoDialog` | 없앰. 견적서의 입력 표가 넘겨받는다 |
| app이 다시 내보내는 `MAILBOX_PATH`, `PostgresMailbox` | 남김. 검사가 읽는다 |
| 상태 메뉴 | 남김. 견적요청, 견적서, 수주가 메뉴 하나를 함께 쓴다. 업무는 `menu`로 넣을 것만 준다 |
