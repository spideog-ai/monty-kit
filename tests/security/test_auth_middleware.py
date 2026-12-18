import hmac
from typing import Any

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from monty.core.auth import BearerAuthMiddleware

TOKEN = "secret-token-value"


async def reached(_request: Request) -> PlainTextResponse:
    return PlainTextResponse("inner")


def make_client() -> TestClient:
    app = Starlette(
        routes=[
            Route("/mcp", reached, methods=["GET", "POST"]),
            Route("/other", reached),
            Route("/", reached),
        ]
    )
    return TestClient(BearerAuthMiddleware(app, TOKEN))


@pytest.mark.parametrize("path", ["/mcp", "/other", "/", "/missing"])
def test_every_path_requires_the_token(path: str) -> None:
    response = make_client().get(path)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert "inner" not in response.text


@pytest.mark.parametrize(
    "header",
    [
        "",
        "Bearer",
        "Bearer ",
        "Bearer  ",
        "Basic dGVzdDp0ZXN0",
        f"Basic {TOKEN}",
        f"Token {TOKEN}",
        TOKEN,
        "Bearer wrong",
        f"Bearer {TOKEN}x",
        f"Bearer {TOKEN[:-1]}",
        f"Bearer {TOKEN} extra",
        f"Bearer  {TOKEN}",
        "Bearer \u00e9\u00e9",
    ],
)
def test_bad_authorization_headers_get_401(header: str) -> None:
    response = make_client().get(
        "/mcp", headers=[(b"Authorization", header.encode("utf-8"))]
    )
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_right_token_reaches_the_app() -> None:
    response = make_client().get("/mcp", headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 200
    assert response.text == "inner"


def test_scheme_is_case_insensitive() -> None:
    response = make_client().get("/mcp", headers={"Authorization": f"bearer {TOKEN}"})
    assert response.status_code == 200


def test_failure_body_never_contains_the_token() -> None:
    response = make_client().get("/mcp", headers={"Authorization": "Bearer wrong"})
    assert TOKEN not in response.text
    assert "wrong" not in response.text
    assert TOKEN not in str(response.headers)


def test_token_is_compared_with_hmac_compare_digest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[Any, Any]] = []
    real = hmac.compare_digest

    def spy(a: Any, b: Any) -> bool:
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    make_client().get("/mcp", headers={"Authorization": "Bearer presented"})
    assert calls == [(b"presented", TOKEN.encode())]


def test_failures_are_not_logged_with_the_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("DEBUG"):
        make_client().get("/mcp", headers={"Authorization": "Bearer presented"})
        make_client().get("/mcp", headers={"Authorization": f"Bearer {TOKEN}"})
    assert TOKEN not in caplog.text
    assert "presented" not in caplog.text


def test_empty_configured_token_is_rejected_at_construction() -> None:
    with pytest.raises(ValueError, match="token"):
        BearerAuthMiddleware(Starlette(), "")


@pytest.mark.parametrize(
    "values",
    [
        [f"Bearer {TOKEN}", "Bearer bad"],
        ["Bearer bad", f"Bearer {TOKEN}"],
        [f"Bearer {TOKEN}", f"Bearer {TOKEN}"],
    ],
)
def test_duplicate_authorization_headers_get_401(values: list[str]) -> None:
    headers = [(b"Authorization", value.encode()) for value in values]
    response = make_client().get("/mcp", headers=headers)
    assert response.status_code == 401


@pytest.mark.anyio
async def test_websocket_scope_is_closed_and_never_reaches_the_app() -> None:
    reached_app: list[str] = []
    sent: list[dict[str, Any]] = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        reached_app.append(scope["type"])

    async def receive() -> dict[str, Any]:
        return {"type": "websocket.connect"}

    async def send(message: Any) -> None:
        sent.append(message)

    middleware = BearerAuthMiddleware(inner, TOKEN)
    scope = {
        "type": "websocket",
        "path": "/mcp",
        "headers": [(b"authorization", f"Bearer {TOKEN}".encode())],
    }
    await middleware(scope, receive, send)
    assert reached_app == []
    assert [message["type"] for message in sent] == ["websocket.close"]
