"""Trust a worker by the SHA-256 of its leaf certificate, not by a CA."""

import hashlib
import hmac
import re
import ssl
from typing import Any

import httpx2

FINGERPRINT_PATTERN = re.compile(r"[0-9a-fA-F]{64}")


class PinError(ValueError):
    pass


def pinned_ssl_context(fingerprint: str) -> ssl.SSLContext:
    """Return a client context that accepts only the pinned certificate.

    The pin is enforced for both socket and memory-BIO (async) handshakes.
    """
    expected = _parse(fingerprint)

    def verify(der: bytes | None) -> None:
        if der is None or not hmac.compare_digest(
            hashlib.sha256(der).digest(), expected
        ):
            raise ssl.SSLCertVerificationError(
                "server certificate does not match the pinned fingerprint"
            )

    class PinnedSSLObject(ssl.SSLObject):
        def do_handshake(self) -> None:
            super().do_handshake()
            verify(self.getpeercert(binary_form=True))

    class PinnedSSLSocket(ssl.SSLSocket):
        def do_handshake(self, block: bool = False) -> None:
            super().do_handshake(block)
            verify(self.getpeercert(binary_form=True))

    class PinnedContext(ssl.SSLContext):
        sslobject_class = PinnedSSLObject
        sslsocket_class = PinnedSSLSocket

    context = PinnedContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


def pinned_client(fingerprint: str, **kwargs: Any) -> httpx2.AsyncClient:
    """Return an httpx2 client that only talks to the pinned certificate."""
    return httpx2.AsyncClient(verify=pinned_ssl_context(fingerprint), **kwargs)


def _parse(fingerprint: str) -> bytes:
    if not FINGERPRINT_PATTERN.fullmatch(fingerprint):
        raise PinError("pin must be 64 hex characters (SHA-256 of the certificate)")
    return bytes.fromhex(fingerprint)
