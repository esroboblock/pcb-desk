import json
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

import pytest

import app
from conftest import handoff_data


pytestmark = pytest.mark.contract


@pytest.mark.parametrize("web", ["/next", "/tools/pcb/"], indirect=True)
def test_mounted_routes(web, quote, db):
    web += "/"
    with urlopen(web.rstrip("/") + "?source=parent", timeout=3) as response:
        assert response.url == web + "?source=parent"
        assert response.status == 200
    with urlopen(web + "data", timeout=3) as response:
        assert json.load(response)[0]["qid"] == quote
    with urlopen(web + "estimates", data=json.dumps(handoff_data(db, quote)).encode(), timeout=3) as response:
        assert response.headers["Location"] == urlsplit(web).path + "#estimates/1"
    with urlopen(web + "products", timeout=3) as response:
        assert len(json.load(response)["estimates"][0]["sheet"]["rows"]) == 2
    with urlopen(web + "frontend/estimates/sheet.js", timeout=3) as response:
        assert response.headers["Content-Type"] == "text/javascript; charset=utf-8"
    with urlopen(web + "records/estimates/1", timeout=3) as response:
        assert "blocked" in json.load(response)
    copy = app.copy_estimate(db, 1)
    url = web + f"records/estimates/{copy}"
    with urlopen(url, timeout=3) as response:
        assert json.load(response) == {"links": [], "count": 2, "revisions": 0}
    with urlopen(Request(url, method="DELETE", headers={"X-Item-Count": "2"}), timeout=3) as response:
        assert response.status == 200
    for wrong in (web + "next/data", urljoin(web, "/data")):
        with pytest.raises(HTTPError) as error:
            urlopen(wrong, timeout=3)
        assert error.value.code == 404


def test_mounted_server_rejects_demo(db):
    db.execute("CREATE TABLE demo_state (seeded boolean)")
    with pytest.raises(SystemExit, match="데모"):
        app.main(["--port", "0", "--base-path", "/next"])
    with pytest.raises(app.StartupError, match="데모"):
        app.create_app(base_path="/next")
