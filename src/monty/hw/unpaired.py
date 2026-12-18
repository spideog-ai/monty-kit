"""The unpaired flag: while it exists the worker refuses every request."""

from pathlib import Path

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from monty.core.pairing import write_private

FORGET_PATH = "/pairing/forget"


def set_unpaired(flag: Path) -> None:
    write_private(flag, b"")


def clear_unpaired(flag: Path) -> None:
    flag.unlink(missing_ok=True)


def is_unpaired(flag: Path) -> bool:
    return flag.exists()


class ForgetRoute:
    """POST /pairing/forget sets the flag; everything else goes to the app."""

    def __init__(self, app: ASGIApp, flag: Path) -> None:
        self._app = app
        self._flag = flag

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != FORGET_PATH:
            await self._app(scope, receive, send)
            return
        if scope["method"] != "POST":
            response = PlainTextResponse(
                "method not allowed", status_code=405, headers={"Allow": "POST"}
            )
        else:
            set_unpaired(self._flag)
            response = PlainTextResponse("forgotten")
        await response(scope, receive, send)
