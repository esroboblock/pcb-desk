"""업무와 무관한 HTTP 응답. 상태·헤더·본문의 기존 계약을 유지한다."""
import json

from flask import Response

from .serialization import json_date


def json_response(data, status=200, *, charset=False):
    mime = "application/json" + ("; charset=utf-8" if charset else "")
    return Response(json.dumps(data, default=json_date), status, content_type=mime)


def empty_response(status, **headers):
    response = Response(status=status, headers=headers)
    del response.headers["Content-Type"]
    return response


def fail(code, message, **more):
    return json_response({"message": message, **more}, code)
