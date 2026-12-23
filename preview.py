"""메일 첨부의 미리 보기.

첨부는 바깥에서 온 믿을 수 없는 파일이다. 이름 끝으로 종류를 고르고 파일 앞부분의 표식까지 맞아야 보여 주며,
화면은 여기서 정한 종류만 쓴다. 글자와 엑셀의 값은 글자로만 보내고 매크로와 수식은 읽지 않는다.
"""
import io
import json
import math
import posixpath
import re
import struct
import unicodedata
import zipfile
import zlib
from datetime import datetime, timedelta
from xml.parsers import expat

IMAGES = {
    "png": ("image/png", rb"\x89PNG\r\n\x1a\n"),
    "jpg": ("image/jpeg", rb"\xff\xd8\xff"),
    "jpeg": ("image/jpeg", rb"\xff\xd8\xff"),
    "gif": ("image/gif", rb"GIF8[79]a"),
    "bmp": ("image/bmp", rb"BM"),
    "webp": ("image/webp", rb"RIFF.{4}WEBP"),
}
KINDS = {"pdf": "pdf", **dict.fromkeys(IMAGES, "image"), **dict.fromkeys(("txt", "csv", "log"), "text"),
         **dict.fromkeys(("xlsx", "xlsm"), "sheet")}
# 두 번 누르면 바로 실행되는 파일
PROGRAMS = frozenset("""
    exe com scr pif bat cmd msi msp msix appx appref-ms application gadget cpl dll ocx sys xll
    js jse vbs vbe wsf wsh wsc sct ps1 psm1 hta jar jnlp lnk url scf reg inf msc chm sh command
""".split())

MAX_TEXT = 100_000  # 글자 파일에서 보여 주는 글자 수
MAX_SHEETS, MAX_ROWS, MAX_COLS = 8, 400, 40
MAX_XML, MAX_TAGS = 40 * 1024 * 1024, 2_000_000  # 엑셀 파일 하나에서 압축을 풀어 읽는 크기와 태그 수
MAX_PARTS = 5000
MAX_FORMAT = 255  # 엑셀이 허용하는 서식 글자 수
MAX_CELL, MAX_CELLS = 2000, 1_000_000  # 칸 하나와 엑셀 파일 전체에서 보여 주는 글자 수

BROKEN = "엑셀 파일을 읽지 못했습니다. 파일이 깨졌거나 엑셀 파일(xlsx)이 아닙니다."
TOO_BIG = "압축을 풀면 너무 커서 미리 볼 수 없습니다."


class Refused(Exception):
    """받거나 볼 수 없는 첨부. 메시지는 화면에 그대로 보여 준다."""


def ending(filename):
    # 윈도우는 이름 끝의 점과 빈칸을 떼고 연다. 보이지 않는 글자로 끝을 숨긴 이름도 같은 것으로 본다.
    name = "".join(c for c in filename if unicodedata.category(c) not in ("Cc", "Cf"))
    _, dot, last = re.sub(r"[\s.]+$", "", name).lower().rpartition(".")
    return last if dot else ""


def kind(filename):
    """pdf, image, text, sheet, 실행 파일이면 blocked, 내려받기만 하는 파일이면 빈 글자."""
    last = ending(filename)
    return "blocked" if last in PROGRAMS else KINDS.get(last, "")


def check(filename):
    """실행 파일은 내려받지도 못하게 한다."""
    if kind(filename) == "blocked":
        raise Refused("실행 파일이라 받거나 볼 수 없습니다.")


def view(filename, content):
    """미리 볼 내용의 (MIME, 바이트). 글자와 엑셀은 화면이 글자로 넣을 JSON이다."""
    check(filename)
    what = kind(filename)
    if not content:
        raise Refused("빈 파일입니다.")
    if what == "pdf":
        # PDF 보기 프로그램은 앞 1,024바이트 안에 표식이 있으면 PDF로 연다.
        if b"%PDF-" not in content[:1024]:
            raise Refused("이름은 PDF이지만 내용이 PDF가 아닙니다.")
        return "application/pdf", content
    if what == "image":
        mime, mark = IMAGES[ending(filename)]
        if not re.match(mark, content, re.DOTALL):
            raise Refused("이름과 내용의 그림 종류가 다르거나 그림이 아닙니다.")
        return mime, content
    if what == "text":
        return "application/json", json.dumps(read_text(content)).encode()
    if what == "sheet":
        return "application/json", json.dumps(read_workbook(content)).encode()
    raise Refused("미리 볼 수 없는 종류의 파일입니다.")


def read_text(content):
    # 엑셀이 저장한 한글 csv는 CP949, 유니코드 텍스트는 표식이 붙은 UTF-16이다.
    wide = content[:2] in (b"\xff\xfe", b"\xfe\xff")
    for encoding in ("utf-16",) if wide else ("utf-8-sig", "cp949"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            pass
    else:
        raise Refused("UTF-8이나 CP949로 적힌 글자 파일이 아니라 볼 수 없습니다.")
    if "\0" in text:
        raise Refused("글자 파일이 아니라 볼 수 없습니다.")
    notes = [f"앞 {MAX_TEXT:,}자까지만 보입니다. 전체 {len(text):,}자"] if len(text) > MAX_TEXT else []
    return {"text": text[:MAX_TEXT], "notes": notes}


class Workbook:
    """압축된 XML을 조금씩 풀어 읽는다."""

    def __init__(self, content):
        self.zip = zipfile.ZipFile(io.BytesIO(content))
        if len(self.zip.infolist()) > MAX_PARTS:
            raise Refused(TOO_BIG)
        self.parts = {part.filename.lower(): part for part in self.zip.infolist()}
        self.left, self.tags = MAX_XML, MAX_TAGS

    def read(self, name, start, end=None, data=None):
        """start(이름, 속성), end(이름), data(글자)를 부른다. 이름에서 네임스페이스 접두사는 뗀다."""
        part = self.parts.get(name.lower())
        if not part or part.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise Refused(BROKEN)
        if part.flag_bits & 1:
            raise Refused("암호가 걸린 파일이라 볼 수 없습니다.")
        # zipfile은 적힌 크기까지만 푼다. 작게 속여 적으면 거기서 끊겨 깨진 파일이 된다.
        self.left -= part.file_size
        if self.left < 0:
            raise Refused(TOO_BIG)

        def opened(tag, attrs):
            self.tags -= 1
            if self.tags < 0:
                raise Refused(TOO_BIG)
            start(tag.rpartition(":")[2], attrs)

        parser = expat.ParserCreate()
        parser.buffer_text = True
        parser.StartDoctypeDeclHandler = refuse_dtd
        parser.StartElementHandler = opened
        if end:
            parser.EndElementHandler = lambda tag: end(tag.rpartition(":")[2])
        if data:
            parser.CharacterDataHandler = data
        with self.zip.open(part) as file:
            while chunk := file.read(65536):
                parser.Parse(chunk, False)
        parser.Parse(b"", True)

    def links(self, name):
        """문서가 가리키는 파일. {관계 ID: (종류, 경로)}"""
        folder, file = posixpath.split(name)
        found = {}

        def start(tag, attrs):
            if tag == "Relationship" and attrs.get("TargetMode") != "External":
                path = posixpath.normpath(posixpath.join("/", folder, attrs["Target"])).lstrip("/")
                found[attrs["Id"]] = (attrs["Type"].rpartition("/")[2], path)

        self.read(posixpath.join(folder, "_rels", file + ".rels"), start)
        return found


def refuse_dtd(*_):
    raise Refused("문서 형식 정의(DTD)가 든 파일이라 안전을 위해 열지 않습니다.")


def read_workbook(content):
    if content.startswith(b"\xd0\xcf\x11\xe0"):
        raise Refused("암호가 걸렸거나 예전 형식(xls)의 엑셀 파일이라 볼 수 없습니다.")
    try:
        return workbook(Workbook(content))
    except (zipfile.BadZipFile, zlib.error, expat.ExpatError, struct.error, EOFError, LookupError, StopIteration,
            ValueError, OverflowError, NotImplementedError, RuntimeError):
        raise Refused(BROKEN) from None


def workbook(book):
    main = next(path for kind_, path in book.links("").values() if kind_ == "officeDocument")
    links = book.links(main)
    sheets, hidden, epoch = [], 0, datetime(1899, 12, 30)

    def start(tag, attrs):
        nonlocal hidden, epoch
        if tag == "workbookPr" and attrs.get("date1904") in ("1", "true"):
            epoch = datetime(1904, 1, 1)
        elif tag == "sheet":
            link = next(value for key, value in attrs.items() if key.endswith(":id"))
            what, path = links[link]
            if attrs.get("state") in ("hidden", "veryHidden"):
                hidden += 1
            elif what == "worksheet":
                sheets.append((attrs["name"][:100], path))

    book.read(main, start)
    if not sheets:
        raise Refused("볼 수 있는 시트가 없습니다.")
    notes = [f"시트 {len(sheets)}개 가운데 앞 {MAX_SHEETS}개만 보입니다."] if len(sheets) > MAX_SHEETS else []
    if hidden:
        notes.append(f"숨긴 시트 {hidden}개는 보이지 않습니다.")
    grids = [(name, read_sheet(book, path)) for name, path in sheets[:MAX_SHEETS]]
    # 함께 쓰는 글자와 서식은 보여 줄 칸이 쓰는 것만 읽는다.
    parts = dict(links.values())
    needed = {int(cell["text"]) for _, grid in grids for cell in grid["cells"].values() if cell["type"] == "s"}
    strings = read_strings(book, parts["sharedStrings"], needed) if needed else {}
    formats = read_formats(book, parts["styles"]) if "styles" in parts else []
    result, room = [], MAX_CELLS
    for name, grid in grids:
        shown, lost = {}, False
        for at, cell in grid["cells"].items():
            text = shown_value(cell, strings, formats, epoch)
            if len(text) > MAX_CELL:
                text = text[:MAX_CELL] + "…"
                lost = True
            if len(text) > room:
                text = ""
                lost = True
            room -= len(text)
            if text:
                shown[at] = text
        result.append({"name": name, **lay_out(shown, grid["merges"]),
                       "notes": grid["notes"] + ["글자가 많아 일부만 보입니다."] * lost})
    return {"sheets": result, "notes": notes}


def read_sheet(book, path):
    """앞부분의 칸을 {(줄, 칸): 종류·서식·글자}로 읽는다. 계산식은 읽지 않고 저장된 값만 쓴다."""
    cells, merges = {}, []
    row = col = -1
    cell = None
    into = skip = False
    more_rows = more_cols = concealed = False
    uncalculated = 0

    def start(tag, attrs):
        nonlocal row, col, cell, into, skip, concealed
        if tag == "c":
            place = attrs.get("r")
            line, col = position(place) if place else (row, col + 1)
            cell = {"at": (line, col), "type": attrs.get("t", "n"), "style": int(attrs.get("s", 0)), "text": "", "formula": False}
        elif tag == "row":
            row = int(attrs["r"]) - 1 if "r" in attrs else row + 1
            col = -1
            concealed = concealed or row < MAX_ROWS and attrs.get("hidden") in ("1", "true")
        elif tag == "col":
            concealed = concealed or int(attrs["min"]) <= MAX_COLS and attrs.get("hidden") in ("1", "true")
        elif tag == "mergeCell":
            merges.append(attrs["ref"])
        elif cell:
            if tag == "f":
                cell["formula"] = True
            elif tag == "rPh":
                skip = True
            elif tag in ("v", "t"):
                into = not skip

    def end(tag):
        nonlocal cell, into, skip, more_rows, more_cols, uncalculated
        if tag in ("v", "t"):
            into = False
        elif tag == "rPh":
            skip = False
        elif tag == "c" and cell:
            line, column = cell.pop("at")
            if cell["text"]:
                more_rows = more_rows or line >= MAX_ROWS
                more_cols = more_cols or line < MAX_ROWS and column >= MAX_COLS
            if line < MAX_ROWS and column < MAX_COLS:
                uncalculated += cell["formula"] and not cell["text"] and cell["type"] != "str"
                if cell["text"]:
                    cells[line, column] = cell
            cell = None

    def data(text):
        if into and cell and len(cell["text"]) <= MAX_CELL:
            cell["text"] += text

    book.read(path, start, end, data)
    notes = [note for wanted, note in (
        (more_rows, f"앞 {MAX_ROWS}줄까지만 보입니다."),
        (more_cols, f"앞 {MAX_COLS}칸까지만 보입니다."),
        (concealed, "엑셀에서 숨긴 줄이나 칸도 함께 보입니다."),
        (uncalculated, f"계산한 값이 저장되지 않은 수식 {uncalculated}칸은 비어 있습니다."),
    ) if wanted]
    return {"cells": cells, "merges": merges, "notes": notes}


def position(place):
    """B3 → (2, 1)"""
    found = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})", place)
    if not found:
        raise ValueError
    column = 0
    for letter in found[1]:
        column = column * 26 + ord(letter) - 64
    return int(found[2]) - 1, column - 1


def lay_out(shown, merges):
    """값이 있는 데까지의 줄과 그 안의 병합 [줄, 칸, 줄 수, 칸 수]."""
    height = max((row for row, _ in shown), default=-1) + 1
    width = max((col for _, col in shown), default=-1) + 1
    spans, covered, area = [], set(), 0
    for ref in merges:
        first, _, last = ref.partition(":")
        (top, left), (bottom, right) = position(first), position(last or first)
        rows, cols = min(bottom + 1, height) - top, min(right + 1, width) - left
        if rows < 1 or cols < 1 or rows * cols == 1:
            continue
        # 겹치지 않는 병합의 넓이는 표보다 클 수 없다. 겹치게 꾸민 파일에서는 여기서 그친다.
        area += rows * cols
        if area > height * width:
            break
        inside = {(row, col) for row in range(top, top + rows) for col in range(left, left + cols)}
        if covered.isdisjoint(inside):
            covered |= inside
            spans.append([top, left, rows, cols])
    return {"rows": [[shown.get((row, col), "") for col in range(width)] for row in range(height)], "merges": spans}


def read_strings(book, path, needed):
    """시트가 번호로 가리키는 글자. 한자 위의 읽는 소리(rPh)는 뺀다."""
    found, index, size = {}, -1, 0
    into = skip = False

    def start(tag, _):
        nonlocal index, into, skip, size
        if tag == "si":
            index += 1
            size = 0
            if index in needed:
                found[index] = []
        elif tag == "rPh":
            skip = True
        elif tag == "t":
            into = index in needed and not skip

    def end(tag):
        nonlocal into, skip
        if tag == "t":
            into = False
        elif tag == "rPh":
            skip = False

    def data(text):
        nonlocal size
        if into and size <= MAX_CELL:
            size += len(text)
            found[index].append(text)

    book.read(path, start, end, data)
    return {index: plain("".join(texts)) for index, texts in found.items()}


def plain(text):
    """엑셀이 XML에 적을 수 없어 _x000D_처럼 바꿔 적은 글자를 되돌린다."""
    return re.sub(r"_x([0-9A-Fa-f]{4})_", lambda found: chr(int(found[1], 16)), text).replace("\r", "")


# 엑셀이 번호로만 적는 서식 가운데 날짜와 시각, 백분율. 27~36과 50~58은 한국어 엑셀의 날짜다.
BUILT_IN = {9: "0%", 10: "0.00%", 18: "h:mm", 19: "h:mm:ss", 20: "h:mm", 21: "h:mm:ss", 22: "yyyy-mm-dd h:mm",
            32: "h:mm", 33: "h:mm:ss", 45: "mm:ss", 46: "[h]:mm:ss", 47: "mm:ss",
            **dict.fromkeys((14, 15, 16, 17, *range(27, 32), 34, 35, 36, *range(50, 59)), "yyyy-mm-dd")}


def read_formats(book, path):
    """칸의 서식 번호마다 서식 글자. 칸마다 다시 다듬지 않도록 여기서 한 번만 다듬는다."""
    custom, formats, inside = {}, [], False

    def start(tag, attrs):
        nonlocal inside
        if tag == "numFmt":
            custom[int(attrs["numFmtId"])] = unquoted(attrs["formatCode"][:MAX_FORMAT])
        elif tag == "cellXfs":
            inside = True
        elif tag == "xf" and inside:
            formats.append(int(attrs.get("numFmtId", 0)))

    def end(tag):
        nonlocal inside
        if tag == "cellXfs":
            inside = False

    book.read(path, start, end)
    return [custom.get(number, BUILT_IN.get(number, "")) for number in formats]


def shown_value(cell, strings, formats, epoch):
    text, what = cell["text"], cell["type"]
    if what == "s":
        return strings.get(int(text), "")
    if what in ("str", "inlineStr"):
        return plain(text)
    if what == "b":
        return "TRUE" if text.strip() == "1" else "FALSE"
    if what == "d":
        return text.replace("T", " ")
    if what == "e":
        return text
    value = float(text)
    if not math.isfinite(value):
        return text
    code = formats[cell["style"]] if 0 <= cell["style"] < len(formats) else ""
    return dated(value, code, epoch) or (f"{value * 100:.15g}%" if "%" in code else f"{value:.15g}")


def unquoted(code):
    """서식에서 그대로 찍는 글자, 색, 조건을 뺀 첫 구역. 지난 시간을 적는 [h]는 남긴다."""
    # 닫히지 않은 [가 이어져도 다음 [에서 멈춰 같은 곳을 거듭 훑지 않는다.
    code = re.sub(r'"[^"]*"|[\\_*].|\[(?!(?:h+|m+|s+)\])[^\[\]]*\]', "", code, flags=re.IGNORECASE)
    return code.partition(";")[0].lower().replace("general", "")


def dated(value, code, epoch):
    """날짜나 시각 서식이면 2026-12-23 14:05처럼 적은 글자, 아니면 빈 글자."""
    elapsed = re.search(r"\[[hms]+\]", code)
    day, clock = re.search("[yd]", code), re.search("[hs]", code)
    if not (day or clock or "m" in code) or value < 0:
        return ""
    if elapsed or not day and clock:
        seconds = round(value * 86400)
        hours = seconds // 3600 if elapsed else seconds // 3600 % 24
        return f"{hours:02}:{seconds // 60 % 60:02}" + (f":{seconds % 60:02}" if "s" in code else "")
    # 1900년 1~2월은 엑셀의 윤년 셈이 달라 날짜로 읽지 않는다. 빈 날짜를 0으로 적은 칸도 여기에 든다.
    if value < 61 and epoch.year == 1899 or value > 2_900_000:
        return ""
    moment = epoch + timedelta(seconds=round(value * 86400))
    return moment.strftime("%Y-%m-%d" + (" %H:%M" + ":%S" * ("s" in code) if clock else ""))
