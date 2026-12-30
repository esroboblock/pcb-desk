"""다른 앱이 직원 메일 화면에 단추와 글을 붙이는 방법."""
from threading import Thread

import pytest
from flask import Response
from werkzeug.serving import make_server

import app
import mail_sync

expect = pytest.importorskip("playwright.sync_api").expect

from test_late_reply import settle  # noqa: E402
from test_mail_sync import LETTER, external  # noqa: E402,F401
from test_product_dialog import page  # noqa: E402,F401

pytestmark = pytest.mark.browser
TOOL = """
export const account=({provider,account})=>provider+account==='samplestaff-1'?'<공용> 메일':'다른 메일'
export function extend({bar,list,refresh}){
  const button=document.createElement('button'),note=document.createElement('span')
  button.textContent='새로 읽기'
  button.onclick=async()=>{note.textContent=list+' '+await refresh()}
  bar.append(button,note)
}
"""


@pytest.fixture
def embedded(external, db, quote, request):  # noqa: F811
    """이 앱을 /next/에 넣고 메일 화면에 모듈을 붙여 실행한 주소. TOOL이 아니면 그 내용의 모듈이다."""
    host = app.create_app("/next/", mail_extension="./tool.js")
    host.add_url_rule("/next/tool.js", "tool", lambda: Response(getattr(request, "param", TOOL), mimetype="text/javascript"))
    assert mail_sync.register(db, **dict(LETTER, title="바깥 문의", account="staff-1")) == 2
    with make_server("127.0.0.1", 0, host, threaded=True) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        yield f"http://127.0.0.1:{server.server_port}/next/"
        server.shutdown()
        thread.join()


def test_only_the_list_is_read_again(embedded, page, db):  # noqa: F811
    """붙인 단추가 목록을 새로 읽어도 찾는 말, 고른 메일, 고르던 고객사, 적던 답장이 그대로다. 화면을 옮기면 새 도구 줄에 다시 붙는다."""
    page.goto(f"{embedded}#mail/2?q=문의")
    items, bar = page.locator(".mailbox .item"), page.locator(".mailExtension")
    expect(items).to_have_count(1)
    expect(page.locator(".detail")).to_contain_text("<공용> 메일 · ")
    expect(page.locator(".detail")).not_to_contain_text("staff-1")
    # 도구 줄이 있어도 페이지는 움직이지 않고 두 칸이 남은 높이를 채운다.
    assert page.evaluate("""() => [document.documentElement.scrollHeight <= innerHeight,
      ...[...document.querySelectorAll('.mailbox>section')].map(el => innerHeight - el.getBoundingClientRect().bottom < 40)]""") == [True, True, True]
    page.locator("#customer").select_option("2")
    db.execute("INSERT INTO mail(sender,title,body) VALUES ('다른 담당','새 문의','센서'), ('다른 담당','인사','안녕')")
    read = []
    page.on("request", lambda request: read.append(request.url.split("/next/")[1]))
    bar.get_by_role("button", name="새로 읽기").click()
    expect(bar.locator("span")).to_have_text("mail true")
    expect(items).to_have_count(2)
    expect(page.locator(".mailbox .item.active")).to_contain_text("바깥 문의")
    expect(page.locator(".search input")).to_have_value("문의")
    expect(page.locator("#customer")).to_have_value("2")
    # 새 메일이 왔으므로 열어 둔 메일의 대화도 새로 읽는다. 원문은 다시 읽지 않는다.
    assert [url.split("?")[0] for url in read] == ["messages/staff/overview", "messages/staff/2/thread", "messages/staff/search"]
    page.once("dialog", lambda dialog: dialog.accept())  # 고른 고객사가 있으므로 먼저 묻는다.
    page.locator(".mailbar a", has_text="보낸 메일").click()
    expect(page.locator(".mailbar a.chosen")).to_have_text("보낸 메일")
    bar.get_by_role("button", name="새로 읽기").click()
    expect(bar.locator("span")).to_have_text("sent true")
    page.evaluate("location.hash='#reply/2'")
    reply = page.locator(".draft textarea")
    reply.fill("적던 답장")
    db.execute("INSERT INTO mail(sender,title,body) VALUES ('다른 담당','또 다른 문의','센서')")
    bar.get_by_role("button", name="새로 읽기").click()
    expect(page.locator(".mailbox .item", has_text="또 다른 문의")).to_have_count(1)
    expect(reply).to_have_value("적던 답장")


def test_the_latest_list_stays(embedded, page, db):  # noqa: F811
    """메일만 읽은 답이 뒤바뀌어 와도 나중에 읽은 목록이 남는다. 전체를 읽는 사이 메일만 먼저 읽었어도 그렇다."""
    def add(title):
        db.execute("INSERT INTO mail(sender,title,body) VALUES ('다른 담당',%s,'센서')", (title,))

    def held(count):
        page.wait_for_function("count=>window.held.length===count", arg=count)

    page.goto(f"{embedded}#reply/2")
    items, bar, reply = page.locator(".mailbox .item"), page.locator(".mailExtension"), page.locator(".draft textarea")
    reply.fill("적던 답장")
    # 메일 목록의 답을 읽어 둔 채 붙잡아 차례를 바꾼다.
    page.evaluate("""()=>{
      const real=window.fetch
      window.held=[]
      window.fetch=async(...args)=>{
        const answer=await real(...args)
        if(!/overview$/.test(args[0]))return answer
        const data=await answer.json()
        await new Promise(go=>window.held.push(go))
        return {ok:true,json:()=>Promise.resolve(data)}
      }
    }""")
    read = bar.get_by_role("button", name="새로 읽기")
    read.click()
    held(1)
    add("둘째 문의")
    read.click()
    held(2)
    page.evaluate("held[1]()")
    expect(bar.locator("span")).to_have_text("mail true")
    page.evaluate("held[0]()")
    expect(bar.locator("span")).to_have_text("mail false")
    expect(items.filter(has_text="둘째 문의")).to_have_count(1)
    expect(page.locator(".mailbox .item.active")).to_contain_text("바깥 문의")
    expect(reply).to_have_value("적던 답장")
    # 화면을 옮기며 시작한 전체 읽기보다 나중에 읽은 메일이 먼저 온다.
    page.once("dialog", lambda dialog: dialog.accept())
    page.evaluate("location.hash='#mail?q=문의'")
    held(3)
    add("셋째 문의")
    read.click()
    held(4)
    page.evaluate("held[3]()")
    settle(page)
    page.evaluate("held[2]()")
    expect(items.filter(has_text="셋째 문의")).to_have_count(1)
    expect(page.locator(".search input")).to_have_value("문의")


@pytest.mark.parametrize("embedded", ["export const extend=()=>{throw Error('고장')}\nexport const account=extend", "문법 오류("], indirect=True)
def test_broken_extension(embedded, page):  # noqa: F811
    """붙인 모듈이 고장 나도 메일은 읽을 수 있다. 도구 줄에 알리고 계정은 보이지 않는다."""
    page.goto(f"{embedded}#mail/2")
    expect(page.locator(".mailExtension [role=alert]")).to_have_text("추가 기능을 불러오지 못했습니다. 메일은 그대로 쓸 수 있습니다.")
    expect(page.locator(".mailbox .item")).to_have_count(2)
    expect(page.locator(".detail h2")).to_have_text("바깥 문의")
    expect(page.locator(".detail")).to_contain_text("외부 메일 · ")
    expect(page.locator(".detail")).not_to_contain_text("staff-1")
