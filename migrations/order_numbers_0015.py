"""0015와 견적서 불러오기가 공유하는 숫자 형식. 이후 규칙이 바뀌어도 이 버전은 유지한다."""

import re

MAX_INTEGER = 9007199254740991
DECIMAL = r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"


def whole(value):
    """수량의 쉼표는 세 자리 구분일 때만 허용한다."""
    found = re.fullmatch(r"([0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)\s*(?:개|EA|PCS)?", value.strip(), re.IGNORECASE)
    if found:
        n = int(found[1].replace(",", ""))
        if 1 <= n <= MAX_INTEGER:
            return n


def layers(value):
    found = re.fullmatch(r"([0-9]+)\s*층?", value.strip())
    return whole(found[1]) if found else None


def millimeters(value):
    found = re.fullmatch(rf"({DECIMAL})\s*(?:mm|t)?", value.strip(), re.IGNORECASE)
    if found and 0 < (size := float(found[1])) <= MAX_INTEGER:
        return size


def pair(value):
    found = re.fullmatch(rf"({DECIMAL})\s*[*×x]\s*({DECIMAL})\s*(?:mm)?", value.strip(), re.IGNORECASE)
    if found:
        sizes = [float(part) for part in found.groups()]
        if min(sizes) > 0 and max(sizes) <= MAX_INTEGER:
            return [int(n) if n.is_integer() else n for n in sizes]


def counts(value):
    """ARRAY는 단위 없는 정수 두 개이며 곱도 브라우저의 정수 범위 안에 있어야 한다."""
    found = re.fullmatch(r"([0-9]+)(?:\.0+)?\s*[*×xX]\s*([0-9]+)(?:\.0+)?", value.strip())
    if found:
        cols, rows = map(int, found.groups())
        if 1 <= cols * rows <= MAX_INTEGER:
            return cols, rows
