"""Trust a worker by the SHA-256 of its leaf certificate, not by a CA."""

import hashlib
import hmac
import re
import ssl
from collections.abc import Iterable
from typing import Any

import anyio
import httpcore2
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


class ClosingStream(httpcore2.AsyncNetworkStream):
    def __init__(self, inner: httpcore2.AsyncNetworkStream) -> None:
        self._inner = inner

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return await self._inner.read(max_bytes, timeout)

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        await self._inner.write(buffer, timeout)

    async def aclose(self) -> None:
        await self._inner.aclose()

    async def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        try:
            return await self._inner.start_tls(ssl_context, server_hostname, timeout)
        except BaseException:
            with anyio.CancelScope(shield=True):
                await self._inner.aclose()
            raise

    def get_extra_info(self, info: str) -> Any:
        return self._inner.get_extra_info(info)


class ClosingBackend(httpcore2.AsyncNetworkBackend):
    def __init__(self) -> None:
        self._inner = httpcore2.AutoBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        stream = await self._inner.connect_tcp(
            host, port, timeout, local_address, socket_options
        )
        return ClosingStream(stream)

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        stream = await self._inner.connect_unix_socket(path, timeout, socket_options)
        return ClosingStream(stream)

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class ClosingTransport(httpx2.AsyncHTTPTransport):
    def __init__(self, verify: ssl.SSLContext) -> None:
        super().__init__(verify=verify)
        self._pool._network_backend = ClosingBackend()  # pyright: ignore[reportPrivateUsage]


def pinned_client(fingerprint: str, **kwargs: Any) -> httpx2.AsyncClient:
    """Return an httpx2 client that only talks to the pinned certificate."""
    context = pinned_ssl_context(fingerprint)
    return httpx2.AsyncClient(
        verify=context, transport=ClosingTransport(context), **kwargs
    )


def _parse(fingerprint: str) -> bytes:
    if not FINGERPRINT_PATTERN.fullmatch(fingerprint):
        raise PinError("pin must be 64 hex characters (SHA-256 of the certificate)")
    return bytes.fromhex(fingerprint)
