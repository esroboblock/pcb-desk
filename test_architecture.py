"""모듈 사이의 의존 방향과 배포에 담는 파일의 목록."""
import ast
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from graphlib import TopologicalSorter
from pathlib import Path

import pytest

import app

pytestmark = pytest.mark.common

ROOT = Path(__file__).parent
FLASK = {"flask", "werkzeug", "app", "backend", "backend.common.request", "backend.common.responses"}


def runtime(pattern):
    """저장소 바로 아래에서 검사가 아닌 파일의 이름."""
    return {path.name for path in ROOT.glob(pattern)
            if not path.name.startswith(("test_", "browser_", "check_")) and path.name != "conftest.py"}


def module_name(path):
    parts = path.relative_to(ROOT).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


MODULES = {module_name(path): path for path in
           [*(ROOT / name for name in runtime("*.py")), *(ROOT / "backend").rglob("*.py")]}


def imports(name):
    """이 모듈이 불러오는 모듈의 이름. 함수 안에서 불러오는 것도 센다."""
    path = MODULES[name]
    package = name if path.name == "__init__.py" else name.rpartition(".")[0]
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            above = package.rsplit(".", node.level - 1)[0] if node.level else ""
            source = ".".join(filter(None, (above, node.module)))
            # from backend.products import service는 그 안의 모듈을 부르는 것이다.
            inner = {f"{source}.{alias.name}" for alias in node.names}
            found |= inner & MODULES.keys() if inner <= MODULES.keys() else {source, *(inner & MODULES.keys())}
    return found


def test_services_do_not_use_the_web():
    services = [name for name in MODULES if name.endswith(".service")]
    assert len(services) > 3
    for name in services:
        used = {part for part in imports(name) if part in FLASK or part.split(".")[0] in ("flask", "werkzeug")}
        assert not used, (name, used)
    assert not imports("backend.common.documents")


def test_common_does_not_know_business():
    allowed = {"history", "identity", "backend.common"}
    for name in MODULES:
        if name.startswith("backend.common"):
            used = {part for part in imports(name) & MODULES.keys() if not part.startswith("backend.common")}
            assert used <= allowed, (name, used)


def test_modules_have_no_cycles():
    # 샘플과 데모는 서비스를 모두 쓰는 실행용 파일이라 서로를 부른다.
    graph = {name: imports(name) & MODULES.keys() for name in MODULES if name not in ("samples", "demo")}
    assert graph["backend.estimates.sheet"] >= {"backend.common.documents", "backend.kits.service"}
    TopologicalSorter(graph).prepare()


def test_each_module_imports_alone():
    """다른 모듈이 먼저 불러온 덕에 되는 순환을 찾으려고 모듈마다 새 프로세스에서 불러온다."""
    def load(name):
        return name, subprocess.run([sys.executable, "-c", f"import {name}"], cwd=ROOT, capture_output=True, text=True)

    with ThreadPoolExecutor(8) as pool:
        failed = {name: result.stderr[-500:] for name, result in pool.map(load, MODULES) if result.returncode}
    assert not failed


def test_image_has_every_runtime_file():
    files = runtime("*.py") | runtime("*.js") | runtime("*.css") | runtime("*.html")
    copied = re.search(r"^COPY alembic\.ini (.+) \./$", (ROOT / "Dockerfile").read_text(), re.MULTILINE)[1].split()
    assert sorted(copied) == sorted(files)
    sent = {line[1:] for line in (ROOT / ".dockerignore").read_text().splitlines() if line.startswith("!")}
    assert files <= sent and {"backend/**", "frontend/**", "migrations/"} <= sent


def test_every_screen_file_is_served(db):
    frontend = {path.relative_to(ROOT / "frontend").as_posix() for path in (ROOT / "frontend").rglob("*") if path.is_file()}
    assert sorted(app.FRONTEND_ASSETS) == sorted(frontend)
    client = app.create_app().test_client()
    for filename in runtime("*.js") | runtime("*.css"):
        assert client.get("/" + filename).status_code == 200, filename
