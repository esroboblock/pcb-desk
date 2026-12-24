"""메일 첨부의 미리 보기와 내려받기. 엑셀 파일은 필요한 XML만 적어 만든다."""
import io
import json
import struct
import zipfile
from time import process_time
from urllib.error import HTTPError
from urllib.parse import quote as encoded
from urllib.request import urlopen

import pytest

import preview

pytestmark = pytest.mark.module


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 8
RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def xlsx(cells="", *, after="", strings="", styles="", sheets=1, states={}, book="", **changed):
    """cells는 sheetData의 내용이다. changed로 압축 안의 파일을 통째로 바꾸고 None이면 뺀다."""
    numbers = range(1, sheets + 1)
    parts = {
        "_rels/.rels": f'<Relationships><Relationship Id="a" Type="{RELS}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns:r="{RELS}">{book}<sheets>' + "".join(
            f'<sheet name="시트{n}" sheetId="{n}" r:id="s{n}" state="{states.get(n, "visible")}"/>' for n in numbers) + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": "<Relationships>" + "".join(
            f'<Relationship Id="s{n}" Type="{RELS}/worksheet" Target="/xl/worksheets/sheet{n}.xml"/>' for n in numbers)
            + f'<Relationship Id="t" Type="{RELS}/sharedStrings" Target="sharedStrings.xml"/>'
            + f'<Relationship Id="y" Type="{RELS}/styles" Target="styles.xml"/></Relationships>',
        "xl/sharedStrings.xml": f"<sst>{strings}</sst>",
        "xl/styles.xml": f"<styleSheet>{styles}</styleSheet>",
        **{f"xl/worksheets/sheet{n}.xml": f"<worksheet><sheetData>{cells}</sheetData>{after}</worksheet>" for n in numbers},
        **changed,
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as file:
        for name, content in parts.items():
            if content is not None:
                file.writestr(name, content)
    return out.getvalue()


def book(content):
    return json.loads(preview.view("a.xlsx", content)[1])


def rows(*args, **changed):
    return book(xlsx(*args, **changed))["sheets"][0]["rows"]


def refused(filename, content):
    with pytest.raises(preview.Refused) as caught:
        preview.view(filename, content)
    return str(caught.value)


@pytest.mark.parametrize("filename,kind", [
    ("도면.PDF", "pdf"), ("a.jpeg", "image"), ("a.csv", "text"), ("a.xlsm", "sheet"),
    ("a.xls", ""), ("a.dwg", ""), ("a.zip", ""), ("a.html", ""), ("a.svg", ""), ("pdf", ""), ("", ""),
    ("도면.pdf.exe", "blocked"), ("a.JS", "blocked"), ("a.bat. .", "blocked"), ("a.exe\u200b", "blocked"),
    ("a\u202efdp.exe", "blocked"), ("a.lnk", "blocked"), ("exe", ""), ("a.exe.pdf", "pdf"),
])
def test_kind_comes_from_the_end_of_the_name(filename, kind):
    assert preview.kind(filename) == kind


def test_mark_must_match_the_name():
    assert preview.view("a.pdf", b"\n%PDF-1.7 ...") == ("application/pdf", b"\n%PDF-1.7 ...")
    assert preview.view("a.PNG", PNG) == ("image/png", PNG)
    for name, start, mime in (("a.jpg", b"\xff\xd8\xff\xe0", "image/jpeg"), ("a.gif", b"GIF89a", "image/gif"),
                              ("a.bmp", b"BM..", "image/bmp"), ("a.webp", b"RIFF\n\0\0\0WEBPVP8 ", "image/webp")):
        assert preview.view(name, start)[0] == mime
        assert "그림" in refused(name, PNG)
    page = b"<html><script>alert(1)</script>"
    assert "PDF가 아닙니다" in refused("a.pdf", page)
    assert "PDF가 아닙니다" in refused("a.pdf", b" " * 1024 + b"%PDF-")
    assert "그림" in refused("a.png", page)
    assert "종류" in refused("a.svg", b"<svg/>") and "종류" in refused("a.html", page)
    assert "실행 파일" in refused("a.pdf.exe", b"%PDF-")
    assert "빈 파일" in refused("a.txt", b"")


def test_text_encodings():
    def text(content):
        mime, body = preview.view("a.csv", content)
        assert mime == "application/json"
        return json.loads(body)

    line = "모델,수량\r\n<b>가</b>,200"
    for encoding in ("utf-8", "utf-8-sig", "cp949", "utf-16"):
        assert text(line.encode(encoding)) == {"text": line, "notes": []}
    long = text("가".encode() * 100_001)
    assert len(long["text"]) == 100_000 and "100,001자" in long["notes"][0]
    assert "글자 파일이 아니라" in refused("a.txt", b"a\0b")
    assert "글자 파일이 아니라" in refused("a.txt", b"\x81\x00\xff\xff")


def test_workbook_values():
    formats = ('<numFmts><numFmt numFmtId="164" formatCode="yyyy&quot;년&quot; m&quot;월&quot;"/><numFmt numFmtId="165" formatCode="[h]:mm"/>'
               '<numFmt numFmtId="166" formatCode="#,##0&quot;days&quot;_ ;[Red]\\-0"/><numFmt numFmtId="167" formatCode="h:mm AM/PM"/></numFmts>'
               "<cellStyleXfs><xf numFmtId='14'/></cellStyleXfs><cellXfs>"
               + "".join(f'<xf numFmtId="{n}"/>' for n in (0, 14, 22, 164, 165, 166, 10, 167)) + "</cellXfs>")
    strings = ("<si><t>가 &lt;b&gt;나&lt;/b&gt;</t></si><si><r><t>굵게 </t></r><r><t>섞임</t></r><rPh><t>읽는 소리</t></rPh></si>"
               "<si><t>쓰지 않음</t></si><si><t>줄_x000D_\n바꿈</t></si>")
    got = rows('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>3</v></c></row>'
               '<row r="3"><c t="inlineStr"><is><t>안에</t></is></c><c t="str"><f>A1</f><v>계산</v></c><c t="b"><v>1</v></c><c t="e"><v>#DIV/0!</v></c></row>'
               '<row><c><v>0.30000000000000004</v></c><c s="5"><v>46379</v></c><c s="6"><v>0.07</v></c><c s="99"><v>1E3</v></c></row>'
               '<row><c s="1"><v>46379</v></c><c s="2"><v>46379.586805555555</v></c><c s="3"><v>46379</v></c><c s="4"><v>1.2534722222</v></c></row>'
               '<row><c s="7"><v>0.5</v></c><c s="1"><v>0</v></c><c s="1"><v>-5</v></c><c s="1"><v>99999999</v></c></row>', strings=strings, styles=formats)
    assert got == [
        ["가 <b>나</b>", "굵게 섞임", "줄\n바꿈", ""],
        ["", "", "", ""],
        ["안에", "계산", "TRUE", "#DIV/0!"],
        ["0.3", "46379", "7%", "1000"],
        ["2026-12-23", "2026-12-23 14:05", "2026-12-23", "30:05"],
        ["12:00", "0", "-5", "99999999"],
    ]
    assert rows('<c r="A1" s="1"><v>1</v></c>', styles=formats, book='<workbookPr date1904="1"/>') == [["1904-01-02"]]


def test_workbook_layout():
    cell = '<c r="{}"><v>1</v></c>'.format
    merges = "".join(f'<mergeCell ref="{ref}"/>' for ref in ("A1:C2", "B2:D3", "D4:ZZ9999", "Z1:Z2", "A4"))
    sheet = book(xlsx(cell("A1") + cell("D4") + cell("E6"), after=merges))["sheets"][0]
    # 겹치는 병합은 앞의 것만 쓰고, 값이 있는 데까지 자른다.
    assert sheet["merges"] == [[0, 0, 2, 3], [3, 3, 3, 2]] and len(sheet["rows"]) == 6 and len(sheet["rows"][0]) == 5
    assert sheet["notes"] == []
    wide = book(xlsx(cell("AN400") + cell("AO1") + cell("A401"), sheets=10, states={2: "hidden"}))
    assert len(wide["sheets"]) == 8 and [s["name"] for s in wide["sheets"][:2]] == ["시트1", "시트3"]
    assert "9개 가운데 앞 8개" in wide["notes"][0] and "숨긴 시트 1개" in wide["notes"][1]
    sheet = wide["sheets"][0]
    assert (len(sheet["rows"]), len(sheet["rows"][0])) == (400, 40)
    assert "400줄" in sheet["notes"][0] and "40칸" in sheet["notes"][1]
    notes = book(xlsx('<row hidden="1"><c><f>1+1</f></c><c><v>2</v></c></row>'))["sheets"][0]["notes"]
    assert "숨긴 줄" in notes[0] and "수식 1칸" in notes[1]
    assert book(xlsx())["sheets"] == [{"name": "시트1", "rows": [], "merges": [], "notes": []}]


def test_hostile_workbooks():
    sheet = "xl/worksheets/sheet1.xml"
    assert "너무 커서" in refused("a.xlsx", xlsx(" " * (41 * 1024 * 1024)))
    assert "너무 커서" in refused("a.xlsx", xlsx("<c/>" * 2_000_001))
    # 압축을 푼 크기를 작게 속여 적은 파일
    bomb = bytearray(xlsx(" " * (41 * 1024 * 1024)))
    at = bomb.rindex(b"PK\x01\x02", 0, bomb.rindex(sheet.encode()))
    struct.pack_into("<I", bomb, at + 24, 1000)
    assert "읽지 못했습니다" in refused("a.xlsx", bytes(bomb))
    entity = '<!DOCTYPE w [<!ENTITY a "가"><!ENTITY b "&a;&a;">]><worksheet><sheetData><c t="str"><v>&b;</v></c></sheetData></worksheet>'
    for part in (sheet, "xl/workbook.xml", "xl/_rels/workbook.xml.rels"):
        assert "DTD" in refused("a.xlsx", xlsx(**{part: entity}))
    # 긴 글자 하나를 여러 칸이 함께 가리켜도 전체 글자 수에서 그친다.
    many = "".join(f'<c r="A{n}" t="s"><v>0</v></c><c r="B{n}" t="s"><v>0</v></c>' for n in range(1, 401))
    long = book(xlsx(many, strings="<si><t>" + "가" * 5000 + "</t></si>"))["sheets"][0]
    assert sum(len(text) for row in long["rows"] for text in row) <= 1_000_000 and "일부만" in long["notes"][-1]
    # 닫히지 않은 [가 이어진 서식. 길게 한 번, 엑셀이 허용하는 길이로 칸마다 다르게 적는다.
    letters = [chr(65 + n) for n in range(26)] + ["A" + chr(65 + n) for n in range(14)]
    grid = "".join(f'<c r="{letter}{n + 1}" s="{n * 40 + at}"><v>1</v></c>' for n in range(400) for at, letter in enumerate(letters))
    for count, code in ((1, "[" * 200_000), (16_000, "[h" * 127)):
        styles = ("<numFmts>" + "".join(f'<numFmt numFmtId="{200 + n}" formatCode="{code}"/>' for n in range(count)) + "</numFmts><cellXfs>"
                  + "".join(f'<xf numFmtId="{200 + n % count}"/>' for n in range(16_000)) + "</cellXfs>")
        content = xlsx(grid, styles=styles)
        began = process_time()
        assert len(book(content)["sheets"][0]["rows"]) == 400
        assert process_time() - began < 2
    whole = xlsx('<c r="A1"><v>1</v></c>')
    for content in (b"PK\3\4", whole[:len(whole) // 2], b"<html>", xlsx(**{sheet: "<worksheet>"}), xlsx(**{sheet: None}),
                    xlsx(**{"xl/workbook.xml": None}), xlsx('<c r="A0"><v>1</v></c>'), xlsx("<c><v>가</v></c>"),
                    xlsx(**{"_rels/.rels": "<Relationships/>"}), xlsx('<c t="s"><v>x</v></c>')):
        assert "읽지 못했습니다" in refused("a.xlsx", content)
    assert "예전 형식" in refused("a.xlsx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    assert "시트가 없습니다" in refused("a.xlsx", xlsx(states={1: "veryHidden"}))


@pytest.mark.parametrize("web", ["/", "/next/"], indirect=True)
def test_served_as_the_server_decides(db, web):
    db.execute("INSERT INTO mail(sender,title,body) VALUES ('가','첨부','본문'),('나','다른 메일','본문')")
    files = {"도면.pdf": b"%PDF-1.7", "그림.png": PNG, "목록.csv": "가,나".encode("cp949"), "사양.xlsx": xlsx("<c><v>1</v></c>"),
             "가짜.pdf": b"<html>", "그림.svg": b"<svg/>", "설치.exe": b"MZ"}
    for name, content in files.items():
        db.execute("INSERT INTO mail_file(mid,filename,content) VALUES (1,%s,%s)", (name, content))
    url = web + "/messages/staff/1"
    with urlopen(url, data=b"{}") as response:
        listed = json.load(response)["files"]
    assert [f["kind"] for f in listed] == ["pdf", "image", "text", "sheet", "pdf", "", "blocked"]

    def denied(url):
        with pytest.raises(HTTPError) as caught:
            urlopen(url)
        return caught.value

    for f in listed:
        path, content = f"{url}/{f['id']}", files[f["filename"]]
        if f["kind"] == "blocked":
            for blocked in (path, path + "/view"):
                error = denied(blocked)
                assert error.code == 403 and "실행 파일" in json.load(error)["message"]
            continue
        with urlopen(path) as response:
            assert response.read() == content
            assert response.headers["Content-Type"] == "application/octet-stream"
            assert response.headers["Content-Disposition"] == "attachment; filename*=UTF-8''" + encoded(f["filename"])
            assert response.headers["X-Content-Type-Options"] == "nosniff"
        if f["filename"] in ("가짜.pdf", "그림.svg"):
            assert denied(path + "/view").code == 403
            continue
        with urlopen(path + "/view") as response:
            mime = {"pdf": "application/pdf", "image": "image/png"}.get(f["kind"], "application/json")
            assert response.headers["Content-Type"] == mime
            assert response.headers["Content-Disposition"].startswith("inline;")
            assert response.headers["X-Content-Type-Options"] == "nosniff"
            assert ("sandbox" in response.headers.get("Content-Security-Policy", "")) == (mime != "application/pdf")
            assert mime == "application/json" or response.read() == content
    first = listed[0]["id"]
    # 다른 메일이나 다른 메일함의 번호로는 볼 수 없다.
    for path in (f"staff/2/{first}/view", f"staff/1/{first}/other", f"a@example.test/1/{first}/view"):
        assert denied(web + "/messages/" + path).code == 404
