"""앱 조립 지점. 업무 blueprint는 호출자가 명시적으로 전달한다."""
from http import HTTPStatus

from flask import Flask, Response, abort, request
from werkzeug.routing import IntegerConverter, PathConverter

import history
import identity

from .common.responses import empty_response, fail


class EstimateId(IntegerConverter):
    regex = r"[0-9]{1,18}"


class Rest(PathConverter):
    """주소의 나머지 글자 모두. 사람이 적은 글자를 담으므로 비었거나 /로 시작해도 된다."""
    regex = ".*"


def history_failure(error):
    return fail(500, "업무 이력을 저장하지 못했습니다.")


def disable_cache(response):
    if request.blueprint is not None and response.status_code == 200:
        response.cache_control.no_store = True
    return response


def create_application(config, *, base_path, blueprints, user_provider=None):
    """공통 HTTP 정책을 설치하고 동일 접두사 아래 blueprint를 등록한다."""
    prefix = base_path.rstrip("/")
    app = Flask("app", static_folder=None)
    app.config.update(config)
    app.config["PROVIDE_AUTOMATIC_OPTIONS"] = False
    app.url_map.converters.update(id18=EstimateId, rest=Rest)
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

    @app.before_request
    def identify_user():
        # Only matched business routes participate; redirects and unknown paths keep
        # their existing HTTP responses without invoking an external provider.
        if request.blueprint not in app.blueprints:
            return
        if user_provider is None:
            request.desk_user = identity.DEFAULT_USER
            return
        try:
            user = user_provider()
        except Exception:
            return fail(503, "사용자 정보를 확인할 수 없습니다.")
        if user is None:
            return fail(401, "인증이 필요합니다.")
        if (not isinstance(user, identity.Actor) or user.kind != "user"
                or user.actor_id == identity.DEFAULT_USER.actor_id):
            return fail(503, "사용자 정보를 확인할 수 없습니다.")
        request.desk_user = user

    app.register_error_handler(history.WriteError, history_failure)
    app.after_request(disable_cache)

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
