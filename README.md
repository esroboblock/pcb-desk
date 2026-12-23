# QuoteDesk

Python 3.10 이상과 PostgreSQL 18을 사용합니다. 실제 메일 연동과 인증이 없는 로컬 웹 앱입니다.

## Docker Compose로 데모 시작하기

Docker와 Compose가 실행 중인 환경에서 저장소 루트에서 다음 명령을 실행합니다. 로컬에 Python이나 PostgreSQL을 설치할 필요가 없습니다.

```sh
docker compose up
```

[http://127.0.0.1:8765/](http://127.0.0.1:8765/)를 엽니다. 포트가 사용 중이면 `.env.example`을 `.env`로 복사하고 `DEMO_PORT`를 변경하세요. PostgreSQL 18은 전용 볼륨에 저장되며 공유 유닉스 소켓으로만 접속합니다. 셸의 `DATABASE_URL`은 데모에 전달되지 않습니다.

### 예시 수주 등록

- 단일 제품은 한빛전자의 ‘제어 보드 PCB 조립 견적 요청’ 메일에서 한빛전자를 선택하고 견적요청을 등록합니다. 요청에서 [＋ 제품 등록]을 눌러 제품명 ‘제어 보드’, 층수 4, PCS 크기 100 × 80 mm, [ARRAY 없음], 요청 수량 200을 입력합니다. 견적서를 만들면 ARRAY `무`, KIT SIZE `100*80`, KIT 200인 한 줄이 들어갑니다. 단가 1,000원을 저장하면 공급가 합계는 200,000원입니다.
- 두 제품은 첫 화면의 ‘[혼합 키트]’ 메일에서 모아로보틱스를 선택하고 견적요청을 등록합니다. 요청에 등록된 제품 `MR-CTRL01` 200개와 `MR-COM01` 100개를 추가하고 견적서를 만들면 제품마다 한 줄씩 들어갑니다. 두 제품을 한 키트로 묶어 견적하는 기능은 아직 없습니다. 제어 보드 5,000원, 통신 보드 5,000원을 입력하면 합계는 1,500,000원입니다.
- 단가를 모두 저장하고 납기를 선택한 뒤 수주를 등록합니다.

### 중지, 재시작과 초기화

`Ctrl+C` 또는 `docker compose down`으로 중지하고 `docker compose up`으로 다시 시작합니다. 코드를 변경했다면 `docker compose up --build`를 사용합니다. 볼륨에 샘플 입력 완료 여부가 기록되므로 삭제한 메일도 되살아나지 않습니다. `down -v`는 볼륨까지 삭제하므로 보존하려면 사용하지 마세요.

**초기화하면 데모에 추가한 수주와 모든 변경사항이 삭제됩니다.** 실행 중인 데모에서 웹을 중지하고 전용 DB 이름을 확인해 다음 명령을 실행합니다.

```sh
docker compose stop serve
docker compose run --rm --no-deps seed python demo.py reset --confirm pcb_demo
docker compose start serve
```

### 개별 실행과 오류 확인

`docker compose up -d --wait db`로 DB만 준비한 뒤 아래 작업을 순서대로 개별 실행할 수 있습니다.

```sh
docker compose run --rm --no-deps migrate
docker compose run --rm --no-deps seed
docker compose up -d --no-deps serve
```

`docker compose ps -a`와 `docker compose logs db migrate seed serve`로 상태와 오류를 확인합니다. 일반 시작 시 `db`가 준비되고 `migrate`와 `seed`가 차례로 종료 코드 0을 반환해야 `serve`가 시작됩니다. 샘플 입력 실패 시 해당 트랜잭션이 취소됩니다. 원인을 해결한 뒤 `docker compose up --build`로 재시도하세요.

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

## 웹 실행

가상 환경과 `DATABASE_URL`이 설정된 셸에서 다음 명령을 실행하고 [로컬 웹](http://127.0.0.1:8765/)에 접속합니다.

```sh
python app.py
```

웹은 시작할 때 DB 연결과 스키마를 확인합니다. 초기화가 필요하다는 메시지가 나오면 같은 DB에 `alembic upgrade head`를 실행한 뒤 웹을 다시 시작합니다. 웹 시작과 재시작만으로는 스키마나 업무 데이터가 변경되지 않습니다. 문서 등록 일시는 PostgreSQL 세션 시간대로 표시합니다.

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

- 두 화면에서 각각 예시 수주를 등록하고 상세 주소를 새로고침합니다. 브라우저 개발자 도구의 네트워크 기록에서 신규 화면의 조회·저장·삭제 요청이 모두 `/next/` 아래인지 확인합니다. 수주 삭제 후 원본 견적서가 남는지도 확인합니다.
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

제품·키트·삭제 흐름만 확인하려면 `python -m pytest -q test_products.py test_kit_flow.py test_deletion.py`를 사용합니다. 전체 검사에는 빈 DB 초기화, 웹 기동, 동시 저장과 수주 등록, 오류 발생 시 롤백 검사가 포함됩니다.

## 업무 흐름

고객사와 메일이 준비된 DB에서 다음 순서로 진행합니다.

1. 고객사와 제품을 확인합니다. 제품 코드는 등록할 때 `P-0012`처럼 자동으로 만들며 같은 고객사 안에서 겹치지 않습니다.
2. 제품 상세에서 키트를 만듭니다. 1×1부터 허용하며 같은 고객사의 제품만 혼합할 수 있습니다. 가로·세로 개수와 크기(mm)를 입력합니다. 긴 변이 가로가 되도록 저장하며 도형은 칸별 위치를 저장하지 않는 예시입니다.
3. 받은 메일에서 고객사를 선택해 견적요청을 등록합니다. `Q2612230001`처럼 등록일과 그날의 순번으로 번호가 붙고 상태는 ‘접수’입니다. 견적요청에 제품별 필요 수량을 입력합니다.
4. 견적서를 만들면 제품의 사양과 크기, ARRAY, 수량이 견적서 양식에 제품마다 한 줄씩 들어갑니다. 단가는 빈칸으로 만들어지며 견적서에서 수량과 원화 단가를 입력해 저장합니다. 단가가 비어 있으면 입력분 소계를 표시합니다. 견적서를 만든 뒤 제품을 고쳐도 견적서는 바뀌지 않습니다. 한 요청에 여러 견적서를 만들 수 있으며 이미 견적서가 있으면 만들기 전에 확인합니다.
5. 모든 단가를 저장한 뒤 납기를 입력해 견적서당 수주 한 건을 등록합니다. 이후 견적서 변경은 수주에 반영되지 않습니다.

요청 수량보다 부족한 견적서도 저장할 수 있고 수주 등록 시 다시 확인합니다.

| ARRAY | 견적서의 ARRAY | PCS SIZE | KIT SIZE | PCS | KIT | 금액 계산 |
|---|---|---|---|---|---|---|
| 없음 | `무` | 빈칸 | KIT 크기, 비었으면 PCS 크기 | 빈칸 | 요청 수량 | KIT × 단가 |
| 2×3, 201개 | `2*3` | PCS 크기 | KIT 크기 | 201 | 34 | PCS × 단가 |
| 미입력 | 빈칸 | PCS 크기 | KIT 크기 | 요청 수량 | 빈칸 | PCS × 단가 |

ARRAY가 있으면 KIT 수는 PCS를 배열 개수로 나누어 올림한 값이며 PCS를 고치면 다시 계산합니다. 견적서의 공급자 정보는 가상 값입니다.

이전에 키트로 만든 견적서와 수주는 그대로 조회하고 저장할 수 있습니다. 키트 견적서에서는 키트를 추가하거나 제외하고 키트 수량과 키트당 단가를 입력합니다.

견적요청 상태 오른쪽의 `…`에서 접수한 요청을 취소하거나 취소한 요청을 재개합니다. 취소한 요청은 제품을 고치거나 견적서를 만들 수 없으며 재개하면 입력한 내용이 그대로 있습니다. 견적서를 만들면 ‘완료’가 되고 `…`이 사라집니다. 견적서를 모두 삭제하면 다시 ‘접수’가 됩니다.

[엔터티 관계도와 설계 설명](ENTITIES.md)

## 삭제

상세 화면의 삭제 버튼으로 참조 기록을 확인합니다. 연결된 후속 기록이 있으면 삭제할 수 없으며 표시된 링크에서 해당 기록을 확인할 수 있습니다. 확인 후 삭제하면 복구할 수 없습니다.

- 고객사는 발신 메일, 견적요청, 제품, 키트가 남아 있으면 삭제할 수 없습니다.
- 제품은 키트 구성, 요청 제품 또는 견적서에 저장된 구성에서 사용 중이면 삭제할 수 없습니다. 키트는 견적서나 수주에서 사용 중이면 삭제할 수 없습니다.
- 메일은 견적요청, 견적요청은 견적서, 견적서는 수주가 연결되어 있으면 삭제할 수 없습니다. 현재 데모에는 발송과 생산지시 기록이 없습니다.
- 키트 삭제는 구성 연결만 함께 삭제하고 제품을 유지합니다. 견적요청·견적서·수주 삭제는 각 문서 소속 아이템을 함께 삭제합니다. 원본 문서와 메일은 유지합니다.

## 제품 등록과 수정

제품 목록, 고객사 상세, 견적요청 상세에서 같은 제품 등록 창을 엽니다. 제품명만 필수이고 재질, 층수, 두께(mm), 동박(oz), PSR, SILK, 표면처리, 크기는 선택 입력입니다. 드릴 타수와 최소회로 같은 세부 사양은 ‘세부 사양 v’를 눌러 펼칩니다. 새 제품에는 FR-4, 2층, 1.6 mm, HASL 같은 처음 값이 들어 있으며 수정하거나 복사할 때는 저장된 값만 보여 줍니다.

- [같음]을 켜면 BOT에 TOP과 같은 값을 저장하고, [+단자금]을 켜면 표면처리 뒤에 `+단자금`을 붙입니다.
- 층수가 2 이하면 내층 동박을 비우고 입력을 막습니다.

견적요청 상세에서는 제품과 함께 KIT 크기, ARRAY, 요청 수량을 저장합니다. PCS 크기는 제품 하나의 크기로 긴 변을 가로로 저장하고, KIT 크기는 간격과 가이드를 포함해 직접 적은 가로·세로 순서대로 저장합니다. 요청 제품의 이름을 누르면 같은 창에서 값을 고치고, [복사]를 누르면 값이 채워진 창에서 다른 값만 고쳐 새 제품으로 추가합니다. ARRAY는 1×1로 시작하며 가로·세로 개수를 고치거나 [ARRAY 없음]을 켭니다. 두 칸을 모두 비우면 ‘미입력’입니다. KIT 크기, ARRAY, 요청 수량은 그 견적요청에만 저장되고 사양은 제품에 저장되어 그 제품을 쓰는 다른 견적요청에도 반영됩니다. 견적요청 상세에서 등록하거나 복사한 제품은 키트를 만들지 않습니다.

제품 목록과 고객사 상세에서 제품을 등록하면 같은 고객사에 제품명과 같은 이름의 키트 하나를 함께 생성합니다. 가로·세로 개수는 키트에만 저장하며 기본값은 1×1입니다. 구성 수량은 두 개수의 곱이며 견적요청 수량과 독립적입니다. 제품 크기가 있으면 등록 시 가로와 세로에 각각 배열 개수를 곱해 간격 없이 키트 크기를 계산합니다. 세로가 길면 크기와 배열을 함께 회전합니다. 크기가 없으면 키트 수정에서 입력할 수 있습니다.
