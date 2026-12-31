# 견적서와 사양서 발행

## 초안, 발행, 정정

신규 견적은 메일 접수·분석·영업 인계와 작성 중에 같은 내부 ID를 사용한다. 목록과 메일의
‘초안 #’은 이 ID를 보여 준다. 번호가 없는 견적의 첫 발행만 당일 순번을 소비한다.
접수 시점에 번호를 받은 종전 견적은 그 번호로 발행한다. 개정은 직전 발행본의 사본으로
시작하고 수주에 쓰인 리비전과 가격 행은 유지한다. 고객에게 보낸 사실은 별도로 기록한다.

사양서 저장은 대기 모델을 초안에 확보한다. 모델을 빼고 저장하거나 초안을 취소하면 확보를 푼다.
다른 화면이 저장한 초안은 다시 읽어 작업한다. 발행할 때 주문 수량·납기·분석 상태와 사양을
다시 확인하고 작지번호 확정, 모델 투입, 초안 확보 해제, 발행본과 후속 작업 기록을 함께 처리한다.
데이터 전송 중 화면이 끊기면 같은 ID와 저장 버전으로 발행을 재시도한다.
회수 사유와 공정 기록은 원본에 남긴다. 정정은 원본을 연결한 새 초안에서 한다.
다른 사양서에서 이미 쓰는 모델은 새 초안에 추가할 수 없다.

## 앱을 조립하는 쪽

앱마다 문서 종류별로 다른 구성을 주입한다. 기본값은 빈 등록부다.
아래의 콜백들은 호출자가 구현한다. 버튼은 영역 안에 추가하고, 필드 변경 허용 목록은 편집기마다 정한다.
서버에서는 저장·발행 권한과 버전을 검사하고 확장 값을 저장할 때 검증 함수를 요구한다.

```python
from app import create_app
from backend.common.publication import Extension, Registry, retry

layout = Extension(version=2, read=read_layout, editor=open_layout, validate=check_layout,
                   region="제조 조건", fields=("panels",), buttons=("배치 검토",))
spec = Registry(modules={"layout": layout}, required={"issue": ("layout",)},
                forms={"drawing": (("layout",), render_drawing)}, default="drawing",
                tasks={"ledger": add_entry})
desk = create_app(documents={"spec": spec})
```

- 견적 등록 키는 `estimate`, 사양서 등록 키는 `spec`이다. 양식과 검증은 해당 레지스트리에만 적용된다.
- `editor(document, own, button)`와 `calculate`에는 저장 전 머리·행과 자기 값이 전달된다.
  취소는 `None`, 적용은 `{"fields": {"panels": "2"}, "value": {"rows": 2}}`를 돌려준다.
  기본 칸에는 등록한 값만 반영한다. 선택 모델, 수주 원수량, 상태, 번호는 편집 결과로 넣을 수 없다.
  `validate(document, own, issue)`는 거부할 때 업무 예외를 낸다. 서버의 기본 검사가 먼저 적용된다.
- `read(version, value)`는 구버전도 읽고 지원하지 않는 형식이면 예외를 낸다.
  `extensions`는 모듈 키별로 `version`과 `value`를 가진다. 초안 저장 시 바뀐 모듈만 넘긴다.
  변경하지 않은 모듈은 읽지 못해도 원래 JSONB를 보관한다.
- `required`는 동작별 필수 모듈이다. 이름은 save, issue, preview, print, pdf, excel이다.
  양식마다 별도로 필요한 모듈도 정할 수 있다. `render(frozen, decoded, action)`은 값이 고정된
  발행본과 해석된 확장 데이터로 미리보기·인쇄용 HTML 또는 다운로드 응답을 만든다.
  동작과 양식의 필수 목록을 합쳐 발행 당시 데이터가 있는지 확인한다. 편집을 시작할 때 주는
  빈 객체는 저장값으로 취급하지 않는다. 저장된 빈 값은 모듈의 `validate_output(value, action)`이
  판단한다. 필수 값이 해당 출력에 적합하지 않으면 `Conflict`로 이유를 알린다.
  PDF 저장은 pdf 동작으로 요청한다. 등록 양식이 HTML을 반환하면 그 내용을 인쇄 대화상자에서
  PDF로 저장하고, `application/pdf`를 반환하면 해당 파일을 내려받는다.
  앱에서 신뢰하는 양식만 등록하고 출력 문자열의 업무 값은 HTML 이스케이프한다.
  기본 양식 키는 `basic`이다. 출력 창에서 양식을 바꾸고 브라우저의 인쇄 / PDF 저장 또는
  엑셀 저장을 쓴다. 기본 엑셀은 수식으로 해석되지 않도록 문자열 셀로 만든 SpreadsheetML이다.
- `add_entry(db, identity, publication)`는 발행 커밋 직후 별도 연결에서 실행한다.
  외부 시스템에도 (종류, ID, 리비전, 작업명)을 멱등 키로 보낸다. 실패는 해당 키로 남는다.
  앱 컨텍스트와 DB 연결에서 `retry(db, "spec", sheet_id, 1, "ledger")`를 호출한다.
  같은 DB에 쓰는 후속 기록과 완료 플래그는 같은 트랜잭션에서 커밋된다.
  완료했거나 등록되지 않은 작업 키에는 실행할 행이 없다.
  대기 확인은 `SELECT kind,document_id,revision,task FROM publication_task WHERE NOT done`이다.

## 0041에서 전환과 복구

앱이 쓰기를 멈춘 상태에서 백업을 확보하고 기존 번호, 발행 리비전과 가격·수주 참조,
작지번호·QR과 공정 이력을 확인한다. 격리 환경에서 `alembic upgrade head`를 실행한 뒤
같은 키와 내용을 대조한다. 0042는 기존 문서에 발행 메타데이터를 만들어 넣지 않는다.
전환 전 발행 자료는 기존 양식으로 출력한다. 번호가 있는 미발행 견적도 발행할 때까지 출력할 수 없다. 옛 자료에 없던 값은 복원하지 않는다.

전환 뒤 작성한 확장 데이터나 사양서 초안, 신규 발행 이력이 있으면 다운그레이드를 거절한다.
전환 전 백업과 그 시점의 앱으로 복구한다. 명시적으로 0041로 내릴 수 있는 경우에도
0041이 모든 견적에 번호를 요구하므로 번호 없는 견적에는 한국 날짜 순번을 배정한다.
0042를 다시 적용해도 이미 있는 번호를 보존한다.
