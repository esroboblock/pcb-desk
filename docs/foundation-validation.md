# 공통 기반 검증 기록

## 범위와 기준선

main `75ef7c673a44de04229512ea59679bf72281b93c`에서 시작했다.
격리된 PostgreSQL 18 컨테이너에 테스트 전용 DB를 만들고 기존 conftest의 임시
스키마 격리를 유지했다. 모든 자료는 합성이며 실제 메일 서비스를 호출하지 않았다.
Python 3.13, pytest 9.2.0, Playwright 1.66.1, Chromium 156으로 검증했다.
웹용 DATABASE_URL과 테스트용 TEST_DATABASE_URL을 분리했다.

| 검사 | 변경 전 | 변경 후 |
|---|---:|---:|
| 기본 수집 | 350 | 380 |
| 기본 전체 실행 | 350 passed (123.68초) | 380 passed (141.12초) |
| 별도 수집 | 14 | 14 |
| 별도 실행 | 14 passed (39.48초) | 14 passed (38.68초) |

기존 node ID의 누락 0, 중복 0. 최초 6개(자산/응답/blueprint 등록 4개와
루트·하위 경로 브라우저 2개)에 후속 리뷰의 공통 정책 회귀 24개를 더했다.
추가된 검사는 총 30개다. 기본 수집 패턴과 기존 검사 본문은 유지했다.
HTTP URL map도 대조했다. 삭제/변경 0개, `/frontend/<path:filename>` GET만 추가했다.
실제 제공은 4개 파일의 명시적 허용 목록으로 제한한다.

초기 별도 실행은 Playwright가 기본 Chromium 실행 파일을 찾지 못해
8 failed/5 errors/1 passed였다. 설치된 Chromium을 CHROMIUM에 지정한 뒤 기준선을
다시 실행하여 14개 통과를 확인했다. 미실행을 통과로 계산하지 않았다.
구현 중 신규 검사 실패 및 마커 삽입 위치에 따른 수집 오류를 수정하고 전체를 재실행했다.

## 실행 명령

가상환경 Python을 사용하고 아래 환경변수를 지정했다. DSN은 검증용 테스트 DB이며
운영 접속 정보는 사용하지 않았다. CHROMIUM은 설치된 Chromium 실행 파일이다.

```sh
export TEST_DATABASE_URL='<별도 PostgreSQL 18 테스트 DB DSN>'
export CHROMIUM='<설치된 Chromium 실행 파일>'
python -m pytest --collect-only -q
python -m pytest --collect-only -q browser_sync.py browser_permissions.py check_gunicorn.py
python -m pytest -q
python -m pytest -q browser_sync.py browser_permissions.py check_gunicorn.py
python -m pytest -q test_foundation.py test_foundation_browser.py test_wsgi.py test_base_path.py
python -m pytest -q test_foundation_browser.py
```

신규 검사는 구현 전 4 failed 및 브라우저 2 failed를 확인했다. 구현 후 신규 서버
검사와 WSGI/하위 경로 검사는 통과했고, 브라우저의 메일 화면 전용 selector를 맞춘 뒤
2 passed였다. 미저장 전환 거부/허용 검사를 추가한 재실행도 2 passed였다.

## 선택 실행

기본 수집 내 파일을 대상으로 아래 명령을 각각 실제 실행한다. 명시 실행 파일을
포함하는 명령은 [개발 지침](module-development.md)에 별도로 정리했다.

| 명령 | 실제 결과 |
|---|---|
| `python -m pytest -q -m "common"` | 60 passed, 320 deselected in 17.74s |
| `python -m pytest -q -m "module"` | 110 passed, 270 deselected in 25.09s |
| `python -m pytest -q -m "integration"` | 63 passed, 317 deselected in 29.32s |
| `python -m pytest -q -m "browser"` | 28 passed, 352 deselected in 44.88s |
| `python -m pytest -q -m "contract"` | 144 passed, 236 deselected in 28.73s |
| `python -m pytest -q -m "not browser"` | 352 passed, 28 deselected in 87.15s (0:01:27) |

## 브라우저·호환 실행

- test_foundation_browser: /와 /next/에서 고객사·제품·KIT·견적요청·견적서·수주·메일을
  두 차례 순회. 최초 overview/products 각각 1회, 전환마다 각각 1회, 메모 저장 POST
  1회 및 DB 저장 결과, 재import 시 재초기화 없음, 콘솔/정적 파일 오류 없음 확인.
  저장하지 않은 입력을 두고 이동을 거부하면 입력과 주소가 유지되고 허용하면 이동한다.
- 기존 test_product_dialog: 제품 입력/편집/복사, 조합·견적서 편집과 입력 보존을 포함.
- browser_permissions: 두 사용자의 동일 문서 열람, 복합 저장, 권한 회수와 메일 확인.
- browser_sync: 별도 CLI 프로세스, 합성 수집/답장/접수/원본 연결, 루트와 하위 경로 확인.
- check_gunicorn: 실제 워커 2개에서 저장 충돌/롤백/워커 교체 확인.
- browser_mail.py: 두 경로 각각 UUID 임시 스키마에 마이그레이션과 samples.insert를
  수행한 뒤 `python browser_mail.py / 18781`, `python browser_mail.py /next/ 18782`를
  별도 프로세스로 실행했다. 두 경로 PASS/exit 0, 종료 후 스키마 삭제. 실제 송수신 없음.
- test_identity/test_wsgi 및 전체 기존 검사: 사용자·후보 제공자, 앱 독립성, 메일
  공개 함수 계약, 권한/이력, 동시 저장/롤백 검사 통과.

## Docker

```sh
docker build -t pcb-desk:issue64-review .
docker run --rm --network <테스트 네트워크> -e DATABASE_URL='<테스트 DB DSN>' pcb-desk:issue64-review python -m alembic upgrade head
docker run --network <테스트 네트워크> -p 127.0.0.1::8765 -e DATABASE_URL='<테스트 DB DSN>' pcb-desk:issue64-review python app.py --host 0.0.0.0
docker run --network <테스트 네트워크> -p 127.0.0.1::8765 -e DATABASE_URL='<테스트 DB DSN>' pcb-desk:issue64-review python app.py --host 0.0.0.0 --base-path /next/
```

빌드 exit 0, 실행 사용자 nobody. 각 컨테이너에 HTTP와 Playwright/Chromium으로
접속하여 HTML, overview/products API, 새 CSS와 module/import, 7개 화면 전환,
Python 파일과 상위 경로 접근 차단을 확인했다. 두 컨테이너 모두 PASS였다.
마이그레이션은 새 테스트 DB에만 적용했다. 기존 compose와 실행 명령은 변경하지 않았다.

## 독립 리뷰와 후속 인계

초기 별도 리뷰어가 기준 커밋과 전체 working tree diff(신규 파일 포함), 설계·계획·검증
문서를 독립 검토했으나 신규 blueprint에 공통 정책이 빠진 문제는 발견하지 못했다.
이후 후속 리뷰에서 P1 사용자 식별, P2 이력/캐시 정책과 검사 누락, P3 의존 방향
문구를 지적했고 아래와 같이 보완했다.
공개 factory, classic/module 순서·전역 연결, 오류 status, 정적 허용 목록, 하위 경로,
Docker 포함 범위, 업무·권한·이력 코드 보존과 수집 목록을 확인했다.

리뷰어가 `python -m pytest -q test_foundation.py test_foundation_browser.py test_base_path.py test_wsgi.py`를
별도 실행하여 **22 passed (7.74초)**를 확인했다. 기본 350→356 및 명시 14→14의
누락·중복 0도 독립 대조했다. 전체·마커·Docker·browser_mail 결과는 실행 로그를
검토했으며 이 항목을 모두 독립 재실행했다고 주장하지 않는다.

구현 중 발견한 수집 마커의 decorator 위치 오류와 브라우저 selector 오류는
최종 리뷰 전에 수정하고 전체/관련 검사를 재실행했다. 후속 #65는 고객사 모듈의
서버·화면·검사를 함께 이전하면서 등록 목록과 기존 응답/전역 어댑터를 사용한다.

## 후속 리뷰 보완

- P1: 사용자 식별을 backend 앱 조립 단계로 옮겼다. 실제 등록된 모든 업무 blueprint와
  중첩 blueprint에서 요청당 한 번 사용자 snapshot을 만들며 독립/외부 제공자를 유지한다.
  미등록 경로, 미지원 메서드와 접두사 redirect는 제공자를 호출하지 않는다.
- P2: history.WriteError의 기존 500 JSON과 200 응답 no-store를 앱 수준에 등록했다.
  기존 삭제 경로는 오류에도 no-store를 붙이는 특수 계약만 app.py에 남겼다.
- P2 검사: 루트와 /next/에서 외부/독립 사용자, 후보, 중첩 blueprint, 401/503,
  권한 허용/거부, 500 오류 본문, 캐시 정책, 미등록 경로의 404/400/501/308을 검사했다.
  실제 임시 DB에서 사용자 이력과 업무/이력 동시 롤백도 확인했다.
- P3: 업무 모듈은 common을 사용할 수 있고 common은 업무 모듈을 import하지 않는다고
  개발 지침을 수정했다.

신규 무DB 정책 검사는 수정 전 16 failed/4 passed에서 수정 후 20 passed로 바뀌었다.
테스트 fixture의 중복 endpoint 이름과 DSN 암호 생략 문제는 검사 구성 오류로 수정했다.
추가 DB 검사 4개를 포함한 test_foundation.py는 28 passed였다. 임시 DB 정책 검사는
common과 contract에 모두 속하며 기본 전체 수집은 356에서 380으로 늘었다.

수정 후 `python -m pytest -q`는 **380 passed (141.12초)**, 별도 14개는
**14 passed (38.68초)**였다. 5개 마커 및 not browser도 위 표와 같이 모두 통과했다.
Docker를 다시 빌드하고 양경로의 HTML/API/자산/캐시/화면 전환을 확인했다.
browser_mail.py CLI도 /와 /next/에서 재실행하여 두 경로 모두 PASS/exit 0이었다.

별도 리뷰어가 기준 `8892956` 대비 수정 diff와 사용자 리뷰 4개 항목을 재검토하여
모두 해결되었고 추가 결함이 없음을 확인했다. 다음 명령을 독립 실행하여
**92 passed (19.42초)**를 확인했다.

```sh
python -m pytest -q test_foundation.py test_identity.py test_permissions.py test_history.py test_wsgi.py test_base_path.py
```

기존 350개 및 명시 14개 node ID의 누락/중복은 다시 대조하여 모두 0이었다.

## 제한과 잔여 위험

실제 메일 서비스와 운영 자료는 검증 대상에서 제외했다. 별도 브라우저/워커 검사는
종전처럼 명시 파일 실행이 필요하다. 기존 classic script 전역 의존은 점진 이전을 위해
남아 있으며 app.js와 통신 wrapper의 제거 시점은 #70/#71이다. 모든 UI 조합을
새로 전수 검사한 것은 아니며 기존 회귀와 위에 명시한 브라우저 흐름을 실행했다.
새로운 업무 이전이나 스키마 변경은 없다. #65는 고객사 공개 인터페이스를 확정하고
같은 기준선과 등록 방식을 사용하여 시작할 수 있다.
