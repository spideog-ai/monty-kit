"""The hub's pairing endpoint: POST /pair."""

import hmac
import json
import threading
import time
from collections.abc import Callable
from typing import Any, cast
from urllib.parse import urlsplit

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from monty.core import pairing
from monty.core.tokens import generate_token
from monty.fleet.registry import Registry, WorkerRecord

PAIR_LOCK = threading.Lock()
FINGERPRINT_LENGTH = 64
HEX_DIGITS = frozenset("0123456789abcdef")


def build_pairing_app(
    store: pairing.ActiveCodeStore,
    registry: Registry,
    hub_fp: str,
    clock: Callable[[], float] = time.time,
) -> Starlette:
    def refuse() -> Response:
        return Response(status_code=403)

    def malformed() -> Response:
        return Response(status_code=400)

    async def pair(request: Request) -> Response:
        body = await request.body()
        with PAIR_LOCK:
            return handle(body)

    def handle(body: bytes) -> Response:
        fields = parse_request(body)
        if fields is None:
            return malformed()
        active = store.load()
        if active is None:
            return refuse()
        if active.expired(clock()):
            store.delete()
            return refuse()
        name = fields.name
        if active.replace_name is not None:
            if name != active.replace_name:
                return refuse()
        elif registry.name_in_use(name):
            return refuse()
        expected = pairing.worker_mac(
            active.key,
            name=name,
            url=fields.url,
            worker_fp=fields.worker_fp,
            hub_fp_seen=hub_fp,
            nonce_w=fields.nonce_w,
        )
        if not hmac.compare_digest(expected, fields.mac_w):
            store.record_failure(active)
            return refuse()
        store.delete()
        token = generate_token()
        if active.replace_name is not None and registry.live(name) is not None:
            registry.mark_revoking(name)
        registry.add(
            WorkerRecord(
                name=name,
                url=fields.url,
                worker_fp=fields.worker_fp,
                token=token,
                paired_at=clock(),
                state="pending",
            )
        )
        nonce_h = pairing.generate_nonce()
        mac_h = pairing.hub_mac(
            active.key,
            name=name,
            worker_fp=fields.worker_fp,
            hub_fp=hub_fp,
            nonce_w=fields.nonce_w,
            nonce_h=nonce_h,
            token=token,
        )
        return JSONResponse(
            {
                "v": pairing.PROTOCOL_VERSION,
                "hub_fp": hub_fp,
                "token": token,
                "nonce_h": pairing.encode_bytes(nonce_h),
                "mac_h": pairing.encode_bytes(mac_h),
            }
        )

    return Starlette(routes=[Route("/pair", pair, methods=["POST"])])


class PairRequest:
    def __init__(
        self, name: str, url: str, worker_fp: str, nonce_w: bytes, mac_w: bytes
    ) -> None:
        self.name = name
        self.url = url
        self.worker_fp = worker_fp
        self.nonce_w = nonce_w
        self.mac_w = mac_w


def parse_request(body: bytes) -> PairRequest | None:
    try:
        parsed: Any = json.loads(body)
        if not isinstance(parsed, dict):
            return None
        document = cast("dict[str, Any]", parsed)
        version = document.get("v")
        name = document.get("name")
        url = document.get("url")
        worker_fp = document.get("worker_fp")
        nonce_text = document.get("nonce_w")
        mac_text = document.get("mac_w")
        if (
            isinstance(version, bool)
            or version != pairing.PROTOCOL_VERSION
            or not isinstance(name, str)
            or not pairing.valid_name(name)
            or not isinstance(url, str)
            or not _https_url(url)
            or not isinstance(worker_fp, str)
            or not _fingerprint(worker_fp)
            or not isinstance(nonce_text, str)
            or not isinstance(mac_text, str)
        ):
            return None
        nonce_w = pairing.decode_bytes(nonce_text)
        mac_w = pairing.decode_bytes(mac_text)
    except (ValueError, pairing.CodeError):
        return None
    if len(nonce_w) != pairing.NONCE_BYTES:
        return None
    return PairRequest(name, url, worker_fp, nonce_w, mac_w)


def _https_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme == "https" and bool(parts.hostname)
    except ValueError:
        return False


def _fingerprint(value: str) -> bool:
    return len(value) == FINGERPRINT_LENGTH and set(value) <= HEX_DIGITS
