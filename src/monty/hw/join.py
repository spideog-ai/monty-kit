"""The worker side of pairing: monty join."""

import asyncio
import hashlib
import hmac
import ssl
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

import httpx2

from monty.core import pairing
from monty.core.config import DEFAULT_FLEET_PORT
from monty.core.pinning import pinned_client
from monty.hw.unpaired import clear_unpaired

PROBE_TIMEOUT_SECONDS = 10.0
REQUEST_TIMEOUT_SECONDS = 10.0
HTTP_FORBIDDEN = 403
SPENT_CODE_HINT = "that code is now spent: run `monty pair` on the hub again"


class JoinError(Exception):
    pass


async def join(
    hub: str,
    code: str,
    *,
    name: str,
    url: str,
    worker_fp: str,
    token_file: Path,
    hub_fp_file: Path,
    unpaired_file: Path,
    replace: bool = False,
    restart: Callable[[], None] | None = None,
) -> str:
    """Pair with the hub. Returns the hub fingerprint that is now trusted."""
    normalised = pairing.check_code(code)
    if not pairing.valid_name(name):
        raise JoinError("the name must be 1 to 32 characters of a-z, 0-9 and -")
    host, port = _split_hub(hub)
    key = pairing.derive_key(normalised, name if replace else None)
    hub_fp_seen = await _peer_fingerprint(host, port)
    nonce_w = pairing.generate_nonce()
    mac_w = pairing.worker_mac(
        key,
        name=name,
        url=url,
        worker_fp=worker_fp,
        hub_fp_seen=hub_fp_seen,
        nonce_w=nonce_w,
    )
    reply = await _post_pair(
        _hub_url(host, port),
        hub_fp_seen,
        {
            "v": pairing.PROTOCOL_VERSION,
            "name": name,
            "url": url,
            "worker_fp": worker_fp,
            "nonce_w": pairing.encode_bytes(nonce_w),
            "mac_w": pairing.encode_bytes(mac_w),
        },
    )
    token = verify_hub_reply(
        reply,
        key=key,
        name=name,
        worker_fp=worker_fp,
        hub_fp_seen=hub_fp_seen,
        nonce_w=nonce_w,
    )
    pairing.write_private(token_file, (token + "\n").encode("ascii"))
    pairing.write_private(hub_fp_file, (hub_fp_seen + "\n").encode("ascii"))
    clear_unpaired(unpaired_file)
    if restart is not None:
        restart()
    return hub_fp_seen


def verify_hub_reply(
    reply: Mapping[str, Any],
    *,
    key: bytes,
    name: str,
    worker_fp: str,
    hub_fp_seen: str,
    nonce_w: bytes,
) -> str:
    """Return the token only if the hub proved it knows the code and its identity."""
    try:
        version = reply["v"]
        hub_fp = reply["hub_fp"]
        token = reply["token"]
        nonce_text = reply["nonce_h"]
        mac_text = reply["mac_h"]
        if (
            isinstance(version, bool)
            or version != pairing.PROTOCOL_VERSION
            or not isinstance(hub_fp, str)
            or not isinstance(token, str)
            or not token.isascii()
            or not token
            or not isinstance(nonce_text, str)
            or not isinstance(mac_text, str)
        ):
            raise JoinError(f"malformed reply from the hub; {SPENT_CODE_HINT}")
        nonce_h = pairing.decode_bytes(nonce_text)
        mac_h = pairing.decode_bytes(mac_text)
    except (KeyError, TypeError, pairing.CodeError) as error:
        raise JoinError(f"malformed reply from the hub; {SPENT_CODE_HINT}") from error
    if len(nonce_h) != pairing.NONCE_BYTES:
        raise JoinError(f"malformed reply from the hub; {SPENT_CODE_HINT}")
    expected = pairing.hub_mac(
        key,
        name=name,
        worker_fp=worker_fp,
        hub_fp=hub_fp,
        nonce_w=nonce_w,
        nonce_h=nonce_h,
        token=token,
    )
    fingerprint_matches = hmac.compare_digest(
        hub_fp.encode("utf-8"), hub_fp_seen.encode("utf-8")
    )
    mac_matches = hmac.compare_digest(expected, mac_h)
    if not (fingerprint_matches and mac_matches):
        raise JoinError(f"the hub's reply did not verify; {SPENT_CODE_HINT}")
    return token


def _split_hub(hub: str) -> tuple[str, int]:
    try:
        parts = urlsplit(f"//{hub}")
        host = parts.hostname
        port = parts.port or DEFAULT_FLEET_PORT
    except ValueError as error:
        raise JoinError(f"cannot read the hub address {hub!r}") from error
    if not host:
        raise JoinError(f"cannot read the hub address {hub!r}")
    return host, port


def _hub_url(host: str, port: int) -> str:
    bracketed = f"[{host}]" if ":" in host else host
    return f"https://{bracketed}:{port}/pair"


async def _peer_fingerprint(host: str, port: int) -> str:
    """Connect without CA or hostname checks and return the SHA-256 of the leaf DER."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=context),
            PROBE_TIMEOUT_SECONDS,
        )
    except (OSError, TimeoutError) as error:
        raise JoinError(f"cannot reach the hub at {host}:{port}: {error}") from error
    try:
        ssl_object = writer.get_extra_info("ssl_object")
        der = ssl_object.getpeercert(binary_form=True) if ssl_object else None
    finally:
        writer.close()
    if der is None:
        raise JoinError("the hub did not present a certificate")
    return hashlib.sha256(der).hexdigest()


async def _post_pair(
    url: str, hub_fp_seen: str, body: Mapping[str, object]
) -> Mapping[str, Any]:
    try:
        async with pinned_client(
            hub_fp_seen, timeout=REQUEST_TIMEOUT_SECONDS
        ) as client:
            response = await client.post(url, json=body)
    except httpx2.HTTPError as error:
        raise JoinError(f"the hub did not answer: {error}") from error
    if response.status_code == HTTP_FORBIDDEN:
        raise JoinError(
            "the hub refused: the code is wrong, expired or spent, "
            "or the name is taken (use --replace with a --replace code)"
        )
    if not response.is_success:
        raise JoinError(f"the hub answered {response.status_code}")
    try:
        document = response.json()
    except ValueError as error:
        raise JoinError(f"malformed reply from the hub; {SPENT_CODE_HINT}") from error
    if not isinstance(document, dict):
        raise JoinError(f"malformed reply from the hub; {SPENT_CODE_HINT}")
    return cast("dict[str, Any]", document)
