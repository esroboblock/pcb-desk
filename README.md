# QuoteDesk

Python 3.10 이상과 PostgreSQL 18을 사용합니다. 메일 송수신 프로그램을 별도로 연결할 수 있는 로컬 웹 앱입니다.

## Docker Compose로 데모 시작하기

Docker와 Compose가 실행 중인 환경에서 저장소 루트에서 다음 명령을 실행합니다. 로컬에 Python이나 PostgreSQL을 설치할 필요가 없습니다.

```sh
docker compose up
```

[http://127.0.0.1:8765/](http://127.0.0.1:8765/)를 엽니다. 포트가 사용 중이면 `.env.example`을 `.env`로 복사하고 `DEMO_PORT`를 변경하세요. PostgreSQL 18은 전용 볼륨에 저장되며 공유 유닉스 소켓으로만 접속합니다. 셸의 `DATABASE_URL`은 데모에 전달되지 않습니다.

### 예시 수주 등록

- 단일 제품은 한빛전자의 ‘제어 보드 PCB 조립 견적 요청’ 메일에서 한빛전자를 선택하고 견적요청을 등록합니다. 요청에서 [＋ 제품 등록]을 눌러 제품명 ‘제어 보드’, 층수 4, PCS 크기 100 × 80 mm, [ARRAY 없음]을 입력합니다. 견적서를 만들면 ARRAY `무`, KIT SIZE `100*80`인 한 줄이 들어갑니다. KIT에 200, 단가에 1,000을 적고 저장하면 공급가 합계는 200,000원입니다.
- 두 제품은 첫 화면의 ‘[혼합 키트]’ 메일에서 모아로보틱스를 선택하고 견적요청을 등록합니다. [제품 찾기]에서 등록된 제품 `MR-CTRL01`과 `MR-COM01`을 추가하고 ‘로봇 제어 보드’를 눌러 ARRAY를 2×1로 고칩니다. 두 제품을 체크해 [조합하기]를 누르고 KIT 사이즈에 180 × 40을 저장합니다. 견적서를 만들면 ARRAY `2종조합`과 KIT SIZE `180*40`이 합쳐진 칸으로 들어갑니다. PCS에 200과 100을 적으면 합쳐진 KIT 칸이 100이 되고, 두 줄에 단가 5,000원을 각각 입력하면 합계는 1,500,000원입니다.
- 단가를 모두 적고 [저장하고 완료]를 누른 뒤 [＋ 발주 모델 추가]에서 발주받은 제품과 수량을 적고 [수주 대기로 올리기]를 누릅니다.

수주 탭에는 견적과 발주의 순서가 다른 네 경우와 공정에 들어 있는 한 경우가 있습니다.

| 경우 | 고객사 | 들어 있는 것 |
|---|---|---|
| 견적 후 발주 | 한빛전자 | 견적 요청 메일, 견적요청, 발신한 견적서, 발주 메일. 표시 보드는 견적보다 수량이 늘었습니다. |
| 발주 | 다온시스템 | 발주 메일 한 통. 견적서가 없습니다. 신규 모델 하나가 제품 분석을 기다립니다. |
| 발주 후 견적 | 세림테크 | 발주하면서 견적서도 요청한 메일 한 통과 수주에서 만든 견적서 |
| 발주 후 견적 | 모아로보틱스 | 발주 메일과 견적서 요청 메일. 견적서는 수주 목록에서 직접 만들어 볼 수 있습니다. |
| 공정 진행 | 유진산업 | 발주 메일과 사양서 세 장. 회로, 도금, 드릴에 한 장씩 들어 있습니다. |

받은 메일 몇 통에는 `#견적요청`, `#발주요청`, `#납기문의`, `#긴급` [태그](#메일-태그)가 하나에서 셋까지 붙어 있습니다. 이 태그는 데모를 처음 만들거나 초기화할 때만 들어갑니다.

이미 쓰고 있는 데모에는 새 코드로 다시 시작한 뒤 공정 진행을 뺀 네 경우만 한 번 더할 수 있습니다. 있던 자료는 바꾸지 않고, 이미 더했으면 아무것도 하지 않습니다.

```sh
docker compose exec serve python samples.py
```

### 중지, 재시작과 초기화

`Ctrl+C` 또는 `docker compose down`으로 중지하고 `docker compose up`으로 다시 시작합니다. 코드를 변경했다면 `docker compose up --build`를 사용합니다. 볼륨에 샘플 입력 완료 여부가 기록되므로 삭제한 메일도 되살아나지 않습니다. `down -v`는 볼륨까지 삭제하므로 보존하려면 사용하지 마세요.

**초기화하면 데모에 추가한 수주와 모든 변경사항이 삭제됩니다.** 실행 중인 데모에서 웹을 중지하고 전용 DB 이름을 확인해 다음 명령을 실행합니다.

```sh
docker compose stop serve
docker compose run --rm --no-deps seed python demo.py reset --confirm pcb_demo
docker compose start serve
```

### 더미 메일 직접 넣기

실행 중인 데모의 DB에 메일을 직접 넣고 화면을 새로고침하면 받은 메일에 보입니다. 실제 고객이나 회사 정보 대신 가상 자료만 넣으세요.

| `mail`의 열 | 내용 |
|---|---|
| `sender` | 보낸 사람 이름. 필수 |
| `sender_company_id` | 발신 고객사의 `customer.id`. 비우면 미등록 발신자 |
| `title`, `body` | 제목과 본문 |
| `time` | 목록에 그대로 보이는 시각. `13:40`이나 `어제` 같은 글자 |
| `type` | 구분. `신규`, `반복`, `수정` 가운데 하나이거나 빈칸. 메일 화면에만 보이고 제품의 구분에는 쓰지 않습니다 |

```sh
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U pcb_demo -d pcb_demo <<'SQL'
INSERT INTO customer(name) VALUES ('가상전자') ON CONFLICT DO NOTHING;
INSERT INTO mail(sender, sender_company_id, title, body, time, type)
SELECT '홍길동', id, '센서 보드 재주문 견적 요청', E'지난번과 같은 사양으로 부탁드립니다.\n\n센서 보드 100개', '13:40', '반복'
FROM customer WHERE name='가상전자';
SQL
```

위의 초기화 명령을 실행하면 직접 넣은 메일과 고객사도 지워집니다.

### 개별 실행과 오류 확인

`docker compose up -d --wait db`로 DB만 준비한 뒤 아래 작업을 순서대로 개별 실행할 수 있습니다.

```sh
docker compose run --rm --no-deps migrate
docker compose run --rm --no-deps seed
docker compose up -d --no-deps serve
```

`docker compose ps -a`와 `docker compose logs db migrate seed serve`로 상태와 오류를 확인합니다. 일반 시작 시 `db`가 준비되고 `migrate`와 `seed`가 차례로 종료 코드 0을 반환해야 `serve`가 시작됩니다. 샘플 입력 실패 시 해당 트랜잭션이 취소됩니다. 원인을 해결한 뒤 `docker compose up --build`로 재시도하세요.

## 메일 연동

업무 화면은 PostgreSQL에 저장한 원문·첨부·메일함을 조회합니다. 외부 프로그램이 중지돼도 조회, 다운로드, 견적요청 등록, 견적서 연결을 계속할 수 있습니다. Desk는 발송 요청과 결과를 보관합니다. 계정 인증, 수집 일정과 동기화 위치, 실제 전송과 서비스 접수 확인은 외부 프로그램이 담당합니다. 수집이나 결과 확정용 HTTP 경로는 없습니다. 발송은 견적서의 [발신 기록]과 업무 상태를 변경하지 않습니다.

| 웹 서버 환경 | 가상 고객 | 직원 발송 |
|---|---|---|
| `MAIL_MODE=virtual` (기본), `MAIL_DEMO=0` (기본) | 차단 | DB 내부 가상 배달 |
| `MAIL_MODE=virtual MAIL_DEMO=1` | 허용 | DB 내부 가상 배달 |
| `MAIL_MODE=external`과 아래 세 값 | 차단 | 외부 프로그램용 대기 요청 저장 |
| `MAIL_MODE=off`, 잘못된 모드 또는 불완전한 외부 설정 | 차단 | 발송 불가 |

독립 실행의 기존 기본값을 유지합니다. 가상 고객 차단은 화면, API, 미리 보기와 다운로드에 모두 적용됩니다. Compose는 합성 데모용입니다. 외부 연동은 별도 DB에서 `alembic upgrade head` 후 아래처럼 실행합니다. 웹과 외부 프로그램에 같은 `DATABASE_URL`을 지정하고, 외부 프로그램에서 저장소 루트를 Python 모듈 검색 경로에 넣습니다. 설정 변경 후 서버를 다시 시작하고 작성 탭을 새로고침하세요.

```sh
export MAIL_MODE=external MAIL_SOURCE=sample MAIL_ACCOUNT=sales MAIL_FROM=sales@example.test
python app.py  # 또는 python app.py --base-path /next/ --port 8766
```

### 수집 프로그램에서 등록하기

```python
from datetime import datetime, timezone
from database import connect
from mail_sync import register

with connect() as db:
    mid = register(db, source="sample", account="sales", folder="Inbox", uid="item-7",
                   original_id="<sample-7>", in_reply_to="<sample-6>", refs=["<sample-6>"],
                   sender="문의자", sender_address="buyer@example.test",
                   recipients=["sales@example.test"], recipient_names=["영업팀"], cc=[], title="도면 문의", body="견적 부탁드립니다.",
                   sent=False, sent_at=datetime(2026, 12, 23, 1, tzinfo=timezone.utc),
                   received_at=datetime(2026, 12, 23, 1, 1, tzinfo=timezone.utc),
                   files=[("도면.txt", b"drawing")])
```

- `sent=False`는 받은 메일, `True`는 보낸 메일입니다. 수집기가 정리한 텍스트와 첨부 바이트를 저장합니다. MIME 해석과 HTML의 평문 변환은 수집기가 맡습니다. 주소록 등록은 필요 없습니다.
- `recipients`, `cc`, `refs`는 순서가 있는 문자열 목록(`list` 또는 `tuple`)입니다. 주소 하나도 `["buyer@example.test"]`처럼 전달하세요. 수신·참조 주소는 표시 이름과 따옴표를 뺀 일반 ASCII 주소로, 대화 참조는 공백이나 제어 문자가 없는 식별자로 전달합니다. 형식이 잘못되면 저장 전에 필드명을 포함한 `ValueError`가 발생합니다.
- `recipient_names`와 `cc_names`는 받는 사람과 참조의 표시 이름입니다. 넘기지 않아도 됩니다. 넘길 때는 주소와 같은 차례, 같은 수로 전달하고 이름이 없는 자리에는 빈 글자를 넣습니다. 수가 다르면 `ValueError`입니다. 제어 문자는 빈칸으로 바꾸고 200자까지 저장합니다. 같은 메일을 다시 등록할 때 이름은 비교하지 않으며, 저장된 이름이 없을 때만 채웁니다.
- 출처·계정·메일함·UIDVALIDITY·UID가 등록 키입니다. IMAP은 세대 문자열 `uidvalidity`를 함께 전달하세요. 영구 UID와 기존 복합 UID는 기본값인 빈 문자열을 사용합니다. 원본 Message-ID와 대화 참조는 선택 사항이며 자동 병합하지 않습니다. 시각은 시간대가 있는 값이나 `None`을 사용하세요. 재수집 때 현재 시각으로 바꾸지 마세요.
- 같은 키와 내용은 동시 호출도 같은 내부 정수 ID를 반환합니다. 발신자, 주소 목록, 방향, 제목·본문, 시각·헤더, 순서가 있는 파일명과 바이트가 달라지면 `mail_store.RetryConflict`가 발생합니다. 원문을 확인한 뒤 처리하세요. 파일명과 10 MiB 제한은 가상 메일과 같습니다. 잘못된 키·파일명은 `ValueError`, 크기 초과는 `OverflowError`, DB 오류는 psycopg 예외입니다. 등록 단위로 롤백하며 상위 트랜잭션이 있으면 그 커밋 후 동기화 위치를 전진시키세요.

### 분류 프로그램에서 태그 붙이기

메일을 분류하는 외부 프로그램은 [태그](#메일-태그)를 직원과 같은 규칙으로 붙이고 뗍니다. 수집 프로그램처럼 DB 연결을 넘겨 부르며 웹 주소는 없습니다. 아래는 위에서 등록한 `mid`를 분류하는 합성 예제입니다. 무엇을 붙일지 판단하는 일과 그 근거, 다시 분류할 때는 분류 프로그램이 정합니다.

```python
from database import connect
from mail_tags import Refused, active_tags, change_tags, mail_tags


def classify(text, tags):
    """분류 프로그램이 정합니다. 이 예제는 태그 이름이 글에 있는지만 봅니다."""
    return [tag["id"] for tag in tags if tag["name"] in text]


with connect() as db:
    tags = active_tags(db)
# 판단하는 동안에는 연결을 닫아 둡니다.
chosen = classify("도면 문의 견적 부탁드립니다.", tags)
try:
    with connect() as db:
        now = mail_tags(db, mid, lock=True)
        changed = change_tags(db, mid, add=[tag for tag in chosen if tag not in now["attached"] + now["removed"]])
        # 분류를 마쳤다는 기록도 여기에서 같은 연결로 남기면 태그와 함께 저장되거나 함께 취소됩니다.
    print("붙인 태그", changed["added"])
except Refused as error:
    print(error.reason, error.id)
```

- `active_tags(db)`는 새로 붙일 수 있는 태그를 `id`, `name`, `description`(적용 기준)으로 돌려줍니다. 이름은 바뀔 수 있으므로 태그는 ID로 다룹니다.
- `mail_tags(db, mid)`의 `attached`는 지금 붙은 태그, `removed`는 마지막 실제 변경이 떼기인 태그의 ID입니다. 직원이 뗐든 프로그램이 뗐든 `removed`에 들어가고, 누구든 다시 붙이면 빠집니다. 한 번도 붙지 않은 태그는 어느 쪽에도 없습니다. 둘 다 빈 목록이면 붙거나 뗀 태그가 없는 것이고, 읽지 못하면 예외가 납니다.
- `mail_tags(db, mid, lock=True)`는 그 메일의 태그를 바꾸는 다른 요청이 끝나기를 기다렸다가 최신 상태를 읽습니다. 그 뒤로 직원과 다른 프로그램의 태그 변경은 이 트랜잭션이 커밋되거나 되돌려질 때까지 기다립니다. 예제처럼 판단을 마친 뒤에 부르고 바로 `change_tags`까지 마쳐 커밋하세요. 메일마다 트랜잭션을 따로 쓰고, 모델의 답을 기다리는 동안에는 잠그지 마세요. 직원이 그 메일을 여는 것은 막지 않습니다.
- `change_tags(db, mid, add=[...], remove=[...])`는 여러 태그를 한꺼번에 바꿉니다. 실제로 바뀐 것만 `{"added": [...], "removed": [...]}`로 돌려주며, 이미 붙은 태그를 붙이거나 붙어 있지 않은 태그를 떼면 아무 일도 하지 않습니다. 하나라도 실패하면 이 호출에서 바꾼 것을 모두 취소합니다. 저장은 부르는 쪽이 커밋할 때 되고, 되돌리면 태그와 이력이 함께 취소됩니다.
- 뗀 태그를 다시 붙이는 것을 막지는 않습니다. 자동으로 되살리지 않으려면 예제처럼 `removed`에 있는 태그를 빼고 붙이세요. 다시 시도하거나 다시 분류할 때도 `mail_tags(lock=True)`부터 새로 읽습니다.
- 바꾼 것은 `system:mail-classifier`(메일 분류기)로 [업무 이력](#업무-이력)에 남습니다. 열려 있는 직원 화면에는 메일을 새로 읽을 때 보입니다.

| 오류 | 뜻 | 처리 |
|---|---|---|
| `Refused` · `no_mail` | 메일이 없거나 원문까지 지웠습니다. `id`는 메일 | 이 메일의 분류를 끝냅니다 |
| `Refused` · `deleted_mail` | 직원이 메일함에서 삭제했습니다. `id`는 메일 | 이 메일의 분류를 끝냅니다 |
| `Refused` · `no_tag` | 없는 태그를 붙이려 했습니다. `id`는 태그 | `active_tags`를 다시 읽고 판단합니다 |
| `Refused` · `inactive_tag` | 사용하지 않는 태그를 새로 붙이려 했습니다. `id`는 태그 | `active_tags`를 다시 읽고 판단합니다 |
| `ValueError` | ID가 정수가 아니거나, 목록이 아니거나, 같은 태그를 붙이면서 떼려 했습니다. `change_tags`와 `mail_tags(lock=True)`를 트랜잭션 없는 자동 커밋 연결이나 `READ COMMITTED`가 아닌 격리 수준에서 불렀습니다 | 부르는 코드를 고칩니다. 바뀐 것은 없습니다 |
| psycopg 예외 | DB나 이력 저장 오류 | 트랜잭션을 되돌리고 나중에 다시 부릅니다. 되풀이해도 연결과 이력은 늘지 않습니다 |

`Refused`의 메시지는 직원 화면의 안내이므로 `reason`과 `id`로 구분하세요.

### 발송 프로그램 연결하기

직원은 새 메일 또는 답장을 작성할 때 [관련 업무]에서 견적요청, 견적서, 수주 중 하나를 선택할 수 있습니다. 답장 대상의 견적요청이 있으면 기본 선택합니다. [외부 발송 요청]을 누르면 요청 UUID를 받습니다. [보낸 메일] 목록 위에 요청과 결과가 표시됩니다. 최근 25건에 대기·처리 중인 요청이 있으면 목록 화면에서 2초마다 변경 여부를 확인하고 바뀐 경우에만 요청 목록을 갱신합니다. 이전 요청을 확인하거나 수동 연결하려면 [전체 요청 보기]를 누르세요. 전체 목록에서는 자동 갱신을 멈춥니다. 나중에 [결과 새로고침]으로 원본 연결 여부를 확인하고 [원본 열기]와 업무 번호로 이동하세요. 원본은 수집해야 보낸 메일 목록에 나타납니다.

아래는 합성 요청 한 건을 이용한 예입니다. 발송 프로그램은 선점이 끝나면 이미 DB에 커밋된 `message_id`를 발신 Message-ID로 사용합니다. 서비스에서 SMTP 접수를 확인한 직후 결과를 기록합니다.

```python
from database import connect
from mail_sync import claim, finish, register, requests

with claim("sample", "sales") as job:
    if job:
        key, attempt = job["request_id"], job["attempt"]
        message_id = job["message_id"]
        # 합성 접수. 실제 전송에서는 이 Message-ID를 사용해 한 번만 전송합니다.
        finish(key, attempt, "success", result="합성 접수")

# 보낸메일함 수집기가 별도로 호출합니다. 아래는 새 메일의 합성 수집 자료입니다.
# 실제 수집에서는 UID, 헤더, 본문, 첨부를 모두 서비스에서 읽어 전달하세요.
if job:
    with connect() as db:
        mid = register(db, source="sample", account="sales", folder="Sent",
                       uidvalidity="12", uid="42", sent=True, original_id=message_id,
                       sender=job["sender"], sender_address=job["sender_address"],
                       recipients=job["recipients"], cc=job["cc"], title=job["title"],
                       body=job["body"], files=job["files"])
        item = next(r for r in requests(db) if r["request_id"] == key)
        assert item["state"] == "success" and item["mid"] == mid
```

- `claim`은 같은 출처·계정의 대기 요청 한 건 또는 `None`을 제공합니다. `job`에는 위 값들과 출처·계정, `parent`(내부 답장 대상 ID)가 있습니다. 답장의 `reply`에는 원문의 외부 키, `original_id`, `in_reply_to`, `refs`가 있습니다. 새 Message-ID와 구분하고 필요한 대화 헤더를 별도로 구성하세요. 보조 헤더는 사용하지 않습니다. 연동 프로그램이 추가한다면 불투명한 난수만 사용하세요.
- 발신 계정은 웹 인스턴스당 하나입니다. 직원 메일함에는 여러 계정의 수집 결과가 함께 보입니다. 외부 답장은 현재 `MAIL_SOURCE`와 `MAIL_ACCOUNT`에 속한 원문에만 허용합니다. 가상·과거 원문은 가상 모드에서만 답장할 수 있습니다. 이전 판의 대기 요청도 계정이 다르면 선점과 재시도를 차단합니다.
- `finish`는 모든 결과에서 `None`을 반환합니다. `requests(db)`는 성공 건도 포함하며 `mid`가 비어 있으면 미연결입니다. `requests(db, limit=25)`로 최근 25건만 조회할 수 있습니다. `register`는 대조 결과에 관계없이 저장한 원본의 내부 정수 ID를 반환합니다.

| 상태 | 처리 |
|---|---|
| 발송 대기 | 작업자가 없으면 대기를 유지합니다. 동일한 요청 UUID로 다시 제출해도 추가로 보내지 않습니다. |
| 처리 중 | DB 커밋 후 `with` 안에서 한 번 전송합니다. 트랜잭션 없이 전용 PostgreSQL 세션 잠금을 유지하므로 세션을 바꾸는 트랜잭션 풀링을 피하세요. |
| SMTP 접수 완료 | 접수가 확인됐습니다. 최종 배달은 별도입니다. 원본이 없으면 ‘원본 수집 대기’로 표시합니다. |
| 실패 | 미발송이 확실할 때만 `finish(key, attempt, "failed", result="거절")`을 호출합니다. 실패와 발신 원본이 함께 확인되면 접수 근거를 다시 확인하세요. 확정 실패 후 같은 발신 설정에서 [다시 발송]을 눌러야 대기로 돌아갑니다. 같은 출처·계정에 현재 시도의 Message-ID를 가진 발신 원본이 있으면 내용 차이나 UID 충돌로 연결되지 않아도 재시도를 차단합니다. 재시도 신청 뒤 다음 선점 전에 원본이 발견돼도 재발송을 보류합니다. 새 선점은 시도 번호와 Message-ID를 새로 부여합니다. |
| 결과 미확인 | 응답 유실 시 `finish(key, attempt, "unknown")`을 호출하거나 결과 없이 블록을 종료합니다. 강제 종료로 세션이 끊기면 다음 직원 화면 조회나 선점 때 감지합니다. 원본이 연결돼도 재전송하거나 성공으로 바꾸지 않습니다. 접수 근거를 확인한 후 같은 UUID·시도 번호로 `finish`에 성공 또는 확정 실패를 기록하세요. |

결과 저장 응답이 끊기면 먼저 DB 상태를 확인하세요. 확정된 요청이나 과거 시도에 대한 변경은 `RetryConflict`입니다. 외부 프로그램에서 요청 UUID·시도 번호별 서비스 접수 근거를 관리하세요. 외부 서비스의 중복 방지나 정확히 한 번 전송을 보장하지 않습니다. 웹 발송을 꺼도 기존 대기 요청은 처리할 수 있으므로 중지하려면 작업자도 멈추세요.

### 발신 원본 대조와 수동 연결

`register(..., sent=True)`가 `finish`보다 먼저 실행돼도 선점 때 저장된 현재 시도 키로 대조합니다. 수집·재수집과 결과 기록에서 같은 요청 행을 잠근 다음 별도 SQL로 후보를 다시 읽습니다. PostgreSQL 기본 격리 수준인 READ COMMITTED를 사용하세요. 같은 원본에 대한 연결은 DB 유일 제약으로도 보호합니다. 답장 연결은 출처·계정별 트랜잭션 잠금 아래 원문을 거슬러 올라가 순환을 차단합니다. 대조 중 오류가 나면 세이브포인트까지 되돌리고 경고를 남깁니다. 원본과 결과는 그대로 커밋할 수 있습니다. 같은 UID를 재수집하면 다시 대조합니다.

같은 출처·계정에서 Message-ID가 같은 발신 원본이 하나이고 발신 주소, 수신·참조 목록, 제목, 본문, 파일명·순서·바이트가 일치해야 자동 연결합니다. In-Reply-To가 있으면 답장 대상의 Message-ID와도 비교합니다. 다른 UID에 같은 키가 뒤늦게 나타나면 자동으로 만든 연결과 답장 관계만 해제합니다. 원본과 수동·기존 연결은 보존합니다.

키 누락·변경, 내용 차이, 직접 발신 등으로 미연결인 메일도 조회할 수 있습니다. [보낸 메일]에서 원본을 열고, [발송 요청 선택]에서 요청을 고르세요. 주소·제목·본문·첨부 중 다른 항목과 관련 업무를 확인하고 [원본 연결]을 누르세요. 저장 직전에 권한과 연결 가능 여부를 다시 확인합니다. 현재 외부 발신 설정과 일치하는 직원의 성공·미확인 요청만 가능합니다. 다른 시도의 키나 이미 연결한 항목은 다시 연결할 수 없습니다. 업무 참조는 요청에 두고 연결된 원본에서도 열 수 있습니다. 견적서의 편집용 메일 목록과 [발신 기록], 완료 판정은 그대로입니다.

### 기존 연동 전환과 보관

1. 웹과 작업자·수집기를 정지하고 진행 중인 시도를 확인합니다. DB를 백업하고 `alembic upgrade head`로 `0016 → 0017_sent → 0018_history`를 적용합니다. 외부 메일이나 요청이 있는 DB의 다운그레이드는 거부합니다.
2. 발송기는 `claim`의 새 키를 사용하고 기존 `finish` 호출에서 `folder`, `uid`와 반환 ID 의존을 제거하세요. 수집기는 실제 Message-ID를 `original_id`로 전달합니다. 기존 등록 키에 세대가 이미 포함됐다면 같은 표현을 유지하세요. 같은 항목을 새 형식으로 다시 등록하면 별개 UID로 취급합니다.
3. 기존 접수 원본과 연결된 메일 ID, 첨부, 업무와 요청 결과는 유지합니다. 기존 `collected=false` 항목은 같은 키와 내용으로 최초 수집할 때 헤더·시각을 보충합니다. 지난 시도의 키·실패 사유·시각은 추정하지 않습니다. 키가 없는 기존 미확인 건은 근거를 확인해 같은 시도를 확정하고 필요하면 수동 연결하세요.
4. 요청 자료(본문·Base64 첨부 포함)는 전송·명시적 재시도, 중복 제출 검사와 재대조를 위해 요청이 남아 있는 동안 유지합니다. 접수·연결 후에도 자동 삭제하지 않습니다. 시도 키에는 원문을 복사하지 않습니다. 참조한 업무를 기존 규칙에 따라 삭제하면 해당 바로가기만 없어집니다. 데모 초기화는 요청과 키도 함께 정리합니다.

직원은 기존 공용 `staff` 메일함 단위입니다. 개인 로그인이나 서비스 인증은 제공하지 않습니다. 접근이 통제된 환경에서만 사용하고 설정·헤더·발송 결과에 인증정보를 넣지 마세요.

### 외부 연동 재현

아래 테스트 절차의 `TEST_DATABASE_URL`과 Playwright, Chromium을 준비하고 `python -m pytest -q browser_sync.py`를 실행합니다. [browser_sync.py](browser_sync.py)는 임시 스키마에서 별도 웹 프로세스(18783 포트)를 띄웁니다. 합성 수집 → 첨부 확인 → 견적요청 등록 → 직원 답장 → 합성 접수와 수집 대기 확인 → 웹 중지 → 발신 원본 수집 → 발송을 끈 상태로 재기동 → 연결과 보낸 메일 한 건, 미확인 새 메일의 수동 연결을 루트와 `/next/`에서 검사합니다. 실제 서비스에는 접속하지 않습니다.

## 가상 메일함

기본값은 `MAIL_DEMO=0`입니다. 직원은 받은 메일과 보낸 메일을 보고 새 메일을 쓰거나 답장할 수 있습니다. 메일을 적다가 다른 화면으로 옮기거나 새로고침하거나 창을 닫으려 하면 먼저 묻고, 나가면 적던 글은 남지 않습니다. 찾기와 조건, 저장 필터의 저장은 적는 동안에도 묻지 않고 쓸 수 있습니다. **가상 고객 화면·API·다운로드는 서버를 `MAIL_DEMO=1`로 시작할 때만** 열립니다. 경로나 데모 DB 표식만으로 켜지지 않습니다. 전용 데모에서는 아래처럼 실행합니다.

```sh
MAIL_DEMO=1 docker compose up --build
```

직접 실행할 때는 전용 합성 테스트 DB를 준비하고 `alembic upgrade head` 후 `MAIL_DEMO=1 python app.py`를 실행합니다. 하위 경로에서는 아래의 별도 DB 준비 절차를 따르고 `MAIL_DEMO=1 python app.py --base-path /next/ --port 8766`으로 실행합니다. 데모 표식이 있는 DB의 하위 경로 사용 금지와 Compose 전용 초기화 조건은 그대로 적용됩니다. 빈 DB에서 견적요청까지 등록하려면 먼저 거래 고객사가 필요합니다.

1. 직원 화면의 [가상 고객]을 새 탭에 열고 합성 고객을 고르거나 이름과 주소를 입력한 뒤 [메일함 열기]를 누릅니다. [새 메일]에서 도면을 첨부해 직원 `desk@example.test`로 발송합니다.
2. 직원의 받은 메일에서 거래 고객사를 선택하고 등록합니다. 요청 번호를 확인하고 [답장]으로 추가 자료를 요청합니다. 주소가 없는 과거 메일은 답장할 때 합성 주소를 직접 입력합니다.
3. 고객이 받은 메일에 같은 파일명의 수정 도면과 사양서를 첨부해 답장합니다. 직원은 받은 메일에서 회신을 확인합니다. 이 회신은 메일 상세의 [기존 업무 연결]이나 견적의 [메일 찾기]로 견적에 이을 수 있습니다.
4. 요청 상세의 연결 메일을 누르면 그 자리에서 원문과 첨부가 펼쳐집니다. 제품을 저장해도 펼친 상태와 읽던 위치가 그대로입니다.
5. 첨부의 [미리보기]를 누르면 지금 화면 위에 창이 열립니다. 견적서에 적던 값은 그대로 남습니다.

가상 배달에서 모든 주소는 소문자 로컬 메일함 키로만 사용합니다. 받는 사람 한 명과 쉼표로 구분한 참조 주소에 배달하며 외부 전송은 없습니다. 같은 브라우저의 다른 탭에는 발송 사실만 알리고 각 탭이 자기 목록을 다시 조회합니다. 작성 중이거나 거래처를 직접 선택한 화면은 자동 갱신하지 않습니다. 다른 브라우저에서는 새로고침하세요.

- 인증이 없는 로컬 데모입니다. 메일함별 조회 범위는 로그인 권한을 대신하지 않습니다. 데모 사용자는 주소를 바꿔 다른 합성 고객을 선택할 수 있습니다. 합성 자료만 사용하고 외부에 공개하지 마세요. 고객 선택 목록은 브라우저의 경로별 로컬 저장소에 남으며 DB 초기화와 별개입니다.
- 메일당 원본 첨부 합계 **10 MiB**, Base64 포함 JSON 요청 **15 MiB**까지입니다. 파일명은 UTF-8 255바이트까지이며 경로 구분자와 제어 문자는 허용하지 않습니다. PostgreSQL `bytea`에 저장하며 내려받기와 미리 보기는 파일 ID와 메일함을 확인합니다. 발송 실패 시 현재 작성 화면에서 수정해 재시도할 수 있습니다. 새로고침하면 미발송 초안은 사라집니다.
- 응답이 유실되면 내용을 그대로 두고 재시도하세요. 이미 발송된 경우 기존 메일을 엽니다. 제목·본문·수신자·첨부 등이 달라졌다면 충돌을 알리고 작성 내용을 유지합니다. 변경본을 별도로 보내려면 [새 메일로 발송]을 누르세요.
- 직원이 가상 메일을 삭제하면 직원 메일함에서만 제거합니다. 견적을 접수한 원본 메일은 취소 후에도 지우거나 연결을 해제할 수 없습니다.

### 첨부 미리 보기

받은 메일, 보낸 메일, 견적요청의 연결 메일, 견적서의 연결된 메일에서 똑같이 보고 내려받습니다. 창에서 [새 탭에서 열기]를 누르면 그림을 원래 크기로 봅니다.

| 종류 | 이름 끝 | 보이는 것 |
| --- | --- | --- |
| PDF | pdf | 브라우저의 PDF 보기 |
| 그림 | png, jpg, jpeg, gif, bmp, webp | 그림 |
| 글자 | txt, csv, log | UTF-8, CP949, 표식이 있는 UTF-16. 앞 100,000자 |
| 엑셀 | xlsx, xlsm | 시트마다 값만 표로. 시트 8개, 400줄, 40칸 |

- 그 밖의 파일(xls, zip, dwg, html, svg 등)은 내려받기만 합니다. exe, bat, js 같은 실행 파일은 받지도 보지도 못합니다.
- 엑셀은 병합한 칸, 날짜와 시각, 백분율, 저장된 계산 값을 보입니다. 매크로와 수식은 실행하지 않습니다. 쉼표, 통화, 앞의 0 같은 숫자 서식과 글꼴, 색, 그림, 차트는 보이지 않습니다. 숨긴 시트는 빼고 숨긴 줄과 칸은 함께 보이며, 잘리거나 빠진 것이 있으면 알립니다.
- 첨부는 믿을 수 없는 파일로 다룹니다. 이름 끝으로 고른 종류와 파일 앞부분의 표식이 맞지 않으면 보여 주지 않습니다. 글자와 엑셀의 값은 HTML로 읽지 않습니다. 압축을 풀면 40 MiB가 넘거나 DTD가 든 엑셀 파일은 거부합니다. 바이러스 검사는 하지 않으므로 내려받은 파일은 따로 확인하세요.

## 메일 태그

직원 메일함의 받은 메일과 보낸 메일에 `#견적요청`, `#납기문의` 같은 태그를 붙여 나눕니다. 태그는 분류만 합니다. 붙이거나 떼도 견적요청, 견적서, 수주는 만들어지거나 바뀌지 않습니다.

- 메일 목록의 줄마다 붙은 태그가 보입니다. 메일을 열면 상세의 맨 위에도 보입니다. 태그 이름을 누르면 그 태그가 붙은 메일만 찾고, 옆의 [×]를 누르면 이 메일에서 뗍니다.
- 붙은 태그 옆에는 메일에 많이 붙은 태그 다섯 개 가운데 아직 붙이지 않은 것이 보입니다. 누르면 바로 붙습니다. 메일을 열 때 정하고 그 메일을 보는 동안에는 바뀌지 않습니다.
- [＋ 태그]를 누르면 사용 중인 태그가 모두 보입니다. 이름이나 설명으로 찾아 체크하면 붙고 풀면 떨어집니다. 바꿀 때마다 저장되고 창은 열려 있어 이어서 여러 개를 고를 수 있습니다. 저장하지 못하면 까닭을 알리고 저장된 상태로 되돌립니다.
- 태그를 바꾸면 목록에도 바로 보입니다. 태그로 거른 목록이면 조건에 맞지 않게 된 메일이 빠집니다. 찾던 말과 고르던 고객사, 읽던 메일은 그대로입니다. 저장하지 못하면 까닭을 알리고 저장된 태그를 다시 보여 줍니다.
- 메일 화면 위의 [태그 관리]에서 태그를 추가하고 이름과 설명을 고칩니다. 설명에 어떤 메일에 붙이는지 적어 두면 고를 때 함께 보입니다. 이름은 30자까지이고, 앞에 적은 `#`은 떼고 저장합니다. 대소문자나 띄어쓰기 개수만 다른 이름은 이미 있는 태그로 봅니다.
- 이름을 바꾸면 그 태그가 붙은 모든 메일에 새 이름이 보입니다. 저장하기 전에 몇 통인지 알립니다. 고치는 사이 다른 탭에서 붙이거나 떼면 그 수도 바뀝니다.
- 태그는 지우지 않고 [사용 안 함]으로 바꿉니다. 새로 붙일 수 없게 되고, 이미 붙은 메일에는 ‘사용 안 함’ 표시와 함께 남습니다. [다시 사용]을 누르면 다시 붙일 수 있습니다. 그사이 뗀 태그는 돌아오지 않습니다.
- 메일 권한이 없으면 태그를 보기만 합니다. 가상 고객 화면에는 태그가 보이지 않습니다.
- 외부의 [분류 프로그램](#분류-프로그램에서-태그-붙이기)도 같은 규칙으로 태그를 붙이고 뗄 수 있습니다. 직원이 붙인 것과 섞여 보이고, 직원이 뗄 수 있습니다.
- 메일을 삭제하면 태그의 메일 수에서 빠집니다. 추가하고 고치고 붙이고 뗀 것은 [업무 이력](#업무-이력)에 남습니다.

## 별도 PostgreSQL DB로 실행하기

PostgreSQL 서버를 시작하고 접속할 계정에 빈 DB를 준비합니다. 아래 예시는 현재 사용자로 로컬 PostgreSQL에 접속할 수 있고 DB 생성 권한이 있는 경우입니다. 이미 빈 DB가 있으면 `createdb`를 생략하고 `DATABASE_URL`을 해당 DB에 맞게 지정하세요.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
createdb pcb_desk
export DATABASE_URL='postgresql:///pcb_desk'
alembic upgrade head
```

마이그레이션은 업무 테이블을 빈 상태로 만듭니다. 여러 번 실행해도 샘플이 추가되지 않습니다. 기존 SQLite 파일을 읽거나 삭제하지 않습니다. 데모 자료 입력과 초기화는 Compose 전용 DB에서만 실행합니다. 현재 빈 DB에서는 받은 메일이 0건으로 표시됩니다.

`0013`은 견적요청에 적었던 요청 수량, 생산 판정, 생산 불가 사유를 지웁니다. `0012`로 되돌려도 이 값은 돌아오지 않으므로 필요하면 올리기 전에 DB를 백업하세요. 견적서와 수주의 내용은 바뀌지 않습니다. 견적요청이 있는 견적서에는 그 메일을 이으며, 되돌리면 그 연결과 거기에 적은 메모가 지워집니다.

`0014`는 수주에 상태와 번호, 업무 메모, 이어진 메일을 더합니다. 기존 수주는 모두 등록 상태가 되고 보이던 번호(`SO-0001`)를 그대로 씁니다. 새 번호로 등록했거나 견적서가 없는 수주, 취소했거나 메모·메일이 있는 수주는 `0013`에 옮길 수 없으므로 하나라도 있으면 되돌리지 않고 멈춥니다.

`0015`는 수주를 모델마다 한 줄로 옮깁니다. 견적서 표를 복사한 수주는 별도 비용을 뺀 줄마다, 키트 수주는 품목마다 모델이 됩니다. 숫자로 읽을 수 없는 층수, 두께, 크기, ARRAY와 수량은 비웁니다. 등록한 수주는 대기, 취소한 수주는 취소가 됩니다. 원래 표와 키트 품목, 금액은 지우지 않고 DB에 남기지만 화면에는 나오지 않습니다. 모델이 없는 이전 수주는 수주 목록 위에서 열 수 있습니다. 모델을 더하거나 바꾼 뒤에는 `0014`로 되돌릴 수 없어 되돌리기를 멈춥니다.

`0015` 적용 전에는 새 코드로 `alembic upgrade head`를 실행하면 됩니다. 이미 `0015`를 적용한 DB는 숫자 해석 규칙이 바뀌어도 다시 변환하지 않습니다. 잘못된 쉼표가 있던 층수·수량과 미정 수량은 발주 당시의 원문(`sales_order.sheet`)과 이후 수정 내역을 대조해 확인된 값만 고치세요. 수량이 미정이면 입력하고 저장하기 전까지 투입할 수 없습니다. 원문을 새 규칙으로 해석한 결과가 기존 모델과 다르면 `0014`로 되돌리기도 중단됩니다.

`0016`은 `0013`에서 갈라진 수주(`0014`, `0015`)와 외부 메일(`0014_mail`)을 하나로 잇습니다. 테이블은 바꾸지 않습니다. 어느 쪽까지 올린 DB든 `alembic upgrade head`로 나머지를 채웁니다. 외부 메일을 더하기 전의 `0015`로 되돌리려면 `alembic downgrade 0015` 다음에 `alembic downgrade 0014_mail@0013`을 실행합니다.

`0017`은 사양서를 둘 곳을 만들고 발주 모델에 사양서 번호를 잇습니다. 저장한 사양서가 있으면 `0016`으로 되돌리지 않고 멈춥니다. 사양서를 삭제하면 되돌릴 수 있습니다.

`0018`은 공정에서 찍은 기록과 뺀 기록, 사양서가 지금 있는 공정을 둘 곳을 만듭니다. 이전 자료는 바꾸지 않습니다. 찍은 기록이 하나라도 있으면 `0017`로 되돌리지 않고 멈춥니다.

`0017_sent`는 `0016`에서 갈라져 발송 결과와 발신 원본을 잇는 열과 테이블을 더합니다. 자세한 내용은 [기존 연동 전환과 보관](#기존-연동-전환과-보관)에 있습니다.

`0019`는 사양서와 공정(`0017`, `0018`)을 발신 원본 연결(`0017_sent`)과 잇고, `0020`은 거기에 [업무 이력](#업무-이력)의 `0018_history`를 잇습니다. 둘 다 테이블은 바꾸지 않습니다. 어느 쪽까지 올린 DB든 `alembic upgrade head`로 나머지를 채웁니다. 한쪽만 되돌리려면 다음 가운데 하나를 실행합니다. 남길 자료가 있으면 까닭을 알리고 아무것도 바꾸지 않습니다.

- `alembic downgrade 0018@0016`: 사양서와 공정을 되돌려 `0018_history`가 됩니다. 저장한 사양서나 찍은 기록이 있으면 멈춥니다.
- `alembic downgrade 0018_history@0017_sent`: 업무 이력을 되돌려 `0019`가 됩니다. 이력이 한 건이라도 있으면 멈춥니다.
- `alembic downgrade 0017_sent@0016`: 발신 원본 연결과 그 뒤의 업무 이력을 되돌려 `0018`이 됩니다. 수집한 외부 메일이나 발송 요청, 이력이 하나라도 있으면 멈춥니다.

`alembic downgrade 0019`처럼 `@` 없이 한쪽을 적으면 `0034`, `0033`, `0032`, `0031`, `0030`, `0029`, `0028`, `0027`, `0026`, `0025`, `0024`, `0023`, `0022`, `0021`, `0020`만 풀려 버전이 둘로 남고 웹이 실행되지 않습니다. 이때는 `alembic upgrade head`로 다시 잇습니다.

`0021`은 견적요청에 취소 사유를 더하고, 제품과 발주 모델에서 쓰지 않는 SILK 방식을 저장한 값까지 지웁니다. SILK TOP/BOT의 색은 그대로입니다. 전에 취소한 견적요청의 사유는 비어 있습니다. 지운 값은 되돌려도 돌아오지 않으므로 필요하면 올리기 전에 DB를 백업하세요. 이미 올린 DB를 `0020`이나 그 앞으로 되돌리면 적어 둔 견적요청의 취소 사유도 묻지 않고 지워집니다. 위의 한쪽만 되돌리는 명령도 `0021`을 함께 풀므로 같습니다.

`0022`는 발주 모델에 [제품 분석](#제품-분석)을 마쳤는지를 더합니다. 이미 올라가 있는 모델은 분석을 받지 않고 그대로 대기나 투입입니다. `0021`이나 그 앞으로 되돌리면 분석 중이던 모델은 묻지 않고 대기가 되고, 모델마다 분석을 마쳤다는 기록도 사라집니다. 다시 올려도 돌아오지 않으므로 필요하면 되돌리기 전에 DB를 백업하세요. 사양과 수량, 업무 이력은 그대로입니다. 위의 한쪽만 되돌리는 명령도 같습니다.

`0023`은 사양서에 회수한 시각과 사유, 멈춘 공정을 더합니다. 이미 있는 사양서는 회수하지 않은 것으로 둡니다. 회수한 사양서가 있으면 `0022`나 그 앞으로 되돌리지 않고 멈춥니다.

`0024`는 견적서를 완료할 때의 제품 사양을 리비전과 함께 저장할 곳을 더합니다. 이미 완료한 리비전은 비워 둡니다. `0023`이나 그 앞으로 되돌리면 저장한 사양은 묻지 않고 지워지고 다시 올려도 돌아오지 않습니다. 견적서와 발주의 내용은 그대로입니다.

`0025`는 한 번 쓴 작지번호를 남길 곳을 만듭니다. 지금 있는 사양서의 번호와, 저절로 붙인 번호를 날짜마다 1번부터 마지막 순번까지 넣으므로 전에 삭제한 사양서의 번호도 다시 쓰지 못합니다. 되돌리면 남겨 둔 번호가 지워지고 다시 올리면 같은 방법으로 넣습니다. 이때 직접 적었거나 다른 형식으로 만든 뒤 삭제한 사양서의 번호는 알 수 없어 들어가지 않습니다.

`0026`은 다른 사람이 사양서에 넣고 있는 수주 모델을 잠시 적어 둘 곳을 만듭니다. 몇 분 동안만 쓰는 기록이라 되돌려도 잃는 자료가 없습니다.

`0027`은 견적요청으로 만든 견적서에 그때 견적요청에 있던 제품을 기록합니다. 이미 있는 견적서에는 견적서와 리비전의 줄에 이어진 제품, 이전 키트 견적서의 품목에 적힌 제품을 넣습니다. 그런 제품이 없으면 비워 두므로 그 견적요청의 제품은 다음에 신규로 발주할 때 제품 분석을 받습니다. 되돌리면 기록이 지워지고 다시 올리면 같은 방법으로 채웁니다.

`0028`은 고객사의 [담당자](#고객사-담당자)를 저장할 곳을 만듭니다. 전에 올린 견적요청과 발주의 메일에서 채우지 않으므로 처음에는 비어 있습니다. `0027`이나 그 앞으로 되돌리면 저장한 담당자는 묻지 않고 지워지고 다시 올려도 돌아오지 않으므로 필요하면 되돌리기 전에 DB를 백업하세요.

`0029`는 [고객사를 화면에서 추가하고](#고객사-추가) 이름을 고칠 수 있게 합니다. 대소문자나 띄어쓰기 개수만 다른 고객사 이름이 이미 있으면 합치지 않고 몇 가지인지 알리고 멈춥니다. 이름을 고치거나 쓰지 않는 고객사를 지운 뒤 다시 올립니다. 되돌려도 추가한 고객사와 고친 이름은 그대로입니다.

`0030`은 담당자에 전화번호를 더하고, 메일 주소가 없는 담당자를 받고, 견적요청과 발주에 [담당자](#고객사-담당자)를 잇습니다. 전에 올린 견적요청과 발주에는 잇지 않습니다. `0029`나 그 앞으로 되돌리면 전화번호와 연결은 묻지 않고 지워지고 다시 올려도 돌아오지 않습니다. 메일 주소가 없는 담당자가 있으면 몇 명인지 알리고 되돌리지 않습니다.

`0031`은 메일을 분류하는 [태그](#메일-태그)와 메일에 붙인 태그를 저장할 곳을 만듭니다. 처음에는 등록된 태그가 없고 기존 메일과 업무 자료는 바뀌지 않습니다. `0030`이나 그 앞으로 되돌리면 등록한 태그와 메일에 붙인 태그는 묻지 않고 지워지고 다시 올려도 돌아오지 않습니다.

`0032`는 메일의 조회 조건에 이름을 붙여 저장하는 개인 필터를 저장할 곳을 만듭니다. 처음에는 비어 있고 기존 메일과 태그, 업무 자료는 바뀌지 않습니다. `0031`이나 그 앞으로 되돌리면 모든 사람이 저장한 필터가 묻지 않고 지워지고 다시 올려도 돌아오지 않습니다. 필터로 보던 메일과 태그는 그대로입니다.

`0033`은 견적서의 [발신 기록을 되돌린](#견적서-상태와-리비전) 시각과 사유를 저장할 곳을 만듭니다. 처음에는 비어 있고 이미 남긴 발신 기록은 바뀌지 않습니다. 되돌린 기록이 있으면 몇 건인지 알리고 `0032`나 그 앞으로 되돌리지 않습니다.

`0034`는 견적요청 품목에 제품 사양을 복사합니다. 발행 당시 자료로 특정할 수 없는 사양은 [확인 목록과 복원 절차](ENTITIES.md)를 참고하세요. 되돌리면 품목별 사양이 사라지므로 먼저 백업합니다.

`0035`는 품목별 분석 결과와 승계 근거를 보존합니다. `0036`과 `0037`은 아래 순서로 나눠 적용합니다.

1. 웹과 메일 수집기 등 쓰기 작업을 중지하고 `pg_dump -Fc -f before-quotes.dump "$DATABASE_URL"`로 백업합니다. 별도의 빈 복구용 DB에 `pg_restore --exit-on-error --no-owner -d "$RESTORE_DATABASE_URL" before-quotes.dump`를 실행해 복구 가능 여부를 확인합니다.
2. `alembic upgrade 0036`으로 견적을 통합합니다. [자료 대조 기준](ENTITIES.md#견적-통합과-상태)에 따라 구 번호·견적서 ID·발행본·발주·메일·이력을 대조합니다. 이 단계에서는 쓰기를 재개하지 않습니다.
3. 대조가 일치할 때만 `alembic upgrade 0037`을 적용합니다. 이 단계에서 이전 견적서 표를 제거합니다. 차이가 있으면 중단하고 백업 복구본에 종전 코드를 연결해 확인합니다. 새 자료를 받기 시작했다면 별도로 보존하고 복원 대상과 대조해야 합니다. 여러 발신 기록을 하나만 저장하던 이전 구조로 무손실 변환할 수 없는 경우가 있습니다.

전환 전에 열어 둔 탭은 새로고침하고 견적을 다시 선택하세요. 옛 견적서 ID와 통합 견적 ID가 다른 고객사에서 같은 값일 수 있습니다. 양식·상태·연결 메일·키트 가격을 저장하거나 견적을 복사할 때, 견적을 참조해 발주 모델을 저장하거나 메일을 보낼 때는 `X-Quote-Identity: unified-v1` 헤더가 필요합니다. 현재 화면은 이 헤더를 보냅니다. 서버는 헤더가 없거나 값이 다르면 409로 거절합니다. 옛 요청에 헤더만 추가해 재시도하면 안 됩니다.

`0038`은 기존 발행본을 보존하고 저장한 초안의 가격만 품목·조합별로 옮깁니다. 쓰기 중지 상태에서 0037 백업을 별도 DB에 복원해 확인하고 `alembic upgrade 0038`을 실행합니다. [수량별 가격 대조 절차](ENTITIES.md#수량별-가격)로 품목·행 수와 합계를 확인하세요. 이관 직후 변경이 없으면 `alembic downgrade 0037`로 원문을 복구할 수 있습니다. 이후에 작성한 자료가 있어 하향이 거절되면 별도로 보존하고 백업 복구본과 대조합니다.

`0039`에서 재분석 판단과 가격 확인 대상을, `0040`에서 수주 품목이 참조한 발행 가격을 기록합니다. 0038 확인 후 별도 복구본에서 먼저 `alembic upgrade 0039`와 `alembic upgrade 0040`을 차례로 실행하세요. [재분석 대상](ENTITIES.md#영업-사양-변경과-재분석)과 [가격 연결·확인 목록](ENTITIES.md#발주-모델)을 대조합니다. 하향 이관으로 보존할 수 없는 기록이 있으면 작업을 중단합니다. 백업 복구본에서 변경 내역을 대조한 뒤 전환하세요.

`0041`은 메일에 받는 사람과 참조의 표시 이름을 저장할 칸을 더합니다. 이미 있는 메일의 내용은 바꾸지 않고 이름은 비워 둡니다. `0040`이나 그 앞으로 되돌리면 저장한 이름은 묻지 않고 지워집니다.



`0043`은 고객사와 담당자의 사용 여부와, 견적과 수주에 남길 당시의 거래처를 더합니다. 있던 업무에는 전환할 때의 고객사명과 담당자 정보를 채웁니다. 접수할 때의 값은 알 수 없습니다. 사용 중지한 고객사나 담당자가 있으면 `0042`로 되돌리지 않고 멈추며, 되돌리면 업무에 남긴 거래처는 지워집니다.

## 웹 실행

독립 실행과 외부 WSGI 서버는 모두 `app.py`의 Flask 팩터리 `create_app(base_path="/")`를 호출합니다. 모듈을 불러올 때는 포트를 열거나 DB에 연결하지 않습니다. 팩터리가 `DATABASE_URL`로 스키마를 읽기 전용으로 확인한 뒤 연결을 닫고, 업무 요청마다 새 연결을 엽니다. 마이그레이션과 샘플 입력은 별도 단계입니다. 워커를 시작하거나 다시 띄워도 메일 수집이나 발송을 실행하지 않습니다.

두 실행 방식 모두 [메일 연동](#메일-연동)의 `MAIL_MODE`, `MAIL_DEMO`, `MAIL_SOURCE`, `MAIL_ACCOUNT`, `MAIL_FROM`을 앱 생성 시 읽습니다. 설정을 바꾸면 모든 워커를 다시 시작하세요. 하위 경로에는 Compose 데모 DB를 사용할 수 없습니다.

### 독립 실행

가상 환경과 `DATABASE_URL`이 설정된 셸에서 다음 중 한 명령을 실행합니다. 로컬 개발과 데모용 Werkzeug 서버를 사용하며 디버거와 자동 재시작은 꺼져 있습니다. 기본 주소는 [로컬 웹](http://127.0.0.1:8765/)입니다.

```sh
python app.py
# 또는 하위 경로
python app.py --host 127.0.0.1 --port 8766 --base-path /next/
```

초기화가 필요하다는 메시지가 나오면 같은 DB에 `alembic upgrade head`를 실행한 뒤 웹을 다시 시작합니다. 웹 시작과 재시작만으로는 스키마나 업무 데이터가 변경되지 않습니다. 문서 등록 일시는 PostgreSQL 세션 시간대로 표시합니다.

### 외부 WSGI 서버로 실행

여러 프로세스로 요청을 처리하려면 Gunicorn을 별도로 설치합니다. 독립 실행과 Compose에는 필요하지 않습니다.

```sh
python -m pip install gunicorn
# 루트
gunicorn --workers 2 --bind 127.0.0.1:8765 'app:create_app()'
# 또는 하위 경로
gunicorn --workers 2 --bind 127.0.0.1:8766 'app:create_app(base_path="/next/")'
```

기준 경로는 팩터리 인자로 한 번만 지정합니다. 위 하위 경로 예시에서는 `http://127.0.0.1:8766/next/`를 엽니다. 프록시는 접두사를 제거하지 않고 전달합니다.

### 외부 사용자 식별

위 명령과 Docker Compose처럼 두 제공 함수 인자를 모두 생략하면 독립 실행입니다. 로그인 없이 `standalone`(기본 사용자)이 여덟 영역의 전체 권한을 가집니다. WSGI 서버, 경로, 메일 모드는 사용자 정책을 선택하지 않습니다. 통합 실행에서는 반드시 `user_provider`를 지정하세요. 후보 함수만 지정하거나 어느 인자든 명시적으로 `None` 등 호출할 수 없는 값을 주면 앱 생성이 실패합니다.

다음은 앞단 인증 미들웨어가 요청별 WSGI 환경에 인증 결과와 후보 조회 함수를 넣는 경우입니다. 외부 시스템이 계정 관리, 인증, 권한 배정과 후보 선정을 담당합니다. 브라우저가 보낸 헤더·폼·쿼리의 사용자명이나 권한을 신뢰하지 마세요.

```python
from flask import request
from app import create_app
from identity import Actor, Candidate

def identify():
    person = request.environ.get("example.principal")
    if person is None:
        return None
    return Actor(person.id, person.name, person.permissions)

def candidates(user):
    lookup = request.environ["example.assignees"]
    return [Candidate(p.id, p.name) for p in lookup(user.actor_id)]

application = create_app("/next/", user_provider=identify, candidate_provider=candidates)
```

- Desk 화면·정적 파일·API 요청마다 인자 없는 동기 함수 `user_provider()`를 한 번 호출합니다. `None`은 미인증(401), 예외나 잘못된 반환값은 연동 오류(503)입니다. 모두 업무 처리 전에 거부하며 기본 사용자로 대체하지 않습니다. 접두사 리디렉션과 경로 밖 요청은 기존대로 처리합니다.
- `Actor(actor_id, display_name, permissions)`의 ID는 외부에서 변경하거나 재사용하지 않는 문자열입니다. 개인 저장 필터의 주인도 이 ID로 정하므로 ID가 바뀌면 저장한 필터가 보이지 않습니다. 표시 이름은 변경할 수 있습니다. 두 값 모두 비어 있거나 앞뒤 공백·제어 문자가 있으면 거부합니다. 외부 사용자와 후보는 독립 실행 전용 ID인 `standalone`과 자동 작업 전용인 `system:` 접두사를 쓸 수 없습니다.
- 권한은 고객사 `customers`, 제품·KIT `products`, 견적요청 `quotes`, 견적서 `estimates`, 수주 `orders`, 사양서 `specifications`, 공정 `processes`, 메일 `mail`의 부분집합입니다. `set` 또는 `frozenset`을 전달하며 요청에서는 불변 집합으로 읽습니다. 빈 집합은 정상적인 조회 전용 사용자입니다. 기존 메일함 접근 규칙은 그대로 적용됩니다.
- 요청 중 `identity.assignee_candidates()`를 호출할 때만 동기 함수 `candidate_provider(current_user())`가 실행됩니다. `Candidate(user_id, display_name)`의 리스트를 반환하세요. 후보가 없거나 제공 함수를 생략하면 `[]`입니다. 예외나 잘못된 반환은 `identity.CandidateError`로 전달되며 현재 사용자 식별에 영향을 주지 않습니다.
- 업무 이력에는 요청 내 `identity.current_user()`의 `kind`(`user`), `actor_id`, 당시 `display_name`을 사용합니다. 요청 밖에서는 같은 구조의 `identity.MAIL_COLLECTOR`(`system:mail-collector`), `identity.MAIL_SENDER`(`system:mail-sender`), `identity.MAIL_CLASSIFIER`(`system:mail-classifier`)를 각각 수집, 발송 결과 처리, 태그 분류에 사용합니다. 세 주체의 `kind`는 `system`이며 사용자 제공 함수에서 반환할 수 없습니다.

### 다른 앱에 넣어 실행

이 앱을 다른 앱의 하위 경로에 넣을 때는 안쪽의 함수나 전역 변수를 바꿔 끼우지 말고 `create_app`의 인자로 넘깁니다. 넘기지 않으면 독립 실행과 같습니다.

```python
application = create_app("/next/", user_provider=identify, connect=open_database, mail_extension="./staff-tool.js",
                         spec_number=lambda day, turn: f"JOB-{day:%Y%m%d}-{turn}",
                         workday=lambda day: day.weekday() < 5 and day not in company_holidays,
                         mail_domains=["example.com"])
```

- `user_provider`가 돌려주는 사용자에게는 [업무 변경 권한](#업무-변경-권한)의 여덟 영역을 하나씩 정해 주세요. 빠뜨린 영역은 조회만 됩니다. 예를 들어 `specifications`와 `processes`를 빠뜨리면 아무도 사양서를 저장하거나 공정을 찍지 못합니다.
- `connect`는 인자 없이 psycopg 연결을 새로 열어 돌려주는 함수입니다. 화면과 API의 모든 요청이 이 함수로만 연결하고 끝나면 닫습니다. DB의 소유자를 확인하는 일처럼 요청마다 할 검사를 여기에 둡니다. 함수가 예외를 내면 업무를 처리하지 않고 503으로 답하며 까닭은 서버 기록에만 남깁니다. 앱을 시작할 때의 버전 확인, 마이그레이션, 메일 수집과 발송 작업은 요청이 아니므로 `database.connect`를 씁니다.
- `mail_extension`은 직원 메일 화면이 불러올 ES 모듈의 주소입니다. 같은 서버의 `./` 또는 `/`로 시작하는 주소만 받으며 파일은 넣는 쪽이 제공합니다.
- `spec_number`는 사양서의 작지번호를 만드는 함수입니다. 발행하는 날(한국 시간 `date`)과 그날의 순번(1부터)을 받아 글자를 돌려줍니다. 순번마다 다른 번호를 돌려주어야 하고, 영문 대문자와 숫자, `-`로 40자까지이며 첫 글자는 영문이나 숫자입니다. 누가 그 번호를 먼저 적어 두었으면 다음 순번으로 다시 부릅니다. 쓸 수 없는 번호를 돌려주면 저장하지 않고 화면과 서버 기록에 알립니다.
- `workday`는 날짜(`date`)를 받아 근무일이면 `True`, 쉬는 날이면 `False`를 돌려주는 함수입니다. 메일을 [보고 업무일이나 보고일](#보고-업무일과-근무일-달력)로 조회할 때만 부릅니다. 넘기면 토요일과 일요일, 공휴일도 모두 이 함수가 정합니다. 함수가 예외를 내거나 다른 값을 돌려주면 휴일을 짐작하지 않고 503으로 답하며 까닭은 서버 기록에만 남깁니다.
- `mail_domains`는 회사의 메일 도메인 목록입니다. 메일 화면에서 이 도메인의 주소를 사내 주소로 보입니다. 넘기지 않으면 발신 주소와 메일을 가져온 계정의 주소만 사내 주소이고 도메인으로 짐작하지 않습니다. 메일을 직접 받았는지 참조로 받았는지 나누는 데에는 쓰지 않습니다.

모듈은 다음 함수를 내보냅니다. 불러오지 못하거나 고장 나면 도구 줄에 알리고 메일 화면은 그대로 씁니다.

```js
// 도구 줄이 생길 때마다 한 번 부른다. 받은 메일과 보낸 메일을 오가면 다시 부른다.
export function extend({bar, list, refresh}) {
  // bar: 단추와 글을 넣을 빈 자리. 화면을 떠나면 bar.isConnected가 false가 되므로 타이머를 멈춘다.
  // list: 'mail'(받은 메일) 또는 'sent'(보낸 메일). 주소로 둘을 함께 찾는 화면에는 도구 줄이 없다.
  // refresh(): 찾는 말, 고른 메일, 적던 답장을 두고 목록만 새로 읽는다. 다시 그렸으면 true, 떠났거나 다른 읽기에 밀렸으면 false다.
}
// 없어도 된다. 메일 상세에서 가져온 곳과 계정 대신 보일 글을 돌려준다.
export function account({provider, account}) { return '공용 메일' }
```

`account`는 화면의 글만 바꿉니다. 브라우저에 계정을 보내지 않으려면 서버의 응답도 넣는 쪽에서 가려야 합니다. 모듈을 불러오지 못했을 때는 계정을 보이지 않고 ‘외부 메일’이라고 적습니다.

실행에 필요한 파일과 폴더는 `runtime-files.txt`에 한 줄에 하나씩 있습니다. 폴더는 `/`로 끝납니다. 파일 이름을 따로 적어 두지 말고 이 목록을 읽어 모두 복사하세요. 새 버전에서 파일이 늘거나 옮겨져도 빠지지 않습니다.

DB는 시작할 때마다 `alembic upgrade head`를 실행하면 됩니다. 비어 있는 DB와 `0001`부터 지금까지의 모든 버전을 받고, `0018`, `0019`, `0018_history`처럼 갈라진 버전도 하나로 잇습니다. 이미 최신이면 아무것도 바꾸지 않으므로 다시 시작해도 결과가 같습니다. 넣는 쪽에서 받을 버전을 하나로 정해 두고 비교하면 올린 뒤의 두 번째 시작이 멈춥니다. 비교해야 하면 옛 버전과 함께 `alembic heads`가 알려 주는 최신 버전도 받으세요. 자료를 지우는 버전이 있으므로 올리기 전에 [위](#별도-postgresql-db로-실행하기)의 `0013`과 `0021`을 읽고 DB를 백업하세요.

### 업무 변경 권한

화면은 페이지를 열 때 전달된 권한에 따라 변경 동작을 숨기거나 비활성화합니다. 서버는 매 요청에서 `identity.current_user().permissions`로 최종 판정합니다. 변경 권한이 부족하면 403과 안내 메시지를 반환합니다. 권한이 바뀌었다면 작성하던 내용을 보관하고 새로고침하세요. 기존 문서 상태·버전 충돌(409), 메일함과 발송 모드 제약은 별도로 적용됩니다.

경로는 기준 경로 아래이며 삭제 외 변경은 POST입니다.

| 필요 권한 | 경로와 동작 | 변경 대상과 추가 조건 |
|---|---|---|
| `customers` | `customers`, `customer-names`, `customer-states`, `customer-contacts`, `records/customers/<id>` 삭제 | 고객사 추가·이름 고치기·사용 여부·삭제, 담당자 추가·고치기·사용 여부·지우기. 메일을 올리며 담당자를 함께 저장하는 것은 `quotes`나 `orders`로 됨 |
| `products` | `products` 등록·복사, `product-specs`, `product-size`, `kits` 등록·수정 | 제품 사양·크기, KIT와 구성. 제품 목록에서 등록하면 기본 KIT도 생성 |
| `quotes` | `quotes`, `quote-items`, `quote-review`, `quote-combos`, `estimates`(견적의뢰), `quote-memo`, `quote-status`, `order-analysis` | 견적요청 접수, 품목 분석·견적의뢰, 품목·조합·메모, 취소·복원, 발주에 올린 신규 모델의 분석. 제품 등록과 발주 분석에서 제품 변경 시 `products` 추가 |
| `estimates` | `estimates`, `estimate-sheet`, `prices`, `estimate-status`, `estimate-mails`, `quote-party` | 견적서 작성·복사, 양식·단가, 완료·발신 기록·리비전·취소·재개, 견적의 메일 연결·메모·해제, 견적에 적힌 담당자 고치기. 메일 연결과 담당자 고치기는 `quotes`로도 됨 |
| `orders` | `orders`, `order-models`, `order-status`, `order-memo`, `order-mails`, `order-contacts`, `order-party` | 수주, 모델 추가·수정·제외·상태, 업무 메모, 담당자 바꾸기와 적힌 담당자 고치기, 수주의 메일 연결·메모·해제. 제품 생성·수정 시 `products` 추가 |
| `specifications` | `specs`, `spec-recall`, `spec-holds` | 사양서 작성·수정, 회수, 넣고 있는 모델을 ‘사용 중’으로 알리기. 넣은 수주 모델은 투입, 뺀 모델은 대기로 바뀜. 회수하거나 삭제하면 모두 대기로 돌아감. 공정에 있던 사양서를 회수하면 공정에서도 빠짐. `orders`와 `processes`는 필요 없음 |
| `processes` | `process-scan`, `process-removal` | 사양서를 공정에 들이고 옮김, 공정에서 뺌 |
| `mail` | `messages/<box>` 발송·답장, 외부 발송 요청·재시도·발신 원본 수동 연결, `tags`, `mail-tags` | 가상 메일과 메일함, 외부 발송 요청 및 원본의 답장 관계, 태그 추가·고치기·사용 여부, 메일에 태그 붙이기·떼기 |
| 없음 | `saved-filters` | 자기 저장 필터의 추가·이름 고치기·조건 바꾸기·삭제. 자기만 쓰는 설정이라 로그인만 하면 됨. 다른 사람의 필터는 보거나 바꿀 수 없고 업무 이력에 남기지 않음 |
| 대상 영역 | DELETE `records/<kind>/<id>` | `customers`, `products`, `quotes`, `estimates`, `orders`, `mail`은 같은 이름의 권한, `kits`는 `products`, `specs`는 `specifications`. 소속 행과 삭제된 문서의 발송 요청 참조는 기존 DB 규칙에 따라 정리 |

- 기존 제품 선택, 품목 구분·ARRAY·KIT 크기, 수량·납기만 바꾸면 해당 문서 권한으로 충분합니다. 요청에서 품목 사양을 고치면 해당 품목의 값과 비교합니다. 제품 변경 권한이 없어도 됩니다. 수주는 새 제품이 필요하거나 모델 편집으로 실제 제품 값이 달라질 때 추가 권한을 검사합니다. 제품을 새로 만드는 복사도 포함합니다. 같은 트랜잭션에서 모든 줄을 검사하고 권한이 부족하면 번호 발급과 저장 전에 거부합니다.
- 다른 문서·제품에서 견적서로 복사하거나 메일을 문서에 연결할 때 참조 대상의 권한은 필요 없습니다. 메모와 메일 연결 주소에 다른 문서 종류를 섞으면 400입니다. 견적서의 발신 기록은 실제 메일을 보내지 않습니다.
- 조회 전용 사용자도 목록·검색·상세, 첨부 다운로드·미리보기, GET 삭제 영향, `estimate-rows`와 `estimate-models` 자료, 사양서 양식·인쇄·QR, 공정의 찾기와 현황을 열 수 있습니다. POST `messages/<box>/<mid>` 상세와 `messages/staff`의 `compare`도 조회입니다. 열람 시 읽음 표시와 처리 중 발송 요청의 자동 복구는 그대로 수행합니다. 직원과 가상 고객의 메일함 경계는 유지합니다.
- 요청 밖 수집·발송 프로그램은 기존 `mail_sync.register`, `claim`, `finish`, `recover`를 그대로 사용합니다. 웹 사용자 권한은 이 작업에 필요하지 않습니다.

## 업무 이력

`business_history`에서 업무를 처리한 시각, 대상, 행위와 당시 주체를 확인합니다. [대상과 행위 목록](ENTITIES.md#공통-업무-이력)은 변경 권한표와 같은 영역을 사용합니다. 이력은 DB에서만 조회합니다. 웹에서는 요청을 시작할 때 확인한 사용자로 기록하며 메일함·발신 주소·양식에 적힌 이름은 처리 주체로 쓰지 않습니다. 요청 밖에서 독립적으로 가상 배달이나 사용자용 메일 함수를 직접 호출하면 기본 사용자를 사용합니다. 샘플 입력에서 호출하는 내부 업무 함수는 사용자 행위를 생성하지 않습니다.

`0018_history`는 빈 이력 테이블을 추가합니다. 웹과 작업자를 멈추고 백업한 뒤 `alembic upgrade head`를 실행하세요. 기존 자료의 작성자를 추정하거나 과거 이력을 채우지 않습니다. 이력이 한 건이라도 있으면 다운그레이드를 중단합니다. 일반 실행에서는 이력을 갱신하거나 지우지 않습니다. Compose 데모의 명시적 reset만 샘플과 이력을 함께 초기화합니다. seed 재실행은 기존 이력을 유지합니다.

다음은 합성 ID를 사용한 읽기 전용 예시입니다. 원본 메일이 먼저 수집될 수 있으므로 요청 UUID로 연결·해제 이력을 찾은 다음 해당 내부 메일 ID로 수집 이력도 찾습니다. 연결된 적 없는 후보는 요청의 원본으로 간주하지 않습니다.

```sql
-- 견적요청 한 건
SELECT occurred_at, action, related_id, actor_id, display_name
FROM business_history WHERE target_kind='quote' AND target_id='1'
ORDER BY occurred_at, id;

-- 한 사람이 수행한 업무
SELECT occurred_at, area, target_kind, target_id, action, display_name
FROM business_history WHERE actor_kind='user' AND actor_id='A'
ORDER BY occurred_at, id;

-- 삭제된 제품의 등록부터 삭제까지
SELECT h.* FROM business_history h
WHERE h.target_kind='product' AND h.target_id='4'
  AND EXISTS (SELECT FROM business_history d WHERE d.target_kind=h.target_kind
              AND d.target_id=h.target_id AND d.action='delete')
ORDER BY h.occurred_at, h.id;

-- 발송 요청, 시도별 상태, 연결된 원본 수집
WITH dispatch AS (
  SELECT * FROM business_history WHERE target_kind='mail_dispatch'
    AND target_id='00000000-0000-4000-8000-000000000001'
)
SELECT * FROM dispatch
UNION ALL
SELECT * FROM business_history WHERE target_kind='mail' AND action='collect'
  AND target_id IN (SELECT related_id::text FROM dispatch
                    WHERE action IN ('auto_link','auto_unlink','manual_link'))
ORDER BY occurred_at, id;

-- 한국 시간 기준 하루 동안의 행위 건수
SELECT area, count(*) FROM business_history
WHERE occurred_at >= timestamptz '2026-12-23 00:00+09'
  AND occurred_at <  timestamptz '2026-12-24 00:00+09'
GROUP BY area ORDER BY area;
```

## 상위 프로젝트의 하위 경로에서 실행하기

기존 메뉴를 바꾸지 않고 `/next/`로 직접 접속할 수 있습니다. 앱이 접두사를 처리합니다. 프록시는 `/next`와 `/next/` 이하의 요청을 **경로를 유지한 채** 전달하고 기존 루트 경로는 계속 상위 앱에 전달합니다. 예를 들어 Nginx에서는 다음처럼 `proxy_pass` 주소 끝에 슬래시를 붙이지 않습니다.

```nginx
location = /next { proxy_pass http://127.0.0.1:8766; }
location ^~ /next/ { proxy_pass http://127.0.0.1:8766; }
```

앱은 `/next`를 `/next/`로 308 리디렉션합니다. 상세 주소는 `/next/#quotes/1` 형식입니다. 기준 경로는 `--base-path`, 주소와 포트는 `--host`, `--port`로 지정합니다. 독립 실행 기본값은 각각 `/`, `127.0.0.1`, `8765`입니다.

### 임시 상위 프로젝트로 고정 커밋 검증

다음 예시는 Bash와 로컬 PostgreSQL 18을 사용합니다. PCB Desk 저장소 루트에서 시작합니다. `rev`에는 검증할 커밋 해시를 직접 지정해도 됩니다. 로컬 경로와 `protocol.file.allow` 설정은 자신이 관리하는 테스트 저장소를 가져오는 이 명령에서만 사용합니다.

```sh
src=$(pwd)
rev=$(git rev-parse HEAD)
parent=$(mktemp -d)
git init "$parent"
cd "$parent"
git -c protocol.file.allow=always submodule add "$src" pcb-desk
git -C pcb-desk checkout --detach "$rev"
git add .gitmodules pcb-desk
git commit -m "검증할 PCB Desk 커밋 고정"
python3 -m venv .venv
. .venv/bin/activate
cd pcb-desk
python -m pip install -r requirements.txt
DEMO_PORT=18765 docker compose -p pcb-check up -d --build --wait
createdb pcb_next_check
export DATABASE_URL='postgresql:///pcb_next_check'
alembic upgrade head
python app.py --host 127.0.0.1 --port 8766 --base-path /next/
```

- 독립 데모는 `http://127.0.0.1:18765/`, 신규 버전은 `http://127.0.0.1:8766/next`에서 확인합니다. 신규 버전은 별도 DB를 사용하고 데모 표식이 있는 DB로는 시작하지 않습니다. 샘플 자동 입력과 데모 초기화는 지원하지 않습니다.
- 신규 버전에서 빈 받은 메일 안내를 확인합니다. 검사용 합성 자료가 필요하면 서버를 중지하고 **방금 만든 빈 테스트 DB에서 한 번만** 아래 명령을 실행한 뒤 같은 명령으로 웹을 다시 시작합니다.

```sh
python - <<'PY'
from database import connect
import samples

with connect() as db:
    if db.info.dbname != "pcb_next_check" or db.execute("SELECT 1 FROM customer").fetchone():
        raise SystemExit("빈 테스트 DB를 확인하세요.")
    samples.insert(db)
PY
```

- 두 화면에서 각각 예시 수주를 등록하고 상세 주소를 새로고침합니다. 브라우저 개발자 도구의 네트워크 기록에서 신규 화면의 조회·저장·삭제 요청이 모두 `/next/` 아래인지 확인합니다. 수주를 삭제한 뒤 원본 견적서가 남는지도 확인합니다.
- 위 데모 초기화 절차에서 모든 `docker compose` 명령에 `-p pcb-check`를 붙여 테스트 데모만 초기화합니다. 신규 버전의 자료가 유지되고 신규 서버를 중지해도 루트 화면에 접속되는지 확인합니다.
- 검증 후 `docker compose -p pcb-check down`으로 테스트 데모를 중지합니다. `git status --porcelain` 출력이 비어 있고 `git rev-parse HEAD`가 지정한 커밋과 같은지 확인합니다.

## 테스트

테스트용 PostgreSQL 18 DB와 그 안에 스키마를 생성할 수 있는 계정을 준비합니다. 웹용 `DATABASE_URL`과 별도로 `TEST_DATABASE_URL`을 지정합니다. 각 테스트는 새 임시 스키마를 만들고 필요한 마이그레이션과 자료를 직접 준비합니다. 테스트가 끝나면 해당 스키마를 삭제합니다.

```sh
python -m pip install pytest
createdb pcb_desk_test
export TEST_DATABASE_URL='postgresql:///pcb_desk_test'
python -m pytest -q
```

Gunicorn을 설치했다면 `python -m pytest -q check_gunicorn.py`로 실제 워커 두 개에서 같은 견적서의 동시 저장, 실패 시 롤백과 워커 교체 후 데이터 보존을 검사할 수 있습니다.

제품·키트·삭제 흐름만 확인하려면 `python -m pytest -q test_products.py test_kit_flow.py test_deletion.py`를 사용합니다. 전체 검사에는 빈 DB 초기화, 웹 기동, 동시 저장과 발주 등록, 오류 발생 시 롤백 검사가 포함됩니다.

사용자 식별과 변경 권한은 `python -m pytest -q test_identity.py test_permissions.py`로 검사합니다. 아래 Playwright와 Chromium을 준비한 뒤 `python -m pytest -q browser_permissions.py`로 두 사용자의 동일 문서 열람, 복합 저장, 권한 회수와 메일 화면을 확인합니다. 사양서와 공정 화면의 권한은 `python -m pytest -q test_spec_page.py test_process_page.py -k permissions`로 확인합니다. 외부 메일과 워커 회귀 검사는 `python -m pytest -q check_gunicorn.py browser_sync.py`로 실행합니다.

업무 이력은 격리 PostgreSQL 18에서 `python -m pytest -q test_history.py test_database.py test_demo.py test_permissions.py test_mail_sync.py`로 검증합니다. 빈 DB 및 직전 버전 전환, 두 사용자와 삭제 후 보존, 동시성, 메일 처리 순서와 주체를 확인합니다. 이력 INSERT에 CHECK 위반을 일으킨 뒤 별도 연결에서 커밋된 업무 자료와 이력을 비교합니다.

### 가상 메일 브라우저 검사

`python -m pip install playwright`, `python -m playwright install chromium`으로 준비합니다. 설치된 Chromium을 쓰려면 실행 파일 경로를 `CHROMIUM`에 지정합니다. 아래 명령은 새 테스트 DB 두 개를 만들고 합성 샘플과 메일을 저장합니다. 앱 프로세스를 재시작하고 같은 이름의 도면 바이트와 연결 해제 결과까지 검사합니다. 검증용 DB는 검사 후에도 남습니다.

```sh
(
  set -e
  for db in pcb_mail_root pcb_mail_next; do
    createdb "$db"
    export DATABASE_URL="postgresql:///$db"
    alembic upgrade head
    python -c 'from database import connect
import samples
with connect() as db: samples.insert(db)'
  done
  TEST_DATABASE_URL=postgresql:///pcb_mail_root python browser_mail.py / 18781
  TEST_DATABASE_URL=postgresql:///pcb_mail_next python browser_mail.py /next/ 18782
)
```

## 업무 흐름

고객사와 메일이 준비된 DB에서 다음 순서로 진행합니다.

1. 고객사와 제품을 확인합니다. 처음 거래하는 업체면 [＋ 고객사 추가](#고객사-추가)로 더합니다. 제품 코드는 등록할 때 `P-0012`처럼 자동으로 만들며 같은 고객사 안에서 겹치지 않습니다.
2. 제품 상세에서 키트를 만듭니다. 1×1부터 허용하며 같은 고객사의 제품만 혼합할 수 있습니다. 가로·세로 개수와 크기(mm)를 입력합니다. 크기는 적은 순서대로 저장하며 도형은 칸별 위치를 저장하지 않는 예시입니다.
3. 받은 메일에서 고객사를 선택해 견적요청을 등록합니다. `E-2612230001`처럼 최초 발행일과 그날의 순번으로 발행 시 번호가 붙습니다. 접수 시에는 내부 ID와 ‘접수’ 상태로 표시됩니다. 견적요청은 [제품 분석] 탭에 있습니다. 거기에 [제품 찾기]로 등록된 제품을 넣거나 새 제품을 등록합니다.
4. 품목을 한 줄 이상 넣고 모두 검토한 뒤 [견적의뢰]를 누릅니다. 접수할 때의 번호로 영업팀에 인계되고 제품의 사양과 크기, ARRAY가 견적서 양식에 제품마다 한 줄씩 들어갑니다. 수량과 단가는 빈칸으로 만들어지며 견적서 표에서 값을 적어 저장합니다. 빠진 단가가 있으면 입력분 소계를 표시합니다. 견적서를 만든 뒤 제품을 고쳐도 견적서는 바뀌지 않습니다. 이미 의뢰했다면 연결된 견적서를 엽니다.
5. 줄마다 수량, 단가, 공급가액을 채우고 [저장하고 완료]를 누릅니다. 발주를 받으면 완료한 견적서의 [＋ 발주 모델 추가]에서 모델을 적습니다. 견적서와 발주의 내용은 서로 바꾸지 않습니다.

| ARRAY | 견적서의 ARRAY | PCS SIZE | KIT SIZE | 견적서에 적는 수량 | 금액 계산 |
|---|---|---|---|---|---|
| 없음 (PCS와 KIT 크기 모두 입력) | `무` | PCS 크기 | KIT 크기 | KIT | KIT × 단가 |
| 없음 (PCS 크기만 입력) | `무` | 빈칸 | PCS 크기 | KIT | KIT × 단가 |
| 2×3 | `2*3` | PCS 크기 | KIT 크기 | PCS 201을 적으면 KIT는 34 | PCS × 단가 |
| 미입력 | 빈칸 | PCS 크기 | KIT 크기 | PCS | PCS × 단가 |

견적요청과 수주에서 [ARRAY 없음]을 선택한 단품에 KIT 크기를 적으면 PCS 크기도 입력해야 합니다. 기존 견적요청에 KIT 크기만 남아 있으면 견적서를 만들기 전에 제품의 PCS 크기를 확인해 입력하거나 KIT 크기를 비워 주세요.

조합한 제품은 한 줄씩 쓰고 ARRAY(`2종조합`), KIT SIZE, KIT 칸을 합칩니다. ARRAY는 KIT 하나에 그 제품이 놓이는 배열로 보고 모델명 아래에 `(KIT당 2 PCS)`를 적습니다. 제품마다 필요한 KIT 수를 올림해 가장 큰 값을 쓰며 ARRAY가 미입력인 제품이 있으면 비워 둡니다. 금액은 줄마다 PCS × 단가이고, 단가 칸을 합치면 KIT × 단가로 한 번만 계산합니다.

ARRAY가 있으면 KIT 수는 PCS를 배열 개수로 나누어 올림한 값이며 PCS를 고치면 다시 계산합니다. 견적서의 공급자 정보는 가상 값입니다.

### 목록에서 찾기

받은 메일, 보낸 메일, 견적요청, 견적서, 수주, 사양서, 제품, 키트, 고객사 목록 위의 칸에 적는 대로 걸러집니다. 띄어 쓴 낱말이 모두 든 것만 보이고 대소문자는 구분하지 않습니다.

| 목록 | 찾는 곳 | 거르기 |
|---|---|---|
| 받은 메일 | 보낸 사람, 고객사, 제목, 본문, `#태그` | 미등록 / 등록 완료, [조건](#메일을-조건으로-보기) |
| 보낸 메일 | 받는 사람, 고객사, 제목, 본문, `#태그` | 미등록 / 등록 완료, [조건](#메일을-조건으로-보기) |
| 제품 분석 | 요청 번호, 고객사, 제목, 견적·발주, 제품명, 업무 메모 | 접수 / 완료 / 취소 |
| 견적서 | 견적서 번호, 고객사, 견적요청 번호, 건명, 모델명 | 접수 / 작성중 / 완료 / 발신 / 취소 |
| 수주 | 모델명, 고객사, 발주 번호, 구분, 사양, 업무 메모, 이어진 메일의 제목 | 분석 / 대기 / 투입 / 취소 |
| 사양서 | 작지번호, 고객사, 모델명, 발주 번호 | 등록 / 진행 / 회수 |
| 제품 | 제품 코드, 제품명, 고객사, 재질, 특이사항 | |
| 키트 | 키트 번호, 키트명, 고객사, 구성 제품명 | |
| 고객사 | 고객사명 | |

- 거르기 옆의 수는 찾은 결과 안에서 센 건수입니다. 같은 거르기를 다시 누르면 풀리고, [모두 보기]는 찾는 말과 거르기를 함께 지웁니다. 메일 목록에서는 [전체]를 누르면 풀립니다.
- 찾는 말과 거르기는 주소에 남아, 새로고침하거나 상세를 보고 돌아와도 그대로입니다. 위쪽 메뉴를 누르면 처음부터 보입니다. [받은 메일]은 마지막으로 보던 메일함으로 돌아오며, 조건과 고른 메일, 쪽, 스크롤이 그대로입니다. 모두 풀려면 [초기화]를 누릅니다.
- 견적서 목록의 건명은 첫 모델명에 `외 N건`을 붙인 값입니다. 별도 비용 행은 세지 않습니다.
- 이어진 견적이나 수주가 하나도 없는 메일이 미등록입니다. 원본으로 접수한 견적과 추가 자료로 이은 견적, 이은 수주를 모두 보고 취소한 것도 셉니다. 연결을 모두 빼면 다시 미등록이 됩니다. 직원의 메일 목록에는 이어진 업무의 번호가 모두 보이고 없으면 —입니다.
- 직원의 메일 목록에는 고객사가 보이고, 고객사를 모르면 보낸 사람의 이름이나 주소가 보입니다. 보낸 메일에는 받는 사람이 보입니다. 안 읽은 메일은 앞의 점과 굵은 글자로 구분합니다. 시각은 오늘이면 시와 분, 올해면 월일까지, 그 전이면 날짜만 적고 가리키면 모두 보입니다.
- 넓은 화면의 직원 메일함에서는 목록과 상세 사이의 막대를 끌어 너비를 바꿉니다. 막대를 고른 뒤 화살표나 Home, End를 눌러도 되고, 두 번 누르면 반으로 돌아갑니다. 고른 너비는 이 브라우저에 남습니다.
- 메일을 열면 답장으로 이어진 메일이 [메일 스레드]에 시간순으로 함께 보입니다. 연 메일만 펼쳐져 있고, [받은 메일]이나 [보낸 메일]을 누르면 그 자리에서 펼치고 접습니다. 받은 메일은 펼치면 읽은 것이 됩니다. 제목을 누르면 그 메일로 옮깁니다. [시간순]은 차례를 뒤집습니다. 200통까지 보입니다.
- 보낸 사람, 받는 사람, 참조는 한 줄에 한 주소씩 이름과 함께 보입니다. 이름을 받지 못한 메일은 주소만 보입니다. 우리 주소에는 ‘사내 주소’라고 적습니다. 주소를 누르면 [그 주소가 든 메일](#메일을-조건으로-보기)을 모두 찾습니다.
- 주소 옆에는 그 주소가 저장된 고객사와 담당자가 보입니다. 여러 고객사에 저장된 주소는 ‘고객사 N곳’으로 보이고, 누르면 모두 나옵니다. 누른 자리에서 이름, 이메일, 전화번호를 고치거나 고객사 상세로 갑니다. 저장되지 않은 주소에는 [＋ 연락처]가 있습니다.
- [＋ 연락처]는 메일의 이름과 주소를 채워 엽니다. 고객사는 찾아서 고르고, 없으면 같은 창에서 새로 등록합니다. 주소의 도메인이 같은 고객사는 먼저 보이고 ‘도메인 일치’라고 적지만 저절로 고르지 않습니다. 누구나 쓰는 메일의 도메인은 알리지 않습니다. 연락처를 추가하거나 고쳐도 메일과 이미 만든 견적, 수주는 그대로입니다. 고객사 변경 권한이 없으면 볼 수만 있습니다. 추가한 연락처는 접수 칸의 담당자 목록에도 바로 나오고, 이미 고른 고객사와 담당자는 그대로입니다.
- 받을 수 있는 첨부가 둘 이상이면 [전체 다운로드]로 zip 하나에 받습니다. 실행 파일은 빠지며 몇 개인지 알립니다.
- 직원의 메일은 시각순으로 보이며 [최신순]과 [오래된순]을 고릅니다. 고른 차례는 이 브라우저에 남습니다. 시각이 없는 옛 메일은 가장 오래된 것으로 봅니다.
- 메일의 고객사는 보낸 회사와 이어진 견적, 수주의 고객사입니다. 취소한 것도 봅니다. 고객사 목록의 메일 수와 상세의 [연결된 메일]도 같습니다.
- 메일 본문은 목록에 싣지 않습니다. 본문에서 찾는 것만으로는 읽음이 되지 않습니다.

### 메일을 업무에 잇기

받은 메일을 열면 대화 아래의 [관련 업무]에 이어진 견적과 수주가 번호, 고객사, 상태와 함께 업무마다 한 칸씩 보입니다. 원본으로 접수한 견적에는 ‘최초 접수 메일’이라고 적습니다. 같은 업무에 이은 다른 메일도 그 칸에 최근 것부터 다섯 통이 보이고 나머지는 펼칩니다. 답장으로 이어진 [메일 스레드]와는 따로 셉니다.

- [견적·수주 접수]는 거래 고객사와 담당자를 골라 견적요청이나 발주로 새로 접수하는 칸을 펼치고 접습니다. 이어진 업무가 없는 메일에서는 처음부터 펼쳐져 있습니다. 접어도 고른 값은 남고, 고른 채 다른 곳으로 옮기면 먼저 묻습니다.
- 견적요청으로 접수한 메일은 다시 등록할 수 없습니다. 이미 발주에 이은 메일은 견적요청으로도 발주로도 새로 접수할 수 없어, 두 단추 대신 까닭과 그 발주로 가는 길이 보입니다. 이미 있는 견적에는 [기존 업무 연결]로 잇습니다.
- 다른 사람이 같은 메일을 다른 고객사나 담당자로 먼저 접수했으면 그 견적의 번호와 고객사를 알리고 저장하지 않습니다. 고른 값은 남습니다.
- [기존 업무 연결]은 견적과 수주를 번호, 고객사, 제품으로 찾아 메모와 함께 잇습니다. 메일을 보낸 고객사의 업무가 먼저, 그다음 최근 것부터 보입니다. 메일 하나를 여러 업무에 이을 수 있습니다. 이미 이은 업무와 취소한 견적은 까닭이 보이고 고를 수 없습니다.
- 견적은 취소한 것만 빼고 분석 중부터 발송 완료까지 어느 단계에서나 잇습니다. 견적서의 내용과 단계는 바뀌지 않습니다. 견적요청이나 견적서 권한 가운데 하나가 있으면 견적에, 수주 권한이 있으면 수주에 잇습니다.
- 메모를 고치거나 연결을 빼는 것은 견적과 수주 화면의 [연결된 메일]에서 합니다. 분석 중인 견적은 제품 분석 상세에 있습니다.

### 메일을 조건으로 보기

직원의 받은 메일과 보낸 메일은 목록 위의 조건 줄에서 고릅니다. 기간, 태그, 수신 구분, 등록 여부, 회신 여부 단추를 누르면 바로 아래에 작은 창이 뜹니다. 값이 정해진 것은 고르면 바로 찾고, 날짜를 적는 것과 태그는 [적용]을 누릅니다. 찾는 말과 함께 쓰며 모두 맞는 메일만 보입니다.

| 조건 | 고르는 것 |
|---|---|
| 기간 | 오늘, [보고 업무일](#보고-업무일과-근무일-달력), 보고일 지정(지난 보고의 날짜를 골라 그 보고의 메일을 다시 봅니다), 직접 지정(시작일과 종료일을 모두 포함). 받은 메일은 수신 시각, 보낸 메일은 발신 시각으로 봅니다 |
| 수신 구분 | 직접 수신, 참조로만 수신. 받은 메일에만 있습니다 |
| 회신 여부 | 회신 확인, 회신 미확인. 이 메일에 이어진 보낸 메일이 있는지로 봅니다. 받은 메일에만 있습니다 |
| 등록 여부 | 미등록, 등록 완료. 목록 위의 미등록·등록 완료와 같은 조건입니다 |
| 태그 | 태그마다 [포함]이나 [제외]. 포함이 둘 이상이면 모두 붙은 메일인지 하나 이상 붙은 메일인지 고릅니다. 태그가 없는 메일만 볼 수도 있습니다 |

- 고른 값은 그 단추에 보이고, 다시 눌러 [전체]를 고르면 빠집니다. 태그가 여럿이면 `외 N`으로 줄이고 단추를 가리키면 모두 보입니다. 오늘과 보고 업무일, 고른 보고일은 실제 날짜와 시각을 목록 위에 적습니다. [초기화]를 누르면 조건과 찾는 말이 모두 풀립니다.
- 메일의 주소를 누르면 조건을 비우고, 그 주소가 보낸 사람, 받는 사람, 참조에 든 받은 메일과 보낸 메일을 함께 찾습니다. 주소 전체가 같은 것만 나오고 대소문자는 가리지 않습니다. 줄마다 받은 메일인지 보낸 메일인지 보입니다. 다른 조건을 더 고르거나 필터로 저장할 수 있고, 수신 구분과 회신 여부는 고를 수 없습니다. 조건 줄의 주소를 누르면 나머지 조건은 둔 채 주소를 누른 메일함으로 돌아갑니다. 견적과 수주 화면에서 누른 주소나 저장 필터로 연 것은 받은 메일로 갑니다.
- 찾는 말은 치는 대로 찾습니다. Enter나 [검색]을 누르면 기다리지 않고 바로 찾습니다. 창은 Esc나 바깥을 누르면 바꾸지 않고 닫힙니다.
- 조건은 주소에 남아 새로고침하거나 메일을 열었다 돌아와도 그대로입니다. 보낸 메일로 옮기면 수신 구분과 회신 여부만 빠집니다.
- 시각이 없는 옛 메일은 기간을 고르면 빠지고, 몇 통이 빠졌는지 알립니다.
- 50통이 넘으면 [이전]과 [다음]으로 나누어 봅니다.
- 주소의 조건을 읽을 수 없거나 근무일을 셈할 수 없으면 메일을 보이지 않고 까닭을 알립니다. 근무일만 문제이면 나머지 조건은 남으므로 기간만 고치면 됩니다. 연결하지 못했으면 [다시 시도]를 누릅니다.

자주 쓰는 조건은 이름을 붙여 저장해 두고 다시 엽니다. 화면 위의 [저장 필터]를 누르면 저장한 필터를 고르거나 지금 조건을 새 필터로 저장할 수 있습니다. 조건 줄의 [조건 저장]을 눌러도 이름을 적어 저장합니다. 저장한 필터는 자기에게만 보이고, 메일을 바꾸는 권한이 없어도 쓸 수 있습니다.

- 필터를 열면 저장한 메일함으로 옮겨 저장한 조건으로 조회하고, [저장 필터] 자리에 그 이름이 보입니다. 결과를 저장한 것이 아니므로 새로 온 메일이나 바뀐 태그가 그대로 반영됩니다. 오늘과 보고 업무일은 여는 날을 따르고, 고른 보고일과 직접 지정한 기간은 그대로입니다.
- 필터를 연 뒤 조건을 바꾸면 조건 줄 아래에 ‘바뀜’이 보입니다. 이때 [조건 저장]을 누르면 연 필터가 바뀝니다. 이름 고치기와 삭제는 [저장 필터] 자리의 이름을 눌러 엽니다. 필터를 삭제하거나 닫아도 메일과 태그, 지금 고른 조건은 남습니다.
- [초기화]를 누르거나 받은 메일과 보낸 메일을 오가면 필터가 닫힙니다. 메일의 주소를 눌러도 닫힙니다.
- 이름은 30자까지이고, 대소문자나 띄어쓰기 개수만 다른 이름은 이미 있는 필터로 봅니다.
- 같은 필터를 다른 탭에서 먼저 바꿨으면 저장하지 않고 알립니다. [최신 필터 열기]로 다시 열거나 지금 조건을 새 필터로 저장하세요.
- 필터를 연 주소로 돌아오면 다른 탭에서 바꾸거나 삭제했는지 확인합니다. 삭제한 필터면 이름이 사라지고 조건은 남습니다. 같은 화면에 머무는 동안 바뀐 것은 저장할 때 알립니다.
- 필터를 연 주소를 다른 사람이 열면 조건만 적용되고 필터의 이름은 보이지 않습니다.
- 저장한 조건을 더는 읽을 수 없으면 메일을 보이지 않고 까닭을 알립니다. [조건 고르기]로 다시 골라 저장하거나 필터를 삭제하세요. 저장하기 전에는 필터가 바뀌지 않습니다.

### 보고 업무일과 근무일 달력

메일을 보고 업무일로 조회하면 기존 일간 다이제스트의 기준과 같이 **직전 근무일 17시부터 보고일 17시 전까지** 받은 메일(보낸 메일함에서는 보낸 메일)을 봅니다. 시각은 모두 한국 시간이고, 17시 정각에 온 메일은 다음 보고에 듭니다.

| 조회하는 때 | 보고일 | 구간 |
|---|---|---|
| 근무일 | 그날. 17시가 지나도 그날입니다 | 직전 근무일 17시 ~ 그날 17시 |
| 토요일, 일요일, 공휴일 | 다음 근무일 | 직전 근무일 17시 ~ 다음 근무일 17시 |

예를 들어 금요일과 다음 월요일이 모두 근무일이면 월요일에는 금요일 17시부터의 메일이 보이므로 주말에 온 메일도 들어 있습니다. 월요일이 공휴일이면 화요일의 보고에 함께 듭니다.

지난 보고를 다시 보려면 기간에서 [보고일 지정]을 고르고 날짜를 적습니다. 구간은 위와 같고, 고른 날짜는 고정되어 언제 열어도 같은 구간입니다. 예를 들어 2026-12-29(화)에 보고일 12/28(월)을 고르면 12/24(목) 17시부터 12/28 17시 전까지입니다. 12/25(금)은 공휴일입니다.

- 쉬는 날은 보고일로 고를 수 없습니다. 다음 근무일의 보고와 구간이 겹쳐 같은 메일이 두 보고에 들기 때문입니다. 다음 근무일을 알려 주고 그 보고로 바로 옮길 수 있습니다.
- 아직 오지 않은 근무일은 고를 수 있습니다.
- 근무일은 월요일부터 금요일까지에서 관공서의 공휴일과 대체공휴일을 뺀 날입니다. 공휴일은 `backend/common/workdays.py`의 `HOLIDAYS`에 날짜와 이름으로 적혀 있고 지금은 2026년과 2027년이 있습니다.
- 다음 해의 월력요항이 발표되면 그해의 공휴일을 `HOLIDAYS`에 통째로 더하세요. 임시공휴일이 정해지면 그날만 더합니다. 표에 없는 해의 평일이 구간에 들면 휴일을 짐작하지 않고 셈할 수 없다고 알립니다. 그때는 기간을 직접 지정하면 됩니다.
- 회사만 쉬는 날이나 공휴일에 일하는 날이 있으면 앱을 띄울 때 [`workday`](#다른-앱에-넣어-실행)로 회사의 달력을 넘깁니다. 넘기면 위의 표는 쓰지 않습니다.

### 등록된 제품 찾아 넣기

견적요청 상세의 [제품 찾기]에서 같은 고객사의 제품을 찾아 [추가]를 누릅니다. 추가한 뒤에도 창과 찾던 말이 남아 이어서 다른 제품을 넣을 수 있습니다.

- 제품명, 제품 코드, 재질, 층수(`4층`), 두께(`1.6`), 제품 크기(`100x80`)에서 찾습니다. 띄어 쓴 낱말이 모두 맞는 제품만 보입니다. 제품명, 코드, 재질은 띄어쓰기와 `-`, `_`가 달라도 찾습니다. 층수, 두께, 크기는 앞에서부터 맞아야 하므로 `4층`으로 14층을 찾지 않습니다. 크기는 `100x`처럼 `x`까지 적어야 찾습니다.
- 같은 제품을 한 번 더 넣을 때는 [다른 사양 추가]를 눌러 두께 등 달라진 값을 입력합니다. 제품명이나 특이사항만 달라서는 새 품목으로 넣을 수 없습니다. 이미 있는 품목과 사양이 같아지는 수정도 거절합니다.
- 최근에 요청한 제품이 먼저 보입니다. 가장 최근 견적요청의 날짜, 번호, ARRAY, KIT 크기가 함께 보이며 추가하면 그 ARRAY와 KIT 크기가 들어갑니다. 지난 요청이 없으면 ARRAY 1×1, KIT 크기 빈칸으로 시작합니다.
- 취소한 요청은 지난 요청으로 보지 않습니다. 조합했던 제품은 조합의 KIT 크기를 가져오지 않습니다.
- 찾는 제품이 없으면 [＋ 제품 등록]으로 찾던 이름 그대로 새 제품을 등록합니다. 등록 창에 적은 이름의 제품이 이미 있으면 알려 주고, [이 제품 넣기]로 그 제품을 찾은 창을 엽니다. 같은 이름으로 새로 등록할 수도 있습니다.

### 품목별 분석과 견적의뢰

신규 품목은 [분석 완료]로 검토합니다. 같은 제품과 제작 사양으로 견적이나 수주에서 완료한 근거가 보이면 [기존 분석 승계]를 선택할 수 있습니다. 반복·수정은 각 품목에서 재분석을 진행할지 [재분석 불필요]로 확인할지 결정합니다. 품목이나 조합을 고치면 영향받은 품목을 다시 검토합니다.

[견적의뢰]를 누르면 가격이 비어 있어도 사양을 확정하고 영업용 초안을 한 장 만듭니다. 이때 신규 분석 결과는 제품 기본 사양에 자동으로 반영합니다. 같은 제품의 신규 분석 결과가 여러 사양으로 나뉘면 제품마다 기본값으로 쓸 품목 하나를 고른 뒤 의뢰합니다. 예를 들어 1.6T와 2.0T 중 2.0T를 고르면 다음에 불러올 제품의 두께는 2.0T가 되고, 영업 초안에는 두 품목 모두 원래 두께로 들어갑니다. ARRAY나 KIT 크기만 다르면 선택할 필요가 없습니다. 반복·수정은 분석을 마치고 [제품 기본 사양 갱신]을 선택한 품목만 반영합니다. 단순 편집, 분석 승계와 생략은 기본값을 바꾸지 않습니다. 새 기본값은 다음에 불러오는 품목부터 적용됩니다.

### 업무 메모

견적요청과 수주 상세의 업무 메모는 여러 줄로 5,000자까지 적고 [메모 저장]으로 따로 저장합니다. 제품 분석 목록에는 첫 줄이 보이고 견적서에는 나오지 않습니다. 다른 화면에서 먼저 고친 메모는 덮어쓰지 않고 알립니다. 취소한 견적요청에서는 보기만 합니다.

### 메일 없이 견적서 만들기

전화나 방문으로 받은 문의처럼 메일이 없으면 견적서 목록 오른쪽 위의 [신규 견적]을 누르고 고객사를 고릅니다. 고객사 옆에서 [담당자](#고객사-담당자)도 함께 고를 수 있습니다. [선택]을 누르는 즉시 업체명과 고른 담당자의 이름, 전화번호만 들어 있는 빈 견적서가 만들어지고 빈 10줄이 열립니다.

- 표에 직접 적거나 [제품 찾기]로 고른 고객사의 제품을 넣습니다. [메일 찾기]로 메일을 이을 수도 있습니다.
- 번호와 상태, 완료, 발신 기록, 새 리비전, 복사, 취소, 발주 모델 추가는 다른 견적서와 같습니다.
- 견적요청이 없으므로 견적서 목록의 견적요청 칸이 비어 있습니다.

### 견적서 고치기

품목 표는 엑셀처럼 씁니다. 칸을 끌거나 Shift로 여러 칸을 고르고, 바로 치면 덮어쓰고, 두 번 누르거나 F2를 누르면 이어서 고칩니다. Alt+Enter는 칸 안에서 줄을 바꿉니다. Ctrl+C·X·V, Ctrl+Z·Y, Ctrl+D(아래로 채우기)를 쓸 수 있고 엑셀에서 복사한 표는 위아래로 합친 칸까지 붙습니다.

- KIT와 공급가액은 자동으로 계산합니다. 직접 적으면 칸 모서리에 파란 표시가 생기고 그 값을 쓰며, 지우면 다시 계산합니다. 조합한 줄의 ARRAY도 같습니다.
- [수량별 가격 추가]로 같은 품목에 다른 수량과 단가를 넣습니다. 100·500·1,000개 견적의 두께를 한 번 고치면 세 가격 줄의 사양이 같이 바뀝니다. 제품이 같아도 두께가 다르면 별도 품목으로 넣습니다. 수량과 단가가 없는 품목도 초안으로 저장할 수 있습니다.
- [셀 병합]은 위아래 칸만 합칩니다. 모델명은 합치지 않습니다. 단가는 같은 조합 전체를 선택해야 합칠 수 있고 공급가액도 함께 합쳐집니다. 두 제품의 공통 단가가 5,000원이면 100 KIT의 공급가액은 500,000원입니다. 단가를 합치지 않으면 구성 품목별로 계산합니다.
- 전환 전 조합 없이 단가를 합친 줄은 원래 금액을 유지합니다. 확인 목록에서 사유와 줄 번호를 확인하세요.
- [조합]은 고른 줄의 ARRAY, KIT SIZE, KIT를 합쳐 한 값만 씁니다. 따로 적으려면 [조합 풀기]를 누릅니다.
- [별도 비용 행 추가]로 운송비 같은 비용을 넣고 비용명과 공급가액만 적습니다.
- 견적 메모와 글자 크기·색·정렬은 고치는 화면에만 보입니다.
- 모델명을 바꾸면 제품과의 연결이 끊겨 아래의 견적 제품에서 빠집니다.
- 견적서는 300줄, 한 칸은 300자까지 저장합니다. 빈 줄은 저장하지 않습니다.

발행 후 [견적서 보기 · PDF]를 누르면 해당 리비전을 새 탭에서 견적서만 엽니다. [인쇄 / PDF 저장]에서 대상을 ‘PDF로 저장’으로 고르면 `견적서_업체명_작성일` 이름으로 저장합니다. A4 가로이고 두 장이 넘으면 쪽마다 표 머리와 쪽 번호를 넣으며 조합한 줄은 한 쪽에 둡니다. 화면에서 고를 수 있는 사양 값은 맑은 고딕에서 한 줄에 들어가고, 앞뒤가 다르거나 단자금을 더한 값(`GREEN/파랑`, `HASL+단자금`)은 `/`와 `+` 뒤에서 줄을 바꿉니다. 한 장에 들어가지 않으면 값이 짧은 칸을 줄여 줄이 바뀐 칸을 넓힙니다. 종이에는 견적서 번호와 리비전, 견적 메모, 글자 꾸밈을 넣지 않습니다. 초안은 작성 화면에서 검토합니다.

수신 업체명, 담당자, 연락처는 양식 안에서 고칩니다. 안내 문구, 작성일, 유효기간은 양식 아래에서 고치며 바로 양식에 보입니다. 모두 [저장]을 눌러야 저장됩니다. 다른 화면에서 먼저 저장한 견적서에는 덮어쓰지 않으며, 저장하지 않고 나가려고 하면 확인합니다.

양식 아래의 연결된 메일과 견적 제품은 견적서와 PDF에 찍히지 않습니다.

- 견적요청에서 만든 견적서에는 그 메일이 처음부터 이어져 있습니다. 제목을 누르면 그 자리에서 본문과 첨부를 봅니다.
- [메일 찾기]로 받은 메일과 보낸 메일을 메모와 함께 더 잇습니다. 원본은 메모만 고치고 관련 메일은 [빼기]로 해제할 수 있고, 뺀 메일은 다시 이을 수 있습니다. 받은 메일의 아래에는 그 메일이 이어진 견적서가 모두 보입니다. 연결과 메모는 견적서의 [저장]과 관계없이 바로 저장됩니다. 메모는 칸을 벗어나거나 Enter를 누르면 저장되고, 저장하지 못하면 적은 값과 [다시 저장]이 남습니다. 견적서에 연결한 메일은 [빼기] 전에는 삭제할 수 없습니다.
- 견적 제품을 누르면 요청에서 복사한 기본·세부 사양을 보여 주고(복사본이 없는 줄은 현재 제품 사양), [n번 줄로]를 누르면 표의 그 줄로 갑니다.
- [제품 찾기]는 같은 고객사의 제품을 견적요청의 [제품 찾기]와 같은 규칙으로 찾습니다. [넣기]를 누르면 고른 줄이 비었을 때는 그 줄에, 아니면 첫 빈 줄에 사양이 들어갑니다. ARRAY와 KIT SIZE에는 이 견적요청에 적은 값이, 여기에 없는 제품이면 취소하지 않은 가장 최근 견적요청의 값이 들어갑니다. 수량과 단가는 빈칸입니다.
- 완료, 발신, 취소한 견적서에서는 보기만 합니다.

이전에 키트로 만든 견적서는 그대로 조회하고 저장할 수 있습니다. 키트 견적서에서는 키트를 추가하거나 제외하고 키트 수량과 키트당 단가를 입력합니다.

견적의 상태 오른쪽 `…`에서 최초 발행 전에 사유를 300자 이내로 적어 취소합니다. 재개하면 취소 직전 단계로 돌아갑니다. 접수·분석 중에는 제품 분석 권한, 견적 대기·작성 중에는 견적서 권한이 필요합니다. 취소해도 원본 메일, 번호와 기록은 유지됩니다.

영업이 작성·개정 중 제작 사양이나 ARRAY·KIT를 바꾸고 저장하면 해당 품목을 한 번에 검토합니다. 조합을 바꾸면 변경 전후 구성원이 대상입니다. 수량·단가·비고만 고칠 때는 묻지 않습니다. 최초 분석이 남은 신규는 생략할 수 없습니다. 분석을 의뢰한 품목은 사양팀이 다시 인계하고 영업이 가격을 확인한 후 발행할 수 있습니다. 분석 중에도 개정을 폐기하면 앞 발행본으로 돌아갑니다.

### 제품 분석

[제품 분석] 탭에는 견적할 제품을 확인하는 견적요청과, 발주에서 분석이 필요한 모델이 함께 있습니다. 요청 칸에 ‘견적’인지 ‘발주’인지 보이고 등록한 때가 늦은 것이 위에 있습니다. 메뉴의 숫자는 이 목록의 줄 수입니다. 견적요청을 다루는 방법은 위와 같습니다.

발주에 올린 신규 모델은 사양을 확인해야 대기가 됩니다. 발주를 올릴 때는 이름과 수량만 적어도 되고, 사양은 여기에서 채웁니다. 분석할 모델이 있거나 분석을 마친 모델이 있는 발주만 한 줄씩 나옵니다.

- 번호를 눌러 상세를 열고 모델을 누르면 제품 창이 열립니다. 저장하면 해당 수주 품목에 적용됩니다. 분석을 완료할 때 신규는 제품 기본 사양도 갱신합니다. 반복·수정은 [제품 기본 사양 갱신]을 선택한 경우에만 반영합니다.
- 비어 있는 칸에는 재질 FR-4, 2층 같은 처음 값을 넣고 어느 칸인지 알립니다. 저장하지 않고 닫으면 아무것도 바뀌지 않습니다.
- 모델마다 [분석 완료]를 누르면 대기가 됩니다. 재질, 층수, 두께, 외층 동박, PCS 크기에 빈칸이 있으면 한 번 묻습니다. 분석을 마친 모델은 여기에서 보기만 하고, 고칠 것이 있으면 발주 상세에서 고칩니다.
- 한 발주의 다른 모델은 여러 사람이 함께 분석할 수 있습니다. 같은 모델을 다른 사람이 먼저 바꿨으면 알리고 저장하지 않으며 적은 값은 창에 남습니다.
- 분석 중에 구분만 바꿔도 분석이 끝나지 않습니다. [분석 완료]를 눌러야 대기가 됩니다.
- 업무 메모와 연결 메일은 발주의 것입니다. 발주를 삭제하거나 모델을 빼면 여기에서도 사라집니다.

| 발주 줄의 상태 | 뜻 |
|---|---|
| 접수 | 분석할 모델이 남음 |
| 완료 | 남은 모델이 없고 마친 모델이 있음 |
| 취소 | 분석할 모델을 모두 취소함 |

신규 모델은 같은 제품의 제작 사양과 ARRAY·KIT가 일치하는 분석 완료 근거가 있으면 대기로 시작합니다. 품목별 분석 기록이 없는 옛 견적서는 기존 처리 상태를 유지합니다. 제품 번호만 남은 기록으로 신규 분석을 생략할 수 없습니다.

[분석 완료]와 사양 저장에는 견적요청(`quotes`) 권한이, 제품 값을 바꿀 때는 제품(`products`) 권한도 필요합니다. 제품 권한이 없으면 처음 값을 넣지 않고 구분, KIT 크기, ARRAY만 고칠 수 있습니다.

### 견적서 상태와 리비전

| 상태 | 시작 조건 | 다음 업무 |
|---|---|---|
| 접수 | 원본 메일로 등록 | 품목 추가 |
| 분석 중 | 하나 이상의 품목을 등록 | 품목별 분석 후 견적의뢰 |
| 견적 대기 | 사양팀 인계 완료 | 영업팀이 작성 시작 |
| 작성 중 | 직접 작성, 복사, 발주 후 견적, 인계받은 견적 작성 또는 개정 | 저장과 발행, 개정 폐기 |
| 발행 완료 | 현재 발행본에 유효한 발신 기록 없음 | 발송 기록, 개정, 발주 |
| 발송 완료 | 현재 발행본에 유효한 발신 기록 있음 | 재발송 기록, 정정, 개정, 발주 |
| 취소 | 최초 발행 전에 사유를 입력해 취소 | 직전 단계로 재개 |

- 처음 발행하면 R1이 됩니다. 발송하기 전에도 개정할 수 있습니다. 개정을 폐기하면 마지막 발행본의 문서와 발송 상태가 복원됩니다.
- 리비전 표에서 발행본을 고르고 발송 사실을 기록합니다. 실제 메일 전송은 별도로 진행합니다. 잘못 기록한 건은 [정정]에서 사유를 적습니다. 원래 발신과 정정한 사람·시각·사유가 남습니다. 같은 발행본에 유효한 발신이 더 있으면 발송 완료가 유지됩니다. 이전 발행본을 정정하거나 다시 발송해도 현재 개정 초안과 발주 근거는 그대로입니다.
- 복사하면 독립된 번호로 새 견적이 만들어집니다. 원본 견적과의 관계는 남고 메일과 발행·발송 이력은 따라오지 않습니다.
- 기존 Q 번호로도 검색할 수 있습니다. 옛 견적요청과 견적서 주소를 열면 통합 주소로 이동합니다.

### 발주 모델과 수주 상태

수주 목록은 발주받은 모델마다 한 줄입니다. [＋ 발주 모델 추가]에서 고객사를 고르고 모델을 적은 뒤 [수주 대기로 올리기]를 누릅니다. 견적서가 없어도 됩니다. 올리기 전에는 서버에 저장하지 않으며 저장하지 않고 나가려 하면 묻습니다.

- 고객사 이름을 적으면 후보가 나옵니다. 고른 고객사의 제품만 넣을 수 있고, 고객사를 바꾸면 적은 모델을 비웁니다.
- [제품 찾기]로 넣은 모델은 반복, [＋ 제품 등록]으로 적은 모델은 신규입니다. 찾아 넣을 때는 지난 견적요청과 발주 가운데 최근 ARRAY와 KIT 크기를 함께 넣고, 새 모델의 창은 빈칸으로 열립니다. 모델 이름을 눌러 사양을 고치면 반복이 수정으로 바뀝니다.
- [견적서 불러오기]는 같은 고객사의 견적서 가운데 완료한 리비전이 있는 것을 번호, 건명, 모델명으로 찾아 별도 비용을 뺀 모델을 모두 넣습니다. 여러 장을 불러올 수 있고 이미 불러온 견적서를 다시 불러올 수도 있습니다. 필요 없는 줄은 지우고 수량을 발주에 맞게 고칩니다. 완료한 견적서의 [＋ 발주 모델 추가]는 그 견적서를 불러온 화면을 엽니다. 어느 리비전이 들어가는지는 [아래](#견적서에서-불러온-모델)에 있습니다. 이미 발주에 이어진 견적서면 어느 쪽에서든 먼저 묻습니다.
- 사양을 누르면 그 아래에 기본 사양과 세부 사양, ARRAY, KIT 크기가 펼쳐집니다.
- 수량은 꼭 적어야 합니다. 납기는 비워 둘 수 있고 ‘미정’으로 보입니다.
- 올리면 `SO-2612230001`처럼 발주 번호가 붙습니다. 신규 모델은 제품으로 등록합니다. 기존 제품 사양을 수주에서 수정해도 제품 기본값은 유지합니다. 반복과 수정은 품목별로 재분석 여부를 골라 분석 또는 대기로 시작합니다. 앞서 올린 발주의 사양은 바뀌지 않습니다.
- 신규 모델은 [제품 분석](#제품-분석)을 마쳐야 대기가 됩니다. 발주 상세에 몇 개가 남았는지 보이고 [제품 분석]을 누르면 그리로 갑니다.
- 발주 상세에서도 분석 중이거나 대기인 모델을 고치고 더하고 뺀 뒤 [저장]합니다. 다른 화면에서 먼저 저장했으면 알리고 저장하지 않습니다.

받은 메일의 [＋ 발주 모델 추가]는 그 메일을 이어 펼쳐 둔 화면을 엽니다. 견적요청으로 등록한 메일이면 그 고객사가 채워집니다. [메일 찾기]로 다른 메일도 이을 수 있고 메일이 없어도 됩니다. 이미 발주에 이은 메일로는 새 발주를 올릴 수 없으므로 그 발주에 모델을 더합니다. 발주에 이은 메일은 메일 목록에서 [등록 완료](#목록에서-찾기)로 셉니다.

이은 메일 없이 새 발주를 올릴 때 그 고객사에서 온 미등록 메일이 있으면 먼저 창에서 고르게 합니다. 누를 때 메일을 새로 읽으므로 적는 동안 온 메일도 나옵니다. 읽지 못하면 저절로 올리지 않고 [다시 확인]과 [메일 없이 올리기] 가운데 고르게 합니다. 보낸 회사가 그 고객사이거나 보낸 주소가 그 고객사의 [담당자](#고객사-담당자)로 저장된 메일이 최신 것부터 나옵니다. 발주 메일을 골라(여러 통도 됩니다) [연결하고 올리기]를 누르고, 메일로 받지 않은 발주면 [메일 없이 올리기]를 누릅니다. [취소]하면 올리지 않고 적은 값이 남습니다. 어느 고객사에서 왔는지 모르는 메일은 묻지 않으므로 [메일 찾기]로 잇습니다.

| 상태 | 뜻 | `…`에서 할 수 있는 일 |
|---|---|---|
| 분석 | 제품 분석을 기다리는 모델. 사양서와 견적서에 넣을 수 없음 | 취소 |
| 대기 | 제작으로 넘기기를 기다리는 모델 | 투입, 취소 |
| 투입 | 제작으로 넘긴 모델. 고칠 수 없음 | 대기로 되돌리기 |
| 취소 | 사유를 적고 취소한 모델. 고칠 수 없음. ‘취소’를 누르면 사유가 보임 | 재개. 분석 중에 취소했으면 다시 분석이 됨 |

발주로 온 것도 견적서를 만들 수 있습니다. 발주 상세와 제품 분석 상세 아래의 견적서 칸에 이어진 견적서와 상태가 보이고, [견적서 작성]을 누르면 분석 중이거나 취소한 모델을 뺀 나머지를 모두 넣은 견적서가 생깁니다. 일부만 넣으려면 수주 목록에서 모델을 고르고 [견적서 작성]을 누릅니다. 모델의 사양과 수량이 들어가고 단가는 비어 있습니다. 견적서를 만들어도 모델의 상태는 바뀌지 않고, 견적서가 없어도 사양서를 만들 수 있습니다.

- 분석 중이거나 취소한 모델이 있으면 몇 개가 들어가고 빠지는지 묻고 나머지로 만듭니다. 넣을 모델이 하나도 없으면 까닭을 알리고 만들지 않습니다. 고른 모델은 그대로 남습니다.
- 고객사가 다른 모델이 섞이면 까닭을 알리고 만들지 않습니다. 이미 견적서가 있는 모델이면 한 번 묻습니다.
- 담당자는 [발주에 적힌 담당자](#업무에-적힌-고객사와-담당자)이고, 없으면 가장 먼저 이은 받은 메일의 보낸 사람입니다. 보낸 사람이 고객사에 저장한 담당자면 저장한 이름과 전화번호가 들어갑니다. 발주에 이은 메일도 견적서에 이어집니다.
- 작성 중인 견적서에서는 [제품 찾기] 옆의 [수주 모델 불러오기]로 같은 고객사의 모델을 빈 줄에 넣습니다. 다른 견적서가 있으면 수주 목록에서처럼 모델명과 견적 번호를 보여 주고 한 번 묻습니다. 현재 견적서와 취소한 견적서는 제외합니다.
- 같은 제품과 사양의 수주 두 줄은 견적 품목 하나와 가격 두 줄로 들어갑니다. 조합 공통가는 가격 한 줄에서 출처 수주 품목을 모두 확인합니다. 줄을 지우거나 모델명을 바꾸고 저장하면 연결이 없어집니다. 취소한 견적서는 세지 않고, 복사한 견적서에는 옮기지 않습니다.
- ARRAY가 `무`인 단품은 수량을 KIT에, 나머지는 PCS에 넣습니다. 견적서의 수량을 고쳐도 수주는 바뀌지 않습니다.
- 수주 단품에 PCS와 KIT 크기가 모두 있으면 견적서의 PCS SIZE와 KIT SIZE에 각각 적습니다. PCS 크기만 있으면 KIT SIZE에 적고 발주로 불러올 때 다시 PCS로 읽습니다. 단품에 KIT 크기만 적은 경우에는 PCS 크기도 확인해 입력해야 합니다.

메뉴의 ‘수주’ 옆 숫자는 대기 모델 수입니다. 단가와 금액은 견적서에만 적습니다.

#### 견적서에서 불러온 모델

고객에게 보낸 견적 그대로 들어갑니다.

- 마지막으로 보낸 리비전이 들어가고, 보낸 것이 없으면 마지막으로 완료한 리비전이 들어갑니다. 리비전이 여럿이면 [견적서 불러오기]에서 고를 수 있고, 보내지 않은 것은 하나뿐이어도 ‘(보내지 않음)’이 붙습니다. 견적서에서 앞 리비전을 보다가 [＋ 발주 모델 추가]를 누르면 그 리비전이 들어갑니다. 새 리비전을 쓰는 중에도 앞 리비전을 불러올 수 있습니다.
- 견적서를 완료할 때의 제품 사양에서 시작해 견적서에 적힌 값으로 덮어씁니다. 견적서의 빈칸은 제품의 값을 지우지 않습니다. 드릴 타수, 최소드릴처럼 견적서에 없는 사양도 완료할 때의 값입니다.
- 완료한 뒤에 제품이 바뀌었으면 ‘최소드릴 0.3 (지금 0.15)’처럼 무엇이 다른지 알립니다. 실제 발주 사양을 고쳐도 기존 제품 기본값은 그대로입니다.
- 이 기능 전에 완료한 견적서에는 그때의 세부 사양이 없습니다. 견적서에 없는 사양은 지금 제품의 값을 넣고 확인하라고 알립니다.
- 제품이 이어지지 않은 줄은 같은 고객사에 이름이 같은 제품이 하나일 때만 잇고, 아니면 올릴 때 제품으로 등록합니다. 견적서를 완료할 때 이렇게 이은 제품은 견적서에 남아, 뒤에 제품의 이름을 바꾸거나 같은 이름의 제품을 더해도 그대로 이어집니다. 남은 제품은 견적서가 있는 동안 삭제할 수 없습니다. 완료하는 사이 그 제품이 삭제되었으면 완료하지 않고 알립니다.
- 수량은 PCS입니다. ARRAY가 `무`인 단품은 KIT에 적은 수도 읽습니다.
- 층수, 두께, 크기, ARRAY, 수량을 숫자로 읽을 수 없으면 비우고 ‘2번 줄의 층수를 읽지 못해 비웠습니다: 4~6’처럼 알립니다.
- 조합 공통 단가는 각 구성 품목이 같은 가격 행을 가리킵니다. 발행본의 조합 KIT 크기를 확인할 수 있으면 함께 불러옵니다. 각 모델의 실제 수량과 사양은 따로 입력합니다.
- 한 품목에 수량별 가격이 여럿이면 기준 가격을 고른 후 실제 발주 수량을 적습니다. 수주 품목의 근거 링크에서 발행본의 해당 가격 줄을 확인할 수 있습니다. 견적서를 나중에 고쳐도 발주는 바뀌지 않고, 견적서 상세에는 그 견적서를 불러온 발주가 모두 보입니다.

[엔터티 관계도와 설계 설명](ENTITIES.md)

### 사양서

[사양] 탭은 등록한 사양서의 목록으로 시작합니다. 작지번호를 누르면 저장한 사양서가 열리고, [＋ 신규 발주]를 누르면 빈 사양서 양식이 나옵니다. [수주 대기 모델 불러오기]에서 모델을 고르면 양식이 바로 채워집니다. 분석 중이거나 투입, 취소한 모델은 나오지 않습니다.

- 찾기 칸은 제품명, 고객사, 발주 번호, 사양을 한 번에 봅니다. `4층 1.6 금도금`처럼 띄어 쓴 낱말이 모두 맞는 모델만 남고, `4층`으로 14층을 찾지 않습니다.
- 재질, 층수, 두께, 내층, 외층, PSR, 표면처리는 표의 머리에서 거릅니다. 지금 남은 값과 건수가 보이고 1.6과 1.60, 대소문자만 다른 값은 하나로 셉니다.
- [고른 모델과 같은 사양만]은 사양서의 첫 모델, 없으면 처음 고른 모델의 층수·두께·내층·외층으로 거릅니다. 조건에 가려져도 고른 모델은 남습니다.
- 창을 열 때마다 수주 대기 모델을 다시 읽습니다. 그사이 대기가 아니게 되었거나 다른 사람이 쓰기 시작한 모델을 골라 두었으면 빼고 알립니다.
- [사양서에 넣기]를 눌렀을 때 서버 연결이 끊겨 사용 중인지 확인하지 못하면 넣지 않고 알립니다. 고른 모델과 필터는 그대로 있으므로 다시 누르면 됩니다.
- 다른 화면에서 사양서에 넣고 있는 모델은 ‘사용 중 · 이름’으로 나오고 고를 수 없습니다. 함께 골랐으면 [사양서에 넣기]를 먼저 누른 쪽만 들어갑니다. 줄을 빼거나 저장하거나 화면을 떠나면 바로 풀립니다. 브라우저가 꺼져 남은 것은 5분 뒤에 저절로 풀립니다.
- 컴퓨터가 잠들거나 통신이 끊겨 ‘사용 중’이 풀려도 적은 값은 사라지지 않습니다. 그사이 다른 사람이 쓰기 시작했으면 양식 위와 그 줄에 알리고, 저장할 때 다시 확인합니다. 사용자를 구분하지 않고 띄우면 이름은 모두 ‘기본 사용자’지만 열어 둔 화면마다 따로 구분합니다.
- ‘사용 중’인 모델도 수주 탭에서는 수량과 납기를 고치거나 취소하고 삭제할 수 있습니다.
- 고객사가 달라도 함께 넣을 수 있습니다. 재질, 층수, 두께, 내층, 외층이 다른 모델이 섞이면 양식 위에 알립니다.

층수, 두께, 동박은 첫 모델의 값, 고객사는 넣은 모델의 고객사 모두, 납기는 가장 이른 날입니다. KIT는 수량을 ARRAY 개수로 나누어 올립니다. 모델마다 PCS 크기, ARRAY, KIT 크기도 적습니다. ARRAY가 없는 단품은 `무`로 적고 크기는 KIT 크기 칸에만 적습니다. 모델을 넣고 뺄 때마다 다시 채우지만 직접 고친 칸은 바꾸지 않습니다. 양식에서 고친 값은 수주와 제품에 옮기지 않습니다. 인쇄 종류, 도금 종류처럼 회사마다 다른 값은 `frontend/specifications/view.js`의 `sheetSetup`에서, 공정의 이름과 순서는 `backend/processes/service.py`의 `PROCESSES`에서 정합니다.

특이사항 칸에는 넣은 모델의 특이사항이 들어갑니다.

- 모두 같으면 내용만 적고, 다르거나 없는 모델이 섞이면 `모델명: 내용`으로 적습니다. 내용이 같은 모델은 이름을 모아 한 번만 적습니다.
- 모델이 둘 이상이면 모델 표의 제품명 왼쪽에 줄 번호가 보입니다. 이름이 같은 모델의 특이사항이 서로 다르면 `2번 모델명: 내용`처럼 그 번호를 붙여 적습니다.
- 이름은 모델 표에 지금 적힌 제품명입니다. 제품명을 고치면 저절로 적힌 특이사항의 이름도 바뀌고, 비우면 `1번: 내용`처럼 번호만 적습니다. 직접 고친 글은 바꾸지 않고 알립니다.
- 칸을 직접 고친 뒤 모델을 더 넣으면 고친 글은 그대로 두고, 양식에 줄 그대로 있지 않은 특이사항을 적어야 할 모양대로 양식 위에 알립니다. `모델명: 내용`으로 적은 줄은 그 모델의 것으로, 줄 번호를 붙여 적었으면 그 번호의 모델 것으로만 봅니다. 모델마다 특이사항이 다르면 이름 없이 내용만 적은 줄은 어느 모델의 것인지 알 수 없어 적지 않은 것으로 봅니다. 글을 고치거나 덧붙인 것도 수치가 달라졌을 수 있어 원문과 함께 알립니다. 이 기능이 생기기 전에 저장한 사양서도 바꾸지 않고 알리기만 합니다.

[사양서 저장]은 모델을 초안에 확보합니다. 화면을 닫아도 권한 있는 동료가 같은 초안에서 이어서 작업합니다. [발행 · 투입]을 누르면 작지번호가 정해지고 확보한 모델이 투입됩니다.

- 작지번호 칸을 비워 두면 `W-2612230001`처럼 발행한 날과 그날의 순번으로 번호가 저절로 붙습니다. 다른 형식을 쓰려면 앱을 띄울 때 [번호를 만드는 함수를 넘깁니다](#다른-앱에-넣어-실행).
- 저장하기 전에는 번호를 직접 적을 수 있습니다. 영문, 숫자, `-`로 40자까지이고 소문자, 전각, 한글 입력 상태로 적은 글자는 공정에서 찍은 글자처럼 영문 대문자로 바꿉니다. 이미 있는 번호면 저장하지 않고 그 사양서의 링크를 보입니다. 삭제한 사양서가 쓰던 번호도 다시 쓸 수 없습니다. 인쇄한 종이가 남아 있으면 옛 종이가 새 사양서로 찍히기 때문입니다. 적은 값은 남습니다.
- 저장한 뒤에는 번호를 바꿀 수 없습니다. 인쇄한 종이와 공정에서 찍은 기록이 번호로 이어지기 때문입니다. 형식을 바꿔도 전에 저장한 사양서는 원래 번호로 열리고 찍힙니다.
- 모델은 사양서 한 장에만 들어갑니다. 다른 화면에서 먼저 넣었거나, 취소했거나, 불러온 뒤에 수주의 사양·수량·납기가 바뀐 모델이 있으면 까닭을 알리고 저장하지 않습니다. 적은 값은 남으므로 그 줄을 빼고 다시 불러오면 됩니다.
- 한 칸에는 300자까지, 특이사항에는 20,000자까지 적습니다. 넘으면 그 칸의 앞 글자를 보여 어느 칸인지 알립니다.
- 저장은 됐는데 화면을 다시 읽지 못하면 ‘저장했습니다. 새로고침해 주세요.’가 나오고, 새로고침할 때까지 적을 수 없습니다.
- [내역 복사]는 사양서에 든 모델을 사내 엑셀 표에 붙여 넣을 수 있게 한 줄씩 복사합니다. 글꼴과 테두리, 날짜 모양도 함께 들어가므로 표의 빈 줄 첫 칸을 고르고 붙여 넣습니다. 고친 값이 있으면 고친 값이 들어가고(크기, ARRAY, 특이사항은 수주의 값), 비어 있는 칸은 복사한 뒤에 알립니다. 고객사가 다른 모델이 함께 있으면 고객사는 모델마다 발주의 고객사가 들어갑니다. 작지번호는 발행한 뒤에 들어갑니다. 변경 권한이 없거나 공정에 들어간 사양서에서도 복사할 수 있습니다.
- 담당자는 [발주에 적힌 담당자](#업무에-적힌-고객사와-담당자), 처음 이은 받은 메일의 보낸 사람(고객사에 저장한 담당자면 저장한 이름) 차례이고, 둘 다 없으면 모델을 불러온 견적서의 담당자입니다. 여러 모델을 묶은 조합은 모델마다 한 줄로 나갑니다.
- 저장한 사양서는 사양 탭의 목록에서 열거나, 수주 목록의 사양을 펼치거나 발주 상세에서 ‘사양서 W-…’를 눌러 엽니다. 수주 목록에서 사양서 번호로도 찾습니다.
- 초안에서 모델을 빼고 저장하거나 초안을 취소하면 다른 초안에 넣을 수 있습니다. 발행한 원본은 고치거나 지울 수 없습니다. 정정 초안을 만들면 원본과 연결되고 대기 모델만 가져옵니다.
- 사양서에 든 모델은 수주 화면에서 대기로 되돌릴 수 없습니다. 사양서에서 빼 주세요.

초안은 저장된 작성본입니다. 등록과 진행은 공정에서 찍은 기록을 따라 저절로 바뀝니다.

| 상태 | 뜻 |
|---|---|
| 등록 | 저장했고 공정에서 찍은 기록이 없음. 잘못 찍어 찍은 기록을 모두 뺀 것도 등록 |
| 진행 | 공정에서 찍은 기록이 남아 있음. 다른 공정으로 옮긴 뒤 빼서 지금 공정이 없어도 진행 |
| 회수 | 중간에 멈추어 거둠 |

진행하던 것을 멈출 때는 상태 옆 `…`의 [회수]에서 사유를 적습니다.

- 사양서를 연 뒤에 다른 곳에서 찍거나 빼서 공정이 바뀌었으면 회수하지 않고 지금 있는 공정을 알립니다. 새로고침해 확인한 뒤 다시 회수합니다.
- 넣은 모델은 모두 수주 대기로 돌아가 새 사양서에 다시 넣을 수 있습니다. 공정에 있었으면 자리에서도 빠지고, 어느 공정에서 멈췄는지가 남습니다.
- 회수는 되돌릴 수 없습니다. 회수한 사양서는 양식을 보고 인쇄할 수만 있고 고치거나 삭제하거나 [내역 복사]를 할 수 없습니다. 상태를 누르면 사유가 보입니다. 뒤에 발주나 모델을 지워도 저장한 양식은 그대로입니다.
- 현장에 있는 종이는 따로 거두어야 합니다. 회수한 뒤에 인쇄하면 ‘회수’가 크게 찍힙니다. 남은 종이를 공정에서 찍으면 ‘회수한 사양서입니다’로 알리고 기록하지 않습니다.

저장한 사양서의 왼쪽 위에는 작지번호를 담은 QR이 들어갑니다. 고객사와 모델 이름은 담지 않습니다. QR은 서버가 직접 만들고 인터넷에서 받아 오지 않습니다.

[사양서 보기 · PDF]는 새 탭에서 사양서만 엽니다. 고친 것이 있으면 먼저 저장하고, 처음 저장하기 전에는 누를 수 없습니다. A4 세로이고 모델 30개까지 한 장에 들어갑니다. 모델이 더 많거나 이름과 특이사항이 길면 다음 장으로 이어지고 모델 표의 머리를 되풀이합니다. PDF는 `사양서_번호_고객사` 이름으로 저장합니다.

### 공정

[공정] 탭에서 사양서의 QR을 찍거나 작지번호를 입력하면 그 사양서의 판넬이 지금 그 공정에 있다고 기록합니다. 스캐너는 글자를 치고 Enter를 누르는 키보드처럼 동작하는 것을 씁니다.

- 먼저 [이 기기의 공정]을 고릅니다. 기기가 기억하므로 한 번만 고르면 됩니다. 고르기 전에는 찾기만 되고 기록하지 않습니다.
- 사양서 한 장은 한 공정에만 있습니다. 다른 공정에서 찍으면 앞 공정에서 빠지고 옮겨집니다. 순서를 건너뛰거나 되돌아가도 기록합니다.
- 같은 공정에서 다시 찍으면 ‘이미 있습니다’로 알리고 기록과 들어온 시각을 바꾸지 않습니다. 저장한 사양서가 없는 번호와 다른 바코드는 기록하지 않습니다.
- 대소문자를 가리지 않고, 한글 입력 상태에서 찍혀 `ㅈ-2612230001`처럼 들어온 번호와 전각 글자도 읽습니다.
- 서버의 답을 받지 못하면 ‘기록됐는지 알 수 없습니다. 다시 찍어 주세요.’가 나옵니다. 이미 기록된 것을 다시 찍어도 겹치지 않습니다. 잇달아 찍어 밀려난 결과는 아래에 작게 남습니다.
- 기록하지 못한 번호는 몇 개든 아래에 남습니다. 같은 번호를 다시 찍어 기록하면 사라지고, 필요 없는 것은 ×로 지웁니다.
- 찍은 것은 차례대로 하나씩 보냅니다. 앞의 답이 늦어 5초 넘게 밀린 것은 그사이 다른 기기가 옮겼을 수 있어 보내지 않고 다시 찍으라고 알립니다.
- 기록하는 중에 다른 화면에 다녀와도 결과가 보입니다. 이때 사양서의 양식은 다시 찍어야 나옵니다. 답을 모르는 것이 있을 때 새로고침하거나 닫으면 브라우저가 묻습니다.
- 공정 목록을 펼친 동안에는 찍은 글자를 받지 못합니다. ‘공정을 고르는 동안 찍은 것은 받지 않습니다’가 크게 나오고 다음에 찍을 때까지 남습니다.
- [찾기]는 지금 어느 공정에 있는지만 보여 주고 기록하지 않습니다.
- 찍거나 찾은 사양서는 현황 아래에 양식으로도 보입니다. 이 화면을 연 뒤에 다른 기기에서 고친 것도 찍은 때에 저장된 값이 나옵니다. 읽기만 되고, 고치려면 [사양서 열기], 인쇄하려면 [사양서 보기 · PDF]를 누릅니다. 다른 것을 찍으면 바뀌고, 찾지 못했거나 거절되면 지워집니다. 보이는 동안 공정이 옮겨지면 위의 지금 공정과 찾기의 결과 글만 바뀌고 양식은 다시 찍을 때 새로 읽습니다.
- 현황은 공정마다 지금 있는 사양서를 들어온 순서로 보입니다. 번호를 누르면 사양서가 열립니다. 시각은 한국 시각입니다.
- 다른 기기에서 찍은 것도 2초 안팎으로 저절로 보입니다. 적던 글자와 커서는 그대로입니다. 서버와 끊기면 ‘연결이 끊겨 멈춘 화면입니다’가 나오고 이어지면 스스로 사라집니다. 로그인이 풀린 것처럼 서버가 알린 까닭이 있으면 그것이 나옵니다. 보이지 않는 탭에서는 쉬다가 돌아오면 바로 갱신합니다.
- 잘못 찍은 사양서는 이 기기의 공정 칸에서 ×로 뺍니다. 빼면 어느 공정에도 없게 되고 다시 찍으면 들어옵니다. 묻는 사이 다른 공정으로 옮겨졌으면 빼지 않고 어디에 있는지 알립니다. 묻는 창이 열린 동안 찍으면 빼지도 기록하지도 않고 창을 닫은 뒤 다시 찍으라고 알립니다. [빼기]를 누른 뒤에는 서버의 답이 올 때까지(최대 8초) 창이 닫히지 않습니다. 그동안 찍은 것은 기록하지 않고 다시 찍으라고 알리며, 뺐는지는 답이 온 뒤에 따로 알립니다.
- 사양서 화면, 수주 목록의 사양, 발주 상세에도 지금 공정과 들어온 시각이 보입니다. 이 화면들은 열 때의 값이고 저절로 바뀌지 않습니다.
- 공정에 들어간 사양서는 모델을 더하거나 빼거나 수량과 KIT를 바꿀 수 없습니다. 나머지 칸은 고칠 수 있습니다. 잘못 찍은 것을 ×로 빼면 다시 바꿀 수 있지만, 한 공정이라도 지나간 사양서는 마지막 공정에서 빼도 바꿀 수 없습니다.
- 공정에서 한 번이라도 찍은 사양서는 뺀 뒤에도 삭제할 수 없습니다.

공정은 예시로 드릴, 도금, 회로, 표면처리, 검사를 둡니다. `backend/processes/service.py`의 `PROCESSES`에서 이름과 순서를 바꾸면 사양서 양식의 공정 표도 함께 바뀝니다. 공정이 열 개이고 이름이 두 줄이어도 모델 30개까지 A4 한 장에 들어갑니다. 기록에는 `P1` 같은 부호만 남으므로 이름을 바꿔도 기록이 이어집니다. 쓴 부호는 다른 공정에 다시 쓰지 마세요.

## 고객사 추가

고객사 목록의 [＋ 고객사 추가]에서 이름을 적어 더합니다. 고객사를 고르는 화면에서도 같은 단추로 추가할 수 있고, 적던 내용은 그대로 남습니다.

| 추가하는 곳 | 추가한 뒤 |
|---|---|
| 고객사 목록 | 그 고객사의 상세가 열림 |
| 받은 메일, 발주 모델 추가, 제품 등록 | 그 고객사가 골라짐 |
| 신규 견적 | 그 고객사를 찾아 둠. [선택]을 눌러야 견적서가 만들어짐 |

- 이름은 100자까지이고 앞뒤 빈칸은 없애고 가운데 빈칸은 하나로 줄입니다.
- 대소문자와 띄어쓰기 개수만 다른 이름은 같은 고객사로 봅니다. 이미 있으면 새로 만들지 않고 알리며, 고르던 화면이면 [이 고객사 선택]으로 바로 고릅니다.
- 고객사 상세의 [이름 고치기]로 이름을 고칩니다. 이미 접수한 견적과 발주, 만든 견적서와 사양서에는 [전의 이름이 그대로 남고](#업무에-적힌-고객사와-담당자) 새로 접수하는 것부터 고친 이름이 적힙니다.
- 추가하고 고치려면 고객사 권한이 있어야 합니다. 추가하고 고친 것은 [업무 이력](#업무-이력)에 이름 없이 남습니다.

### 고객사 사용 안 함

더 거래하지 않는 고객사는 고객사 상세의 [사용 안 함]을 누릅니다. 지우지 않으므로 이어진 메일과 업무, 담당자는 그대로입니다.

- 고객사를 고르는 칸과 메일 주소로 찾는 곳에 나오지 않습니다. 새 견적요청, 새 견적과 복사, 새 발주, 새 제품 등록은 까닭을 알리고 저장하지 않습니다.
- 진행 중인 견적의 분석과 작성, 발행, 이미 올린 발주의 견적서와 사양서는 이어서 할 수 있습니다.
- 고객사 목록에는 ‘사용 안 함’ 표시와 함께 뒤에 보이고 `사용 안 함`으로도 찾습니다. 같은 이름을 새로 추가하면 ‘사용 안 함’ 상태라고 알립니다.
- [다시 사용]을 누르면 담당자까지 전과 같이 고를 수 있습니다. 다른 화면에서 먼저 바꿨으면 알리고 저장하지 않습니다.

## 고객사 담당자

받은 메일을 견적요청이나 발주로 올릴 때 보낸 사람의 이름과 메일 주소를 고른 고객사의 담당자로 함께 저장합니다. 같은 주소의 다음 메일을 열면 고객사가 골라져 있고 까닭이 보입니다. 고객사는 올리기 전에 바꿀 수 있고, 올리는 것은 사람이 합니다.

| 메일의 주소 | 고객사 선택 |
|---|---|
| 한 고객사에 저장됨 | 그 고객사를 골라 둠 |
| 여러 고객사에 저장됨 | 고르지 않고 고객사 이름을 알림 |
| 저장되지 않았고 도메인이 같은 담당자가 있음 | 고르지 않고 고객사 이름을 알림. 누구나 쓰는 개인 메일 도메인은 알리지 않음 |

- 주소는 전체가 같을 때만 같은 사람으로 봅니다. 대소문자와 앞뒤 빈칸은 가리지 않습니다.
- 고객사를 고르면 저장할지 묻는 칸이 체크되어 있습니다. 저장하지 않으려면 끕니다. 다른 고객사의 담당자로 저장된 주소면 그 고객사를 알리고 체크를 꺼 둡니다. 이미 그 고객사에 저장된 주소이거나 주소가 없는 메일이면 묻지 않습니다. 아래에서 담당자를 고르면 보낸 사람은 저장하지 않으므로 이 칸은 꺼지고 막힙니다.
- 보낸 사람의 이름을 모르면 메일 주소를 이름으로 저장합니다. 이미 저장한 이름은 덮어쓰지 않습니다. 다른 고객사에 저장해도 먼저 저장한 담당자는 그대로입니다.
- 고객사 상세의 담당자 표에서 이름, 메일 주소, 전화번호를 고치거나 지웁니다. [＋ 담당자 추가]로 메일 없이도 더합니다. 이름만 꼭 있으면 되고, 주소를 적으면 같은 고객사 안에서 겹치지 않아야 합니다. 다른 화면에서 먼저 바꿨으면 알리고 저장하지 않습니다.
- 견적이나 발주에 이어졌거나 이어진 적이 있는 담당자는 지울 수 없습니다. 발주에서 뺐거나 그 발주를 지웠어도 같습니다. 잘못 등록해 쓴 적이 없는 담당자만 지웁니다. 퇴사했거나 더 연락하지 않으면 [사용 안 함]을 누릅니다. 담당자를 고르는 칸과 메일 주소로 찾는 곳에 나오지 않고, 이미 이어진 견적과 발주의 담당자는 그대로입니다.
- 사용하지 않는 담당자의 주소는 같은 고객사의 새 담당자가 쓸 수 있습니다. 그 주소의 메일을 올릴 때는 사용하지 않는 담당자의 주소라고 알리고, 저장하면 새 담당자가 됩니다. 옛 담당자는 주소가 겹치는 동안 [다시 사용]할 수 없으며 누구와 겹치는지 알립니다.
- 저장하고 고치고 지우고 사용 여부를 바꾼 것은 [업무 이력](#업무-이력)에 남습니다. 이력과 서버 기록에는 이름과 메일 주소, 전화번호를 남기지 않습니다.

### 담당자 고르기

받은 메일, 발주 모델 추가, 신규 견적에서 고객사를 고르면 그 고객사의 담당자도 고를 수 있습니다. 고르지 않아도 됩니다. 고객사 권한이 있으면 그 자리에서 [＋ 담당자 추가]로 더하고 바로 고릅니다.

- 메일을 보낸 주소가 그 고객사에 저장돼 있으면 그 담당자가 골라져 있습니다. 보낸 사람을 담당자로 저장하고 올리면 저장한 담당자가 이어집니다.
- 고객사를 바꾸면 고른 담당자는 비워집니다. 고르는 사이 다른 화면에서 지웠거나 사용하지 않게 했으면 알리고 올리지 않으며, 적은 내용은 남습니다.
- 올린 발주의 담당자는 발주 상세에서 바꾸거나 뺍니다. 이어진 담당자를 사용하지 않게 됐으면 ‘사용 안 함’으로 남아 있고, 다른 담당자로 바꾼 뒤에는 다시 고를 수 없습니다. 고르는 대로 저장되고, 저장하지 않은 모델이나 메모가 있으면 먼저 저장하라고 알립니다. 견적요청의 담당자는 제품 분석 상세의 연결 메일 아래에 보입니다.
- 견적요청이나 발주로 만드는 견적서의 담당자와 연락처에는 그 업무에 적힌 담당자의 이름과 전화번호가 들어갑니다. 적힌 담당자가 없으면 메일을 보낸 주소로 저장한 담당자, 그것도 없으면 메일을 보낸 사람의 이름입니다. 이미 만든 견적서는 바뀌지 않습니다.

### 업무에 적힌 고객사와 담당자

견적과 발주를 올릴 때의 고객사명과 고른 담당자의 이름, 메일 주소, 전화번호가 그 업무에 적힙니다. 나중에 고객사 화면에서 고쳐도 지난 업무에는 그때의 내용이 남습니다.

- 견적, 제품 분석, 수주의 화면과 메일의 이어진 업무에는 적힌 고객사명이 보입니다. 누르면 그 고객사로 가고, 찾을 때는 적힌 이름과 지금 이름 둘 다로 찾습니다.
- 담당자를 고르지 않고 올렸으면 담당자는 비어 있습니다. 메일을 보낸 사람으로 채우지 않습니다.
- 발주의 담당자를 바꾸면 고른 담당자의 지금 정보로 다시 적습니다. 고객사명은 그대로입니다.
- 제품 분석, 견적서, 발주 상세의 담당자 옆 [고치기]로 그 업무에 적힌 이름, 메일 주소, 전화번호만 바로잡습니다. 고객사에 저장된 담당자와 다른 업무는 바뀌지 않습니다. 저장하지 않은 내용이 있으면 먼저 저장하라고 알리고, 다른 화면에서 먼저 바꿨으면 저장하지 않습니다. 취소한 견적은 고칠 수 없습니다.
- 견적서와 사양서를 발행하면 그때 업무에 적힌 정보가 발행본에 메일 주소와 함께 남고, 그 뒤에 고쳐도 바뀌지 않습니다. 담당자를 적지 않은 발주의 사양서에는 처음 이은 메일의 보낸 사람이 남습니다. 견적서 양식의 수신 칸은 양식에서 따로 고칩니다.
- 발주로 만들거나 복사한 견적에는 앞 업무에 적힌 담당자와 지금의 고객사명이 적힙니다. 담당자를 적지 않은 발주로 만들면 견적서와 같이 가장 먼저 이은 받은 메일의 보낸 사람입니다.

## 삭제

상세 화면의 삭제 버튼으로 참조 기록을 확인합니다. 연결된 후속 기록이 있으면 삭제할 수 없으며 표시된 링크에서 해당 기록을 확인할 수 있습니다. 확인 후 삭제하면 복구할 수 없습니다.

- 고객사는 발신 메일, 견적요청, 견적요청 없이 만든 견적서, 수주, 제품, 키트가 남아 있으면 삭제할 수 없습니다. 견적이나 발주에 이은 적이 있는 담당자가 있어도 삭제할 수 없으며 [사용 안 함]을 씁니다. 그 밖의 담당자는 함께 삭제되며 확인 창에 몇 명인지 보입니다.
- 제품은 키트 구성, 요청 제품 또는 견적서와 수주에 저장된 구성에서 사용 중이면 삭제할 수 없습니다. 키트는 견적서나 수주에서 사용 중이면 삭제할 수 없습니다.
- 견적은 삭제할 수 없습니다. 견적이나 수주에 연결된 메일도 삭제할 수 없습니다.
- 사양서를 삭제하면 넣은 모델은 대기로 돌아갑니다. 공정에서 찍은 기록이 있거나 회수한 사양서와 모델이 사양서에 들어 있는 수주는 삭제할 수 없습니다.
- 수주는 투입한 모델이 없을 때만 삭제할 수 있습니다. 삭제하면 모델은 함께 지워지고 이어진 메일과 제품은 남으며, 메일은 다른 곳에 쓰지 않았으면 다시 미등록이 됩니다.
- 키트 삭제는 구성 연결만 함께 삭제하고 제품을 유지합니다. 견적요청·견적서·수주 삭제는 각 문서 소속 아이템을 함께 삭제합니다. 원본 문서와 메일은 유지합니다.

## 제품 등록과 수정

제품 목록, 고객사 상세, 견적요청 상세에서 같은 제품 등록 창을 엽니다. 제품명만 필수이고 재질, 층수, 두께(mm), 동박(oz), PSR, SILK, 표면처리, 크기는 선택 입력입니다. 드릴 타수와 최소회로 같은 세부 사양은 ‘세부 사양 v’를 눌러 펼칩니다. 새 제품에는 FR-4, 2층, 1.6 mm, HASL 같은 처음 값이 들어 있으며 수정하거나 복사할 때는 저장된 값만 보여 줍니다.

- [같음]을 켜면 BOT에 TOP과 같은 값을 저장하고, [+단자금]을 켜면 표면처리 뒤에 `+단자금`을 붙입니다.
- 층수가 2 이하면 내층 동박을 비우고 입력을 막습니다.
- 특이사항은 300자까지 여러 줄로 적습니다. 견적서를 만들 때 특이사항 칸에 들어가며, 견적서에서 고친 값은 제품에 돌아가지 않습니다.
- 제품, 견적요청의 제품, 키트를 연 뒤에 다른 화면에서 먼저 바꿨으면 저장하지 않고 바뀐 칸과 지금 값을 알립니다. 서로 다른 칸을 고쳤어도 합치지 않으며, 적은 값은 화면에 남습니다.

견적요청 상세에서는 제품과 함께 KIT 크기와 ARRAY를 저장합니다. 수량은 견적서에 적습니다. PCS 크기는 제품 하나의 크기이고 KIT 크기는 간격과 가이드를 포함해 직접 적는 크기입니다. 둘 다 적은 가로·세로 순서대로 저장합니다. 요청 제품의 이름을 누르면 같은 창에서 값을 고치고, [복사]를 누르면 값이 채워진 창에서 다른 값만 고쳐 새 제품으로 추가합니다. ARRAY는 1×1로 시작하며 가로·세로 개수를 고치거나 [ARRAY 없음]을 켭니다. 두 칸을 모두 비우면 ‘미입력’입니다. 제품명, 기본·세부 사양과 특이사항도 이 품목에만 저장합니다. 제품에서 나중에 고친 값은 새로 넣는 품목에 적용됩니다. 견적요청 상세에서 등록하거나 복사한 제품은 키트를 만들지 않습니다.

제품 분석에서 연 창은 왼쪽에 메일, 오른쪽에 제품 입력을 나란히 보입니다. 견적요청은 원본 메일과 추가 자료로 이은 메일을, 발주는 이은 메일을 보입니다.

- 메일이 둘 이상이면 위에서 골라 바꿉니다. 창을 닫았다 열어도 같은 견적요청이나 발주에서는 보던 메일과 읽던 자리가 남습니다. 메일 안의 주소와 [메일에서 보기]는 새 탭으로 엽니다.
- 보일 메일이 없으면 제품 입력만 보입니다. 제품 목록, 고객사 상세, 발주를 올리는 화면에서 연 창도 같습니다.
- 견적요청에서 새 제품을 등록하거나 복사하면 창이 닫히지 않고 ‘등록되었습니다.’가 보입니다. 적은 값이 남으므로 제품명과 다른 값만 고쳐 다음 제품을 이어서 등록합니다. 수정과 발주 모델의 저장은 창을 닫습니다.
- [초기화]는 입력을 창을 열었을 때의 값으로 되돌립니다. 이미 등록한 제품과 왼쪽의 메일은 그대로입니다.
- 저장 결과를 받지 못하면 요청 제품 표를 새로 읽어 보이고 알립니다. 아직 처리 중일 수 있으므로 표와 같은 이름 알림을 확인한 뒤 다시 등록합니다. 표를 새로 읽지 못하면 저장 단추를 켜지 않습니다.

### 구분

견적요청의 제품마다 신규, 반복, 수정 가운데 하나를 둡니다. 견적서를 만들 때 구분 칸에 들어갑니다.

- [제품 찾기]로 넣은 제품은 반복, 새로 등록하거나 복사한 제품은 신규로 시작합니다. 메일에 적힌 구분은 메일 화면에만 보입니다.
- 반복인 제품의 제품명, 사양, PCS 크기, 특이사항, ARRAY, KIT 크기 가운데 하나라도 견적요청의 제품 창에서 바꾸면 수정이 됩니다. 빈칸을 채워도 같습니다. 창에서 바뀐 구분이 바로 보이고 원래 값으로 되돌리면 반복으로 돌아옵니다. `1.6`과 `1.60`처럼 적은 모양만 다르면 같은 값입니다.
- 조합하거나 풀고 조합의 KIT 사이즈를 고치는 것으로는 바뀌지 않습니다.
- 제품 창에서 구분을 직접 고르면 그 값을 저장합니다.
- 견적서 표에서도 같습니다. 제품과 연결된 반복 줄의 모델명이나 재질부터 KIT SIZE까지를 바꾸면 구분이 수정으로 바뀌고 표 아래에 알립니다. 특이사항, 수량, 단가, 공급가액은 견적마다 적는 값이라 바꿔도 그대로입니다. 구분 칸까지 함께 붙여넣거나 채우면 그 값을 둡니다. 여러 줄을 합친 구분 칸은 바꾸지 않고, 조합한 줄이 함께 쓰는 ARRAY와 KIT SIZE는 고쳐도 그대로입니다. 견적서에서 고친 값은 제품과 견적요청에 저장되지 않습니다.

## 제품 조합

여러 제품을 한 KIT에 함께 배열하려면 견적요청 상세의 요청 제품 표에서 2개 이상 체크하고 [조합하기]를 누릅니다. 조합한 줄은 붙어서 보이고 KIT 사이즈를 한 번만 입력합니다. 한 요청에 조합을 여러 개 만들 수 있습니다.

- 조합할 때 모든 제품의 KIT 크기가 같으면 그 값으로 시작하고 다르면 빈칸으로 시작합니다.
- [조합 해제]를 누르면 제품마다 원래 적은 KIT 크기로 돌아갑니다. 제품을 삭제해 하나만 남아도 조합이 풀립니다.
- 조합한 제품을 복사하면 조합에 들지 않은 새 제품이 됩니다.
- 견적요청의 조합은 키트 목록에 나타나지 않습니다. 이미 만든 견적서는 조합을 해제해도 바뀌지 않습니다.

## 제품 목록에서 등록할 때의 키트

제품 목록과 고객사 상세에서 제품을 등록하면 같은 고객사에 제품명과 같은 이름의 키트 하나를 함께 생성합니다. 가로·세로 개수는 키트에만 저장하며 기본값은 1×1입니다. 구성 수량은 두 개수의 곱입니다. 제품 크기가 있으면 등록 시 가로와 세로에 각각 배열 개수를 곱해 간격 없이 키트 크기를 계산합니다. 크기가 없으면 키트 수정에서 입력할 수 있습니다.

초안과 발행의 차이, 확장 등록 예제, 출력과 후속 처리 재시도, 자료 전환은 [문서 발행](docs/publication.md)을 따릅니다.

## 모듈 개발

화면을 설계하거나 검토할 때는 [QuoteDesk 디자인 시스템](docs/design-system.md)을 참고하세요. 공통 스타일과 업무별 화면 구성, 모바일·고해상도 대응, 인쇄와 검증 기준을 정리했습니다.

[업무 모듈 개발 지침](docs/module-development.md)에 공통 구조, 9개 업무 경계, 점진 이전과 마커별 테스트 실행 방법을 정리했습니다. [기준선](docs/foundation-baseline.md)과 [검증 결과](docs/foundation-validation.md), 분리를 마친 뒤의 [전체 인수](docs/module-split-acceptance.md)도 참고하세요.
