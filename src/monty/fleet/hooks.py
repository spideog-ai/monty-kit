"""Deliver one event to the OpenClaw Gateway as POST /hooks/agent."""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

import anyio
import httpx2

from monty.core.config import HooksConfig

logger = logging.getLogger(__name__)

MAX_TRIES = 3
INITIAL_BACKOFF_SECONDS = 1.0
MAX_RETRY_AFTER_SECONDS = 60.0
REQUEST_TIMEOUT_SECONDS = 10.0
RETRY_STATUSES = frozenset({502, 503})
TOO_MANY_REQUESTS = 429

Sleep = Callable[[float], Awaitable[None]]


class HookClient:
    def __init__(
        self, config: HooksConfig, token: str, sleep: Sleep = anyio.sleep
    ) -> None:
        self._config = config
        self._token = token
        self._sleep = sleep

    async def send(self, message: str, idempotency_key: str) -> bool:
        body: dict[str, Any] = {"message": message}
        if self._config.channel is not None:
            body["channel"] = self._config.channel
        if self._config.to is not None:
            body["to"] = self._config.to
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Idempotency-Key": idempotency_key,
        }
        status: int | None = None
        for attempt in range(1, MAX_TRIES + 1):
            response = await self._post(headers, body)
            status = None if response is None else response.status_code
            if status is not None and 200 <= status < 300:
                return True
            if not self._retryable(status):
                logger.warning("hook dropped: gateway answered %s", status)
                return False
            if attempt < MAX_TRIES:
                await self._sleep(_delay(response, attempt))
        logger.warning(
            "hook dropped after %s tries (last status %s)", MAX_TRIES, status
        )
        return False

    async def _post(
        self, headers: dict[str, str], body: dict[str, Any]
    ) -> httpx2.Response | None:
        try:
            async with httpx2.AsyncClient(
                timeout=REQUEST_TIMEOUT_SECONDS, trust_env=False
            ) as client:
                return await client.post(self._config.url, headers=headers, json=body)
        except httpx2.HTTPError as error:
            logger.warning("hook request failed: %s", type(error).__name__)
            return None

    @staticmethod
    def _retryable(status: int | None) -> bool:
        return status is None or status in RETRY_STATUSES or status == TOO_MANY_REQUESTS


def _delay(response: httpx2.Response | None, attempt: int) -> float:
    backoff = INITIAL_BACKOFF_SECONDS * 2 ** (attempt - 1)
    if response is None or response.status_code != TOO_MANY_REQUESTS:
        return backoff
    text = response.headers.get("retry-after", "")
    if not text.isascii() or not text.isdecimal():
        return backoff
    return min(float(text), MAX_RETRY_AFTER_SECONDS)
