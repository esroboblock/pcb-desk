from test_spec_sheet import body, models, states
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
