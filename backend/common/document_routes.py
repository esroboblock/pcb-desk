"""발행본 조회와 저장하지 않은 편집 요청."""
from copy import deepcopy

from flask import Blueprint, abort, current_app, g, request

from .documents import Conflict, Invalid
from .publication import issued, registry, retry
from .request import connect, read_json, require_change, require_quote_identity
from .responses import fail, json_response

web = Blueprint("documents", __name__)
AREAS = {"spec": "specifications", "estimate": "estimates"}


@web.get("/documents/<kind>/options")
def options(kind):
    if kind not in AREAS:
        abort(404)
    config = registry(kind)
    return json_response(dict(default=config.default, forms=["basic", *config.forms],
                              editors=[dict(name=name, version=m.version, fields=m.fields, region=m.region, buttons=m.buttons or [name])
                                       for name, m in config.modules.items() if m.editor or m.calculate]))


@web.post("/documents/<kind>/editor/<name>")
def editor(kind, name):
    if kind not in AREAS:
        abort(404)
    require_change(AREAS[kind])
    if kind == "estimate":
        require_quote_identity()
    config = registry(kind)
    module = config.modules.get(name)
    if not module:
        return fail(409, "편집 확장을 사용할 수 없습니다.")
    try:
        data = read_json()
        document = data["document"]
        values = data["extensions"]
        own = config.decode(name, values)
        handler = module.editor or module.calculate
        result = handler(deepcopy(document), own, data["button"])
        if result is None:
            return json_response({})
        if set(result) - {"fields", "value"} or set(result.get("fields", {})) - set(module.fields):
            return fail(400, "허용되지 않은 편집 결과입니다.")
        if any(type(value) is not str for value in result.get("fields", {}).values()):
            raise ValueError
        return json_response(result)
    except Exception:
        return fail(409, "확장 편집에 실패했습니다. 입력을 유지합니다.")


@web.get("/documents/<kind>/<int:key>/<int:revision>/<action>")
def output(kind, key, revision, action):
    if kind not in AREAS or action not in ("preview", "print", "pdf", "excel"):
        abort(404)
    config = registry(kind)
    name = request.args.get("form", config.default)
    try:
        with connect() as db:
            frozen = issued(db, kind, key, revision)
        values = frozen["extensions"]
        decoded = config.available(values, action)
        if name != "basic":
            if name not in config.forms:
                raise Conflict("선택한 출력 양식이 없습니다.")
            required, render = config.forms[name]
            if set(required) - decoded.keys():
                raise Conflict("이 양식에 필요한 확장 데이터를 복원할 수 없습니다.")
            return render(frozen, decoded, action)
        if action == "excel":
            return excel(frozen)
        return json_response(frozen)
    except (Conflict, Invalid) as error:
        return fail(409, str(error))
    except Exception:
        return fail(503, "출력에 실패했습니다. 같은 발행본에서 다시 시도해 주세요.")

@web.after_app_request
def after_commit(response):
    # 발행 HTTP 핸들러가 연결 컨텍스트를 정상 종료한 뒤에만 실행한다.
    if 200 <= response.status_code < 300:
        for job in g.pop("publication_jobs", ()):
            try:
                with connect() as db:
                    retry(db, *job)
            except Exception:
                current_app.logger.exception("발행 후속 처리 보류 %s", job)
    return response


def excel(frozen):
    """Excel이 읽는 SpreadsheetML. 수식처럼 시작하는 고객 입력도 문자열로 쓴다."""
    from xml.sax.saxutils import escape

    from flask import Response

    def row(values):
        return "<Row>" + "".join('<Cell><Data ss:Type="String">' + escape(str(value)) +
                                 '</Data></Cell>' for value in values) + "</Row>"

    document = frozen["document"]
    sheet = document.get("sheet", document)
    head = sheet["head"].get("cells", sheet["head"])
    lines = [line.get("cells", line) for line in sheet["rows"]]
    columns = list(dict.fromkeys(key for line in lines for key in line))
    content = [row([frozen["number"], frozen["revision"]]), *[row(pair) for pair in head.items()],
               row(columns), *[row(line.get(key, "") for key in columns) for line in lines]]
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
           'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
           '<Worksheet ss:Name="발행본"><Table>' + "".join(content) + '</Table></Worksheet></Workbook>')
    return Response(xml, mimetype="application/vnd.ms-excel",
                    headers={"Content-Disposition": f'attachment; filename="document-{frozen["id"]}-{frozen["revision"]}.xml"'})
