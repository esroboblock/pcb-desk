"""메일함, 첨부, 발송 요청의 HTTP 경로. 보관은 mail_store, 수집과 발송 요청은 mail_sync가 맡는다."""
from functools import partial, wraps
from urllib.parse import quote

import psycopg
from flask import Blueprint, Response, abort, current_app, request

import identity
import mail_sync
import preview
import virtual_mail
from backend.common import workdays
from backend.common.documents import Invalid
from backend.common.request import connect, read_json, record, require_change, require_quote_identity, save
from backend.common.responses import fail, json_response
from backend.mail import search, tags
from backend.mail.archive import archive
from backend.mail.thread import thread
from mail_store import Mailbox, PostgresMailbox, ReplyBlocked, RetryConflict, address, reply_allowed, works_version

RECENT_REQUESTS = 25
web = Blueprint("mail", __name__)


def mailbox(view):
    @wraps(view)
    def handle(box, **params):
        config = current_app.config
        if box != "staff" and not config["MAIL_DEMO"]:
            abort(404)
        try:
            if box != "staff":
                box = address(box).lower()
                if box == virtual_mail.STAFF:
                    raise ValueError
            with connect() as db:
                service: Mailbox = PostgresMailbox(db, box, config["DELIVER"])
                result = view(db, box, service, **params)
                return result if isinstance(result, Response) else json_response(result)
        except preview.Refused as error:
            return fail(403, str(error))
        except PermissionError:
            return fail(403, "이 요청과 발신 원본을 연결할 수 없습니다.")
        except ReplyBlocked:
            return fail(403, "현재 발송 방식이나 계정으로 이 메일에 답장할 수 없습니다.")
        except mail_sync.LinkConflict as error:
            return fail(409, str(error))
        except RetryConflict:
            if config["CHANNEL"]:
                return fail(409, "발송 요청이 이미 저장되었거나 상태가 바뀌었습니다. 보낸 메일을 확인하세요.")
            return fail(409, "이전 내용은 이미 발송됐습니다. 변경한 내용을 별도 메일로 보내려면 새 메일로 발송을 누르세요.")
        except OverflowError:
            return fail(413, "첨부 합계 10 MiB 또는 요청 15 MiB를 초과했습니다.")
        except (KeyError, TypeError, ValueError, AttributeError, psycopg.DataError):
            return fail(400, "이름과 주소, 제목, 첨부파일을 확인하세요.")
        except LookupError:
            abort(404)
        except psycopg.Error:
            return fail(500, "메일을 저장하거나 불러오지 못했습니다.")
    return handle


# 빈 주소도 mailbox에서 가상 고객 사용 여부를 먼저 확인한 뒤 검증한다.
MAILBOX_PATH = "/messages/<string(minlength=0):box>"


def file_response(way, mime, body, filename):
    response = Response(body, content_type=mime)
    response.headers["Content-Disposition"] = f"{way}; filename*=UTF-8''" + quote(filename)
    response.headers["X-Content-Type-Options"] = "nosniff"
    if mime != "application/pdf":  # 브라우저의 PDF 보기는 이 제한 안에서 열리지 않는다.
        response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


@web.get(MAILBOX_PATH + "/<string(minlength=0):mid>/<string(minlength=0):fid>")
@web.get(MAILBOX_PATH + "/<string(minlength=0):mid>/<string(minlength=0):fid>/view", defaults={"inline": True})
@mailbox
def mail_file(db, box, service, mid, fid, inline=False):
    file = service.attachment(int(mid), int(fid))
    # 내려받기는 종류를 밝히지 않고, 미리 보기는 서버가 정한 종류로만 보낸다.
    if inline:
        way, (mime, body) = "inline", preview.view(file["filename"], file["content"])
    else:
        preview.check(file["filename"])
        way, mime, body = "attachment", "application/octet-stream", file["content"]
    return file_response(way, mime, body, file["filename"])


@web.get(MAILBOX_PATH + "/<int:mid>/files.zip")
@mailbox
def mail_files(db, box, service, mid):
    filename, body = archive(db, box, mid)
    return file_response("attachment", "application/zip", body, filename)


@web.get(MAILBOX_PATH + "/<int:mid>/thread")
@mailbox
def mail_thread(db, box, service, mid):
    return thread(db, box, mid)


@web.get(MAILBOX_PATH)
@mailbox
def mail_list(db, box, service):
    return service.messages()


@web.get(MAILBOX_PATH + "/bodies")
@mailbox
def mail_bodies(db, box, service):
    return service.bodies()


@web.post(MAILBOX_PATH + "/<int:mid>")
@mailbox
def mail_detail(db, box, service, mid):
    config = current_app.config
    result = service.detail(mid)
    result["can_reply"] = "mail" in identity.current_user().permissions and config["DELIVER"] is not None and reply_allowed(
        result["source"], result["provider"], result["account"], config["CHANNEL"]
    )
    return result


@web.get("/messages/staff/<any(progress,overview,requests,history):section>", defaults={"box": "staff"})
@mailbox
def mail_requests(db, box, service, section):
    config = current_app.config
    mail_sync.recover(db)
    if section == "progress":
        return mail_sync.progress(db, RECENT_REQUESTS)
    db.commit()
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    limit = None if section == "history" else RECENT_REQUESTS
    items = mail_sync.requests(db, limit=limit + 1 if limit else None)
    result = {"requests": items[:limit], "more_requests": limit is not None and len(items) > limit}
    can_send = "mail" in identity.current_user().permissions
    for item in result["requests"]:
        allowed = (item.pop("matching_parent") and item["requester"] == box and
                   item["sender_address"] == config["MAIL_FROM"] and not item["mid"] and
                   (item["source"], item["account"]) == config["CHANNEL"])
        item["can_retry"] = can_send and allowed and item["state"] == "failed" and not item["retry_blocked"]
        item["can_compare"] = item.pop("visible_parent") and allowed and item["state"] in ("success", "unknown")
        item["can_link"] = can_send and item["can_compare"]
    if section == "overview":
        result["messages"] = service.messages()
        result["works_version"] = works_version(db)
        result["our"] = our_addresses(db)
        result.update(tags.overview(db))
    return result


def our_addresses(db):
    """화면이 '사내 주소'라고 보일 주소. 도메인은 앱을 띄우는 쪽이 넘긴 것뿐이고 짐작하지 않는다. 수신 구분의 판정에는 쓰지 않는다."""
    config = current_app.config
    accounts = {account for account, in db.execute("SELECT DISTINCT account FROM external_mail") if "@" in account}
    return {"addresses": sorted({address.lower() for address in {config["MAIL_FROM"], virtual_mail.STAFF, *accounts} if address}),
            "domains": config["MAIL_DOMAINS"]}


def is_workday(day):
    """앱을 띄우는 쪽이 넘긴 함수가 있으면 그것만 쓴다. 그 함수가 고장 나면 휴일을 짐작하지 않고 조회를 멈춘다."""
    given = current_app.config["WORKDAY"]
    if given is None:
        return workdays.is_workday(day)
    try:
        answer = given(day)
        if type(answer) is not bool:
            raise TypeError("근무일이면 True, 아니면 False를 돌려주어야 합니다.")
        return answer
    except Exception:
        current_app.logger.exception("넘겨받은 함수가 근무일을 알려 주지 못했습니다.")
        abort(fail(503, "근무일을 확인할 수 없습니다. 관리자에게 알려 주세요."))


@web.get("/messages/staff/search", defaults={"box": "staff"})
@mailbox
def mail_search(db, box, service):
    # 찾은 결과와 표시값이 같은 때의 것이어야 한다. 그사이 바뀐 연결이 표시값에만 들면 화면이 옛 결과를 최신으로 안다.
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    try:
        conditions = search.from_address(request.args.items(multi=True))
        result = search.search(db, conditions, addresses=(current_app.config["MAIL_FROM"], virtual_mail.STAFF), now=workdays.now(), is_workday=is_workday)
        return {**result, "works_version": works_version(db)}
    except workdays.NoReport as error:
        # 읽을 수 없는 조건과 달리 기간만 고치면 된다. period가 있으면 화면이 고칠 길을 연다.
        return fail(400, str(error), period={"next": error.next.isoformat()} if error.next else {})
    except Invalid as error:
        return fail(400, str(error))


@web.post(MAILBOX_PATH)
@mailbox
def mail_send(db, box, service):
    config = current_app.config
    channel = config["CHANNEL"]
    if not config["DELIVER"]:
        return fail(503, "메일 발송 불가")
    if request.content_length is None:
        raise ValueError
    if request.content_length > 15 * 1024 * 1024:
        raise OverflowError
    draft = read_json()
    if "compare" in draft and any(key in draft for key in ("link", "retry", "reply_to")):
        raise ValueError
    if "compare" not in draft:
        require_change("mail")
    if draft.get("estimate_id") is not None:
        require_quote_identity()
    if draft.get("mode", "virtual") != config["MAIL_MODE"] or draft.get("channel") != config["CHANNEL_ID"]:
        return fail(400, "발송 설정이 변경되었습니다. 새로고침하세요.")
    if "link" in draft or "compare" in draft:
        if not channel or box != "staff":
            raise PermissionError
        compare = "compare" in draft
        return mail_sync.link_original(
            db, box, *channel, config["MAIL_FROM"],
            draft["compare" if compare else "link"], draft["attempt"], draft["mid"], compare=compare)
    if "retry" in draft and channel:
        return mail_sync.retry(db, *channel, config["MAIL_FROM"], draft["retry"], draft["attempt"])
    if "reply_to" in draft:
        return service.reply(draft["reply_to"], draft)
    return service.send(draft)


@web.post("/tags")
def change_tag():
    return save(partial(tags.change_tag, record=record), "tags", "mail", header="Tag-Id",
                duplicate="이미 있는 태그입니다. 새로고침해 확인해 주세요.")


@web.post("/mail-tags")
def change_mail_tag():
    return save(partial(tags.change_mail_tag, record=record), "mail-tags", "mail")


@web.get("/data")
def data():
    with connect() as db:
        rows = PostgresMailbox(db, "staff").messages(works=False)
    return json_response([r for r in rows if not r["sent"]], charset=True)
