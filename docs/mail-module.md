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

삭제가 모두 각 업무의 서비스에 있으므로 `backend/desk.py`의 `RECORDS`에는 주소의 종류마다 이력에 적는 종류와
영향 조회, 삭제 함수를 잇는 표만 남았다.

## 화면

| 파일 | 하는 일 |
|---|---|
| `mail/view.js` | 메일함, 읽기, 쓰기, 첨부 창과 새 탭, 발송 요청, 원본 고르기. 직원과 가상 고객 화면이 함께 쓴다 |
| `mail/linked.js` | 견적서와 수주 아래의 연결된 메일, 견적요청에 펼쳐 두는 메일. `createLinkedMails`가 만든다 |
| `mail/tags.js` | 메일 목록과 상세의 태그, 고르는 창, 태그 관리 화면(`#tags`). `createMailTags`가 만들고 직원 화면에만 있다 |
| `mail/guest.js` | 가상 고객 화면(guest.html)의 시작 |
| `mail/style.css` | 메일과 첨부 창의 스타일 |
| `common/search.js`, `common/search.css` | 목록의 찾기와 거르기, 낱말과 사양을 견주는 규칙, 조사 |
| `common/finder.js` | 제품, 견적서, 메일 찾기가 함께 쓰는 찾기 창 |
| `common/page.js` | 권한(`can`)과 글자 바꾸기(`safe`) |
| `common/navigation.js` | 지금 그린 화면의 주소(`shownHash`)와 주소 읽기(`route`)를 더 맡는다 |
| `app.js` | 자료 읽기, 화면 그리기, 상태 메뉴, 저장한 뒤 다시 그리기, 메일에서 업무로 가는 단추 |

메일 화면이 다른 업무에서 읽는 것(관련 업무를 고르는 목록과 번호, 저장한 뒤 다시 그리기)은 app.js가
`connect`로 넘긴다. 가상 고객 화면은 넘기지 않으며, 그 화면에서는 이것을 쓰는 곳에 가지 않는다. 메일에서
업무로 가는 단추(`mailActions`)는 여러 업무를 함께 보므로 app.js에 있다.

지켜야 하는 것
- 목록에는 본문이 없다. 찾는 말을 처음 적을 때 한 번 읽고, 읽지 못하면 알린다.
- 메일을 보내거나 원본을 이으면 같은 주소를 연 다른 탭에 알린다. 받은 탭은 메일함을 새로 읽는다. 답장을
  적고 있거나 거래 고객사를 고른 화면은 그대로 둔다. 알림은 `window.onhashchange`를 부르므로 이것을
  `addEventListener`로 바꾸면 안 된다.
- 태그를 저장한 뒤에는 overview만 읽고 상세의 태그 줄과 목록(`redrawList`)만 다시 그린다. 화면을 다시 그리면 고른 고객사와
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
