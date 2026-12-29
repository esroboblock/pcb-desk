"""메일 조회의 화면."""
import unicodedata

import pytest

pytest.importorskip("playwright.sync_api")

from backend.mail.search import search  # noqa: E402
from test_mail_browser import desk  # noqa: E402,F401
from test_mail_search import NOW, letter  # noqa: E402
from test_product_dialog import page  # noqa: E402,F401

pytestmark = pytest.mark.browser


def test_same_words(desk, db):  # noqa: F811
    """서버의 찾기가 견적서와 수주에 메일을 이을 때 쓰는 화면의 찾기와 같은 메일을 찾는다."""
    letter(db, "PCB 제작 문의", sender="홍길동", recipients=["Sales@example.test", "team@example.test"], body="4층 100%_주문\n납기는 1/5")
    letter(db, unicodedata.normalize("NFD", "견적 요청드립니다"), sender="Lee", body="ÀÉ Straße\t탭\\역슬래시")
    letter(db, "빈 본문", sender_address="a+b@example.test", body="")
    words = ["견적", "견적 요청", "요청 견적", "pcb", "PCB 납기", "100%", "%_", "_", "\\", "àé", "straße", "lee  탭", "테스트", "다른", "team@", "a+b@", "a.b@", " 문의 ", "센서 5개", "제어 120개", "없는말", "", "문의\n납기"]
    seen = desk.evaluate("""async words=>{
      const [{mailTexts,readBodies},{hasWords}]=await Promise.all(['mail/view.js','common/search.js'].map(file=>import(new URL('./frontend/'+file,document.baseURI))))
      const list=(await (await fetch('messages/staff/overview')).json()).messages.filter(m=>!m.sent)
      await readBodies(list,'messages/staff')
      return words.map(text=>list.filter(m=>hasWords(text.trim(),mailTexts(m))).map(m=>m.id))
    }""", words)
    assert [search(db, {"direction": "received", "words": text}, addresses=[], now=NOW)["ids"] for text in words] == seen
    assert seen[words.index("견적 요청")] and not seen[words.index("없는말")]
