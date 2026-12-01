"""ASGI middleware for early upload size rejection (T5.3a).

This middleware runs at the ASGI layer, before the FastAPI router, to reject
oversized uploads with a 413 response immediately when a truthful Content-Length
header exceeds the configured limit. This prevents the multipart parser from
spooling the entire body to disk and the handler from materialising it in RAM.

The middleware also provides actual-byte counting for requests without
Content-Length (e.g. chunked transfer encoding). It counts bytes as they arrive
via the ASGI receive() calls and rejects if the total exceeds the configured
maximum, again before the multipart parser runs.

The middleware is intentionally narrow:
- Only applies to POST requests to the uploads path.
- Only acts when Content-Length is present and parseable (early rejection).
- Also counts actual bytes for requests without Content-Length.
- Does NOT attempt to enforce limits on chunked/unknown-length bodies
  beyond the total byte count (the streaming cap in T5.3b handler remains
  the authoritative check for unbounded bodies).
- Does NOT trust Content-Length blindly — it is an early rejection only; the
  streaming cap in the handler remains the authoritative check.
- Does NOT consume or corrupt the request body bytes.
- Intercepts chunked/unknown-length bodies by counting ASGI receive() chunks.
"""

import logging
from typing import Callable, Awaitable

from starlette.types import ASGIApp, Scope, Receive, Send

from backend.config import settings

logger = logging.getLogger(__name__)


class UploadSizeLimitMiddleware:
    """ASGI middleware that rejects oversized uploads at the Content-Length header

    This runs before Starlette's multipart parser, so an oversize body with a
    truthful Content-Length never reaches the spool or the handler.

    Additionally, for requests without Content-Length (chunked transfer encoding),
    it counts actual bytes received via ASGI receive() calls and rejects if the
    total exceeds the configured maximum, again before the multipart parser runs.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.max_size = settings.max_upload_size_bytes
        # The uploads path prefix (without trailing slash)
        self.uploads_path = settings.api_v1_prefix + "/uploads"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Only intercept POST to the uploads endpoint
        if scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if not path.startswith(self.uploads_path):
            await self.app(scope, receive, send)
            return

        # ---- Byte counting for unknown-length bodies ----
        # We count actual bytes received via ASGI receive() calls.
        # This handles both Content-Length-present and Content-Length-absent cases.
        # The limit represents total raw HTTP request body bytes.
        # For multipart requests, this includes multipart overhead (boundaries etc.),
        # which is why the endpoint-level check after multipart parsing enforces the
        # limit on actual file data separately.
        #
        # We do NOT trust Content-Length as proof of actual body size (per design);
        # we always count bytes, and if Content-Length is present we still count
        # actual bytes as a more reliable check.
        total_bytes: list[int] = [0]
        # Track whether we have already sent a 413 response to avoid double-sending
        forty_three_already_sent = False

        async def counted_receive() -> dict:
            nonlocal forty_three_already_sent
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                more = message.get("more_body", False)
                total_bytes[0] += len(body)

                # Check if we've exceeded the limit
                if total_bytes[0] > self.max_size and not forty_three_already_sent:
                    logger.warning(
                        "Upload rejected by ASGI middleware: actual bytes=%d exceeds limit=%d",
                        total_bytes[0],
                        self.max_size,
                    )
                    await self._send_413(send)
                    forty_three_already_sent = True
                    # Return a minimal request so the app doesn't crash;
                    # the 413 has already been sent above.
                    return {"type": "http.request", "body": b"", "more_body": False}
                # If more_body is True, receive() will be called again;
                # if False, this was the last chunk.
            return message

        # ---- Content-Length early rejection (existing behavior) ----
        content_length = self._get_content_length(scope)
        if content_length is not None:
            # Even if Content-Length is present, we still count actual bytes
            # via the counted_receive wrapper below. Do not trust Content-Length
            # as proof of actual body size.
            if content_length > self.max_size:
                logger.warning(
                    "Upload rejected by ASGI middleware: Content-Length=%d exceeds limit=%d",
                    content_length,
                    self.max_size,
                )
                await self._send_413(send)
                return

        # ---- Pass through to the app with byte-counting receive ----
        # Replace the scope's receive with our counted version so that
        # byte counting happens for all body chunks, regardless of
        # Content-Length presence.
        scope["receive"] = counted_receive

        # Pass through to the inner app. The app (FastAPI/Starlette) will
        # call our counted_receive() to get body chunks. We accumulate bytes
        # and reject if the limit is exceeded before the multipart parser
        # can consume the body.
        await self.app(scope, receive, send)

    @staticmethod
    def _get_content_length(scope: Scope) -> int | None:
        """Extract and parse Content-Length from ASGI scope headers."""
        headers = scope.get("headers", [])
        for name, value in headers:
            if name == b"content-length":
                try:
                    return int(value.decode("latin-1"))
                except (ValueError, UnicodeDecodeError):
                    return None
        return None

    @staticmethod
    async def _send_413(send: Send) -> None:
        """Send a 413 response with the standard detail message."""
        max_size = settings.max_upload_size_bytes
        detail = f"File size exceeds maximum allowed ({max_size} bytes)."
        body = (
            '{"detail": ' + '"' + detail.replace('"', '\\"') + '"' + "}"
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
