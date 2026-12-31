import pytest

from test_spec_sheet import body, models, states  # noqa: F401
from test_transactions import post, simultaneous


def test_claim_and_issue(db, models, web):
    url = web + "/specs"
    data = body(db, models[0])
    assert simultaneous(url, data, data) == [201, 409]
    sid, number, version = db.execute("SELECT id,number,version FROM spec_sheet").fetchone()
    assert number is None and states(db)[0] == ("대기", None)
    draft = dict(data, sheet=sid, version=version)
    assert post(url, draft) == 204
    assert post(url, draft) == 409
    issue = dict(sheet=sid, version=version+1, action="issue")
    assert simultaneous(url, issue, issue) == [204, 204]
    assert states(db)[0] == ("투입", sid)
    assert db.execute("SELECT count(*) FROM spec_number").fetchone() == (1,)
    assert post(url, dict(draft, version=version+2)) == 409


def test_extension_outage_retry_and_form(db, models, monkeypatch):
    import app
    from backend.common.publication import Registry, Extension, retry
    from backend.common.documents import Conflict

    monkeypatch.setenv("DATABASE_URL", db.info.dsn)
    events = []
    def deliver(conn, identity, published):
        events.append(identity)
        if len(events) == 1:
            raise RuntimeError("연계 중단")
        conn.execute("INSERT INTO ledger VALUES(%s)", (published["number"],))

    db.execute("CREATE TABLE ledger(number text PRIMARY KEY)")
    def check(document, own, issue):
        if issue and own.get("layout") != "원본":
            raise Conflict("배치 확인")

    def render(document, decoded, action):
        return f'{action} {decoded["layout"]["layout"]} {document["number"]}'
    module = Extension(version=2, read=lambda version, value: value if version in (1, 2) else None, validate=check)
    setup = Registry(modules={"layout": module}, required={"issue": ("layout",)},
                     tasks={"ledger": deliver}, forms={"drawing": (("layout",), render)})
    desk = app.create_app(documents={"spec": setup})
    user = desk.test_client()
    data = body(db, models[0], extensions={"layout": dict(layout="원본")})
    assert user.post("/specs", json=data).status_code == 201
    path = "/documents/spec/1/1/"
    for target in ("preview", "pdf", "excel", "print"):
        assert user.get(path+target).status_code == 409
    db.execute("""UPDATE spec_sheet SET extensions=jsonb_set(extensions,'{layout,version}','1')""")
    original, = db.execute("SELECT extensions FROM spec_sheet").fetchone()
    setup.modules.clear()
    assert user.post("/specs", json=body(db, models[0], sheet=1, version=1)).status_code == 204
    assert db.execute("SELECT extensions FROM spec_sheet").fetchone() == (original,)
    issue = dict(action="issue", sheet=1, version=2)
    assert user.post("/specs", json=issue).status_code == 409
    assert states(db)[0] == ("대기", None)
    setup.modules["layout"] = module
    assert user.post("/specs", json=issue).status_code == 204
    assert states(db)[0] == ("투입", 1)
    assert len(events) == 1 and db.execute("SELECT count(*) FROM ledger").fetchone() == (0,)
    with desk.app_context():
        assert retry(db, "spec", 1, 1, "ledger")
        assert not retry(db, "spec", 1, 1, "ledger")
    for _ in range(2):
        assert user.get(path+"print?form=drawing").text.startswith("print 원본 ")
    module.read = lambda version, value: None
    assert user.get(path+"print?form=drawing").status_code == 409
    module.read = None
    assert user.get(path+"print?form=drawing").status_code == 409
    assert user.get(path+"print").json["extensions"] == original
    assert len(events) == 2 and events[0] == events[1]
    assert db.execute("SELECT count(*) FROM ledger").fetchone() == (1,)


def test_abort_by_colleague_and_revalidate(db, models, monkeypatch):
    import app
    import identity

    monkeypatch.setenv("DATABASE_URL", db.info.dsn)
    permissions = {"specifications"}
    monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor("designer", "사양", permissions))
    staff = app.create_app().test_client()
    initial = body(db, *models[:2])
    assert staff.post("/specs", json=initial).status_code == 201
    assert staff.post("/specs", json=dict(initial, number="DUP")).status_code == 409
    assert staff.post("/specs", json=dict(initial, extra={}, version=1)).status_code == 400
    monkeypatch.setattr(identity, "DEFAULT_USER", identity.Actor("partner", "동료", permissions))
    assert staff.post("/specs", json=body(db, models[1], sheet=1, version=1)).status_code == 204
    assert staff.post("/specs", json=body(db, models[0])).status_code == 201
    assert staff.post("/specs/1/cancel", json={"version": 1}).status_code == 409
    assert staff.post("/specs/1/cancel", json={"version": 2}).status_code == 204
    assert staff.post("/specs", json=body(db, models[1])).status_code == 201
    request = dict(action="issue", sheet=2, version=1)
    # 발행 시 재검사 실패와 직접 호출 우회 시도는 초안과 번호를 그대로 둔다.
    db.execute("UPDATE order_model SET analysis='분석' WHERE id=%s", (models[0],))
    assert staff.post("/specs", json=request).status_code == 409
    assert staff.post("/specs", json=dict(request, number="X")).status_code == 400
    assert db.execute("SELECT count(number) FROM spec_sheet").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM spec_claim").fetchone() == (2,)


def test_extension_editor_and_atomic_rollback(db, models, monkeypatch):
    import app
    from backend.common.publication import Registry, Extension

    monkeypatch.setenv("DATABASE_URL", db.info.dsn)
    def edit(document, stored, button):
        if button == '취소':
            return None
        if button == '변조':
            return {"fields": {"model": "99"}, "value": {"layout": "대체"}}
        return dict(fields={"panels": document["head"]["cells"]["panels"]}, value={"layout": "검토"})

    def validate(document, value, issue):
        if issue:
            raise app.Conflict("제조 조건을 다시 확인해 주세요.")

    extension = Extension(fields=("panels",), editor=edit, validate=validate)
    desk = app.create_app(documents={"spec": Registry(modules={"layout": extension})})
    user = desk.test_client()
    path = "/documents/spec/editor/layout"
    data = body(db, models[0])
    data["head"]["cells"]["panels"] = "19"
    payload = dict(document=data, extensions={})
    assert user.post(path, json=dict(payload, button="취소")).json == {}
    assert user.post(path, json=dict(payload, button="변조")).status_code == 400
    assert user.post(path, json=dict(payload, button="확정")).json == dict(fields=dict(panels="19"), value=dict(layout="검토"))
    assert user.post("/specs", json=data).status_code == 201
    request = dict(sheet=1, version=1, action="issue")
    assert user.post("/specs", json=request).status_code == 409
    assert db.execute("SELECT number,version,head->'cells'->>'panels' FROM spec_sheet").fetchone() == (None, 1, "19")
    assert states(db)[0] == ("대기", None)
    assert db.execute("SELECT count(*) FROM spec_number").fetchone() == (0,)
    extension.validate = None
    assert user.post("/specs", json=request).status_code == 204
    assert user.post("/specs", json=body(db, models[0], source=1)).status_code == 409
    assert user.post("/spec-recall", json=dict(sheet=1, version=2, moves=0, reason="정정")).status_code == 204
    assert user.post("/specs", json=body(db, models[0], source=1)).status_code == 201
    assert db.execute("SELECT source_id FROM spec_sheet WHERE number IS NULL").fetchone() == (1,)


@pytest.mark.parametrize("action", ["preview", "print", "pdf", "excel"])
@pytest.mark.parametrize("scope", ["form", "action"])
def test_output_needs_frozen_data(db, models, monkeypatch, action, scope):
    import app
    from backend.common.publication import Registry, Extension
    from backend.common.documents import Conflict

    monkeypatch.setenv("DATABASE_URL", db.info.dsn)
    runs = []

    def validate(value, operation):
        if not value.get("points"):
            raise Conflict("좌표가 비어 있습니다.")

    def render(frozen, decoded, operation):
        runs.append(operation)
        return str(decoded["drawing"]["points"])

    module = Extension(version=2, validate_output=validate)
    config = Registry(modules={"drawing": module}, forms={"plan": (("drawing",) if scope == "form" else (), render)})
    client = app.create_app(documents={"spec": config}).test_client()
    url = "/documents/spec/1/1/" + action
    assert client.post("/specs", json=body(db, models[0])).status_code == 201
    assert client.post("/specs", json=dict(action="issue", sheet=1, version=1)).status_code == 204
    if scope == "action":
        config.required[action] = ("drawing",)
    target = url + "?form=plan"
    assert client.get(target).status_code == 409
    assert client.get(url).status_code == (200 if scope == "form" else 409)
    assert not runs
    config.modules.clear()
    assert client.get(target).status_code == 409
    config.modules["drawing"] = module
    from psycopg.types.json import Jsonb

    def frozen(version, points):
        entry = {"drawing": {"version": version, "value": {"points": points}}}
        db.execute("UPDATE spec_sheet SET publication=jsonb_set(publication,'{extensions}',%s)", (Jsonb(entry),))

    frozen(2, [])
    assert "좌표" in client.get(target).json["message"]
    frozen(1, [3])
    assert client.get(target).status_code == 409
    module.read = lambda v, val: {"points": val["points"] + [4]} if v == 1 else None
    assert client.get(target).text == "[3, 4]"
    assert db.execute("SELECT publication#>'{extensions,drawing,value,points}' FROM spec_sheet").fetchone() == ([3],)
    module.read = None
    frozen(2, [5])
    config.modules.clear()
    assert client.get(target).status_code == 409
    if scope == "form":
        assert client.get(url).status_code == 200
    config.modules["drawing"] = module
    assert client.get(target).text == "[5]"
    assert runs == [action, action]


def test_first_extension_save_and_required_issue(db, models, monkeypatch):
    import app
    from backend.common.publication import Extension, Registry

    monkeypatch.setenv("DATABASE_URL", db.info.dsn)
    seen = []
    config = Registry(modules={"extra": Extension(validate=lambda doc, own, issue: seen.append(own))},
                      required={"issue": ("extra",)})
    client = app.create_app(documents={"spec": config}).test_client()
    data = body(db, models[0])
    assert client.post("/specs", json=data).status_code == 201
    assert seen == [{}]
    assert client.post("/specs", json=dict(sheet=1, version=1, action="issue")).status_code == 409
    config.required["save"] = ("extra",)
    draft = dict(data, sheet=1, version=1)
    assert client.post("/specs", json=draft).status_code == 409
    assert client.post("/specs", json=dict(draft, extensions={"extra": {}})).status_code == 204
    assert client.post("/specs", json=dict(sheet=1, version=2, action="issue")).status_code == 204
    assert seen == [{}, {}, {}]
    assert db.execute("SELECT publication->'extensions' FROM spec_sheet").fetchone() == (
        {"extra": {"version": 1, "value": {}}},)


def test_validator_without_stored_data(db, models, monkeypatch):
    import app
    from backend.common.publication import Extension, Registry
    from backend.common.documents import Conflict

    def check(document, value, issue):
        assert value == {}
        if not issue and document["head"]["cells"].get("company") == "검증 거부":
            raise Conflict("입력 검증 거절")

    monkeypatch.setenv("DATABASE_URL", db.info.dsn)
    config = Registry(modules={"review": Extension(validate=check)}, required={"pdf": ("review",)})
    client = app.create_app(documents={"spec": config}).test_client()
    data = body(db, models[0], extensions={})
    data["head"]["cells"]["company"] = "검증 거부"
    assert client.post("/specs", json=data).status_code == 409
    data["head"]["cells"]["company"] = "통과"
    assert client.post("/specs", json=data).status_code == 201
    sid, = db.execute("SELECT id FROM spec_sheet").fetchone()
    assert client.post("/specs", json=dict(action="issue", sheet=sid, version=1)).status_code == 204
    assert client.get(f"/documents/spec/{sid}/1/pdf").status_code == 409
    assert client.get(f"/documents/spec/{sid}/1/print").json["extensions"] == {}
