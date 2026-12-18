"""Bearer token authentication for the hub and worker ASGI apps."""

import hmac
from pathlib import Path

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

BEARER_SCHEME = "bearer"


class BearerAuthMiddleware:
    def __init__(
        self, app: ASGIApp, token: str, unpaired_file: Path | None = None
    ) -> None:
        if not token:
            raise ValueError("token must not be empty")
        self._app = app
        self._token = token.encode("utf-8")
        self._unpaired_file = unpaired_file

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._app(scope, receive, send)
            return
        if scope["type"] == "http" and not self._unpaired() and self._authorized(scope):
            await self._app(scope, receive, send)
            return
        if scope["type"] == "http":
            response = PlainTextResponse(
                "unauthorized", status_code=401, headers={"WWW-Authenticate": "Bearer"}
            )
            await response(scope, receive, send)
            return
        await send({"type": "websocket.close", "code": 1008})

    def _unpaired(self) -> bool:
        return self._unpaired_file is not None and self._unpaired_file.exists()

    def _authorized(self, scope: Scope) -> bool:
        presented = _bearer_token(scope)
        return presented is not None and hmac.compare_digest(presented, self._token)


def _bearer_token(scope: Scope) -> bytes | None:
    values = [value for name, value in scope["headers"] if name == b"authorization"]
    if len(values) != 1:
        return None
    scheme, separator, token = values[0].partition(b" ")
    if not separator or scheme.decode("latin-1").lower() != BEARER_SCHEME or not token:
        return None
    return token
