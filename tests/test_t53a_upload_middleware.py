import asyncio
import json
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware
from backend.api.v1.middleware.upload_limit import UploadSizeLimitMiddleware
from backend.config import settings

# Helper to build a test app with the same middleware stack as main.py
# Main.py adds UploadSizeLimitMiddleware first, then CORSMiddleware second.
# add_middleware inserts at position 0, so:
#   After UploadSizeLimit first: user_middleware = [UploadSizeLimit]
#   After CORS second: user_middleware = [CORS, UploadSizeLimit]
# reversed(user_middleware) = [UploadSizeLimit, CORS] -> CORS is outermost in execution
# This ensures 413 responses from UploadSizeLimit pass through CORS and get headers.
def _build_app():
    app = FastAPI()

    app.add_middleware(UploadSizeLimitMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.post("/api/v1/uploads")
    async def upload_endpoint(request: Request):
        return JSONResponse({"status": "success"})

    @app.post("/api/v1/other")
    async def other_endpoint(request: Request):
        return JSONResponse({"status": "success"})

    return app


# Helper to call the ASGI app directly without full HTTP stack
async def _call_asgi(app, scope, body=b""):
    response_data = {"status": None, "headers": [], "body": b""}

    # Ensure query_string is in scope
    if "query_string" not in scope:
        scope["query_string"] = b""

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            response_data["status"] = message["status"]
            response_data["headers"] = message["headers"]
        elif message["type"] == "http.response.body":
            response_data["body"] += message.get("body", b"")

    await app(scope, receive, send)
    return response_data


@pytest.mark.asyncio
async def test_oversize_upload_returns_413():
    app = _build_app()
    limit = settings.max_upload_size_bytes

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/uploads",
        "headers": [
            (b"content-length", str(limit + 1).encode()),
            (b"origin", b"http://localhost:3000"),
        ],
    }

    response = await _call_asgi(app, scope)

    assert response["status"] == 413
    body = json.loads(response["body"])
    assert "exceeds maximum allowed" in body["detail"]

    # Verify CORS headers are present (CORS middleware is outermost)
    headers = {k.lower(): v for k, v in response["headers"]}
    assert b"access-control-allow-origin" in headers


@pytest.mark.asyncio
async def test_normal_upload_passes():
    app = _build_app()

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/uploads",
        "headers": [
            (b"content-length", b"100"),
        ],
    }

    response = await _call_asgi(app, scope)
    assert response["status"] == 200
    assert json.loads(response["body"]) == {"status": "success"}


@pytest.mark.asyncio
async def test_other_endpoint_ignores_limit():
    app = _build_app()
    limit = settings.max_upload_size_bytes

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/other",
        "headers": [
            (b"content-length", str(limit + 1).encode()),
        ],
    }

    response = await _call_asgi(app, scope)
    assert response["status"] == 200


@pytest.mark.asyncio
async def test_get_request_ignores_limit():
    app = _build_app()
    limit = settings.max_upload_size_bytes

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/uploads",
        "headers": [
            (b"content-length", str(limit + 1).encode()),
        ],
    }

    # Note: GET usually doesn't have body/content-length but we test the filter
    response = await _call_asgi(app, scope)
    # FastAPI will 405 this if we didn't define a GET, but it shouldn't be 413
    assert response["status"] != 413


@pytest.mark.asyncio
async def test_missing_content_length_passes():
    app = _build_app()

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/uploads",
        "headers": [],
    }

    response = await _call_asgi(app, scope)
    assert response["status"] == 200


@pytest.mark.asyncio
async def test_malformed_content_length_passes():
    app = _build_app()

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/uploads",
        "headers": [
            (b"content-length", b"not-a-number"),
        ],
    }

    response = await _call_asgi(app, scope)
    assert response["status"] == 200


@pytest.mark.asyncio
async def test_middleware_order_cors_preserved():
    app = _build_app()
    limit = settings.max_upload_size_bytes

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/uploads",
        "headers": [
            (b"content-length", str(limit + 1).encode()),
            (b"origin", b"http://test.com"),
            (b"access-control-request-method", b"POST"),
        ],
    }

    response = await _call_asgi(app, scope)
    assert response["status"] == 413

    headers = {k.lower(): v for k, v in response["headers"]}
    # CORS middleware uses 'Access-Control-Allow-Origin'
    assert b"access-control-allow-origin" in headers
    # Verify the origin matches what we sent
    assert headers[b"access-control-allow-origin"] == b"http://test.com"


@pytest.mark.asyncio
async def test_options_request_passes():
    app = _build_app()

    scope = {
        "type": "http",
        "method": "OPTIONS",
        "path": "/api/v1/uploads",
        "headers": [
            (b"content-length", b"9999999999"),
        ],
    }

    response = await _call_asgi(app, scope)
    # CORS middleware usually handles OPTIONS
    assert response["status"] != 413
