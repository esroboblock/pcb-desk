"""메일 한 통의 첨부를 zip 하나로 묶는다."""
import io
import re
import unicodedata
import zipfile

import preview
from mail_store import stored_files


def safe_name(text, empty):
    """폴더 밖으로 풀리거나 윈도우가 쓰지 못하는 이름을 바꾼다. 맥이 풀어 쓴 한글은 모아 쓴다."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "_", unicodedata.normalize("NFC", text))
    return re.sub(r"[\s.]+$", "", name).lstrip() or empty


def archive(db, box, mid):
    """(파일 이름, 내용). 실행 파일은 내려받기처럼 빼고, 남는 것이 없으면 거절한다."""
    row = db.execute("SELECT title FROM mail JOIN mailbox_entry ON mid=id WHERE mailbox=%s AND id=%s", (box, mid)).fetchone()
    files = stored_files(db, mid) if row else ()
    if not files:
        raise LookupError
    allowed = [(name, content) for name, content in files if preview.kind(name) != "blocked"]
    if not allowed:
        raise preview.Refused("실행 파일뿐이라 받을 수 없습니다.")
    used, result = set(), io.BytesIO()
    # 도면과 문서는 대부분 이미 압축되어 있어 묶기만 한다.
    with zipfile.ZipFile(result, "w") as target:
        for filename, content in allowed:
            name = first = safe_name(filename, "첨부")
            stem, dot, last = first.rpartition(".")
            count = 1
            # 윈도우는 대소문자만 다른 이름을 같은 파일로 보고 덮어쓴다.
            while name.casefold() in used:
                count += 1
                name = f"{stem} ({count}).{last}" if stem else f"{first} ({count})"
            used.add(name.casefold())
            target.writestr(name, content)
    return safe_name((row[0] or "")[:100], "첨부") + ".zip", result.getvalue()
