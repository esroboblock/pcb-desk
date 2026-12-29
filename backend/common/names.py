"""고객사와 태그, 저장 필터처럼 화면에서 추가하는 이름의 정리와 비교. Flask를 쓰지 않는다."""
import unicodedata

from .documents import Invalid, read_text

# 대소문자와 띄어쓰기 개수만 다른 이름은 같은 이름이다. 유일 색인 customer_same_name, tag_same_name, saved_filter_same_name과 같은 식이다.
SAME_NAME = r"lower(regexp_replace(normalize(btrim({}),NFC),'\s+',' ','g'))"


def read_name(value, limit, what):
    """저장할 이름. 자모를 합치고 앞뒤 빈칸을 없애고 가운데 빈칸은 하나로 줄인다. what은 '고객사'처럼 이름의 주인이다."""
    if type(value) is not str:
        raise ValueError
    name = value.strip()
    if any(unicodedata.category(letter) in ("Cc", "Cf") for letter in name):
        raise Invalid(f"{what} 이름에 보이지 않는 글자가 있습니다. 지우고 다시 적어 주세요.")
    name = " ".join(unicodedata.normalize("NFC", name).split())
    if not name:
        raise Invalid(f"{what} 이름을 적어 주세요.")
    return read_text(name, limit, f"{what} 이름은")
