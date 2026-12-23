import threading
import time
from collections import deque
from datetime import UTC, datetime
from typing import Any

MAX_CHAT = 40
MAX_LOG = 80
MAX_TEXT = 300


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Journal:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._chat: deque[dict[str, Any]] = deque(maxlen=MAX_CHAT)
        self._log: deque[dict[str, Any]] = deque(maxlen=MAX_LOG)
        self._photo: tuple[bytes, dict[str, Any]] | None = None
        self._photo_version = 0
        self._motion_started: float | None = None
        self._relay: dict[str, Any] | None = None
        self._seq = 0
        self._relays = 0

    def say(self, text: str) -> None:
        with self._lock:
            self._seq += 1
            self._chat.append(
                {"at": now_iso(), "text": text[:MAX_TEXT], "seq": self._seq}
            )

    def record(self, kind: str, text: str) -> None:
        with self._lock:
            self._seq += 1
            self._log.append(
                {
                    "at": now_iso(),
                    "kind": kind,
                    "text": text[:MAX_TEXT],
                    "seq": self._seq,
                }
            )

    def set_photo(self, worker: str, data: bytes) -> None:
        with self._lock:
            self._photo_version += 1
            self._photo = (
                data,
                {
                    "at": now_iso(),
                    "worker": worker,
                    "bytes": len(data),
                    "version": self._photo_version,
                },
            )

    def photo_bytes(self) -> bytes | None:
        with self._lock:
            return None if self._photo is None else self._photo[0]

    def mark_motion(self) -> None:
        with self._lock:
            self._motion_started = time.monotonic()

    def mark_relay_done(self) -> None:
        with self._lock:
            if self._motion_started is None:
                return
            seconds = round(time.monotonic() - self._motion_started, 2)
            self._motion_started = None
            self._relays += 1
            self._relay = {"seconds": seconds, "at": now_iso(), "count": self._relays}

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "chat": list(self._chat),
                "log": list(self._log),
                "photo": None if self._photo is None else self._photo[1],
                "relay": self._relay,
                "seq": self._seq,
            }
