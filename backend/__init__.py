"""앱 조립 지점. 업무 blueprint는 호출자가 명시적으로 전달한다."""
from http import HTTPStatus

from flask import Flask, Response, abort, request
from werkzeug.routing import IntegerConverter

from .common.responses import empty_response


class EstimateId(IntegerConverter):
    regex = r"[0-9]{1,18}"


def create_application(config, *, base_path, blueprints):
    """공통 HTTP 정책을 설치하고 동일 접두사 아래 blueprint를 등록한다."""
    prefix = base_path.rstrip("/")
    app = Flask("app", static_folder=None)
    app.config.update(config)
    app.config["PROVIDE_AUTOMATIC_OPTIONS"] = False
    app.url_map.converters["id18"] = EstimateId
    app.url_map.merge_slashes = False
    for blueprint in blueprints:
        app.register_blueprint(blueprint, url_prefix=prefix)

    if prefix:
        @app.route(prefix, methods=["GET", "POST", "DELETE"])
        def redirect_base():
            query = "?" + request.query_string.decode("latin1") if request.query_string else ""
            return empty_response(308, Location=prefix + "/" + query)

    @app.before_request
    def check_method():
        if request.method not in ("GET", "POST", "DELETE"):
            abort(501)

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(405)
    @app.errorhandler(409)
    @app.errorhandler(501)
    def http_error(error):
        code = 404 if error.code == 405 else error.code
        # Preserve the existing deletion-address error contract.
        if code == 404 and request.path.startswith(prefix + "/"):
            path = request.path[len(prefix):]
            deletion = request.method == "DELETE" or (request.method == "GET" and path.startswith("/records/"))
            if deletion and path.count("/") != 3:
                code = 400
        title = f"{code} {HTTPStatus(code).phrase}"
        return Response(f"<!doctype html><title>{title}</title><h1>{title}</h1>",
                        status=code, content_type="text/html;charset=utf-8")

    return app
