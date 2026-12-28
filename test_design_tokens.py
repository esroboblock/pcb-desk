"""화면의 색을 frontend/common/tokens.css 한곳에서 정하는지 본다. 기준은 docs/design-system.md 2절과 17절이다."""
import re
from pathlib import Path

import pytest

import app

pytestmark = pytest.mark.contract
ROOT = Path(__file__).parent
PAGES = ("index.html", "guest.html")
SHEETS = sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / "frontend").rglob("*.css"))
TOKENS = dict(re.findall(r"(--[\w-]+):([^;]+);", (ROOT / "frontend/common/tokens.css").read_text()))
# 인쇄하는 양식. 화면의 색이 바뀌어도 그대로여야 하므로 값을 직접 적는다.
FORM = re.compile(r"\.(sheet|sheetItems|sheetHead|sheetTotal|sheetTerms|sheetNotice|paper|specPaper|recallMark)(?![\w-])|#papers")
COLOR = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgb|hsl)a?\(|(?<![\w-])(?:white|black|red|gr[ae]y)(?![\w-])", re.I)


def styles(name):
    """파일의 CSS. 페이지는 <style> 안만 본다. 주석은 뺀다."""
    text = (ROOT / name).read_text()
    text = text if name.endswith(".css") else "\n".join(re.findall(r"<style>(.*?)</style>", text, re.DOTALL))
    return re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)


@pytest.mark.parametrize("name", [*PAGES, *(sheet for sheet in SHEETS if not sheet.endswith("tokens.css"))])
def test_colors_have_names(name):
    """토큰 파일과 인쇄하는 양식 밖에는 색을 직접 적지 않고, 선언한 이름만 쓴다."""
    text = styles(name)
    raw = [(selector.strip(), body) for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text) if COLOR.search(body) and not FORM.search(selector)]
    assert not raw
    # 두 번째 값이 있는 것은 화면이 재어 넣는 치수다.
    assert set(re.findall(r"var\((--[\w-]+)\)", text)) <= TOKENS.keys()


@pytest.mark.parametrize("page", PAGES)
def test_token_file_is_read_first(page):
    """이름을 선언한 파일을 가장 먼저 읽고, 페이지가 부르는 CSS는 모두 있어서 서버가 내준다."""
    linked = re.findall(r'<link rel="stylesheet" href="\./([^"]+)"', (ROOT / page).read_text())
    assert linked[0] == "frontend/common/tokens.css"
    assert all((ROOT / name).is_file() and name.removeprefix("frontend/") in app.FRONTEND_ASSETS for name in linked)
    assert page == "guest.html" or sorted(linked) == SHEETS


def contrast(one, other):
    def light(name):
        value = TOKENS[name]
        parts = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        red, green, blue = (part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts)
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    dark, bright = sorted((light(one), light(other)))
    return (bright + 0.05) / (dark + 0.05)


@pytest.mark.parametrize("text,grounds", [
    ("--text", ("--bg", "--surface", "--surface-2", "--primary-subtle-2", "--warning-subtle")),
    ("--text-muted", ("--bg", "--surface", "--surface-2", "--primary-subtle-2", "--warning-subtle")),
    ("--heading", ("--bg", "--surface")), ("--primary", ("--bg", "--surface", "--surface-2", "--primary-subtle-2")),
    ("--on-primary", ("--primary", "--primary-hover", "--success", "--danger", "--nav-bg")), ("--nav-text", ("--nav-bg",)),
    ("--success", ("--surface", "--success-subtle")), ("--warning", ("--surface", "--warning-subtle")), ("--danger", ("--surface", "--danger-subtle")),
])
def test_text_is_readable(text, grounds):
    assert {ground: round(contrast(text, ground), 2) for ground in grounds if contrast(text, ground) < 4.5} == {}


def test_focus_is_visible():
    """초점의 외곽선이 놓이는 바탕마다 3:1을 넘는다. 남색 단추 위에서는 넘지 않아 단추에서 띄워 그린다."""
    for ground in ("--bg", "--surface", "--surface-2", "--primary-subtle-2", "--nav-bg"):
        assert contrast("--focus", ground) >= 3, ground
