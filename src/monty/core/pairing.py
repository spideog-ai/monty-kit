"""One-time pairing code, key derivation and message authentication."""

import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PROTOCOL_VERSION = 1
CODE_WORD_COUNT = 6
CODE_TTL_SECONDS = 600
MAX_ATTEMPTS = 5
NONCE_BYTES = 32
KEY_BYTES = 32
FILE_MODE = 0o600
HKDF_SALT = b"monty-pair-v1"
KEY_INFO = b"pair-key"
WORKER_LABEL = b"monty-pair-v1/worker"
HUB_LABEL = b"monty-pair-v1/hub"
NAME_PATTERN = re.compile(r"[a-z0-9-]{1,32}")
WORDLIST_RESOURCE = "bip39_english.txt"


class CodeError(ValueError):
    pass


@cache
def wordlist() -> tuple[str, ...]:
    text = resources.files("monty.core").joinpath(WORDLIST_RESOURCE).read_text("ascii")
    return tuple(text.split())


def generate_code() -> str:
    words = wordlist()
    return " ".join(secrets.choice(words) for _ in range(CODE_WORD_COUNT))


def normalise_code(code: str) -> str:
    return " ".join(code.lower().split())


def check_code(code: str) -> str:
    """Return the normalised code, or raise CodeError naming what is wrong."""
    normalised = normalise_code(code)
    words = normalised.split(" ") if normalised else []
    if len(words) != CODE_WORD_COUNT:
        raise CodeError(f"the code is {CODE_WORD_COUNT} words, got {len(words)}")
    known = set(wordlist())
    for word in words:
        if word not in known:
            raise CodeError(f"{word!r} is not in the word list")
    return normalised


def valid_name(name: str) -> bool:
    return NAME_PATTERN.fullmatch(name) is not None


def derive_key(code: str, replace_name: str | None = None) -> bytes:
    info = KEY_INFO if replace_name is None else KEY_INFO + b"/" + replace_name.encode()
    return HKDF(
        algorithm=hashes.SHA256(), length=KEY_BYTES, salt=HKDF_SALT, info=info
    ).derive(normalise_code(code).encode())


def length_prefixed(*fields: bytes) -> bytes:
    return b"".join(len(field).to_bytes(4, "big") + field for field in fields)


def worker_mac(
    key: bytes,
    *,
    name: str,
    url: str,
    worker_fp: str,
    hub_fp_seen: str,
    nonce_w: bytes,
) -> bytes:
    message = length_prefixed(
        WORKER_LABEL,
        name.encode(),
        url.encode(),
        worker_fp.encode(),
        hub_fp_seen.encode(),
        nonce_w,
    )
    return hmac.new(key, message, hashlib.sha256).digest()


def hub_mac(
    key: bytes,
    *,
    name: str,
    worker_fp: str,
    hub_fp: str,
    nonce_w: bytes,
    nonce_h: bytes,
    token: str,
) -> bytes:
    message = length_prefixed(
        HUB_LABEL,
        name.encode(),
        worker_fp.encode(),
        hub_fp.encode(),
        nonce_w,
        nonce_h,
        token.encode(),
    )
    return hmac.new(key, message, hashlib.sha256).digest()


def generate_nonce() -> bytes:
    return secrets.token_bytes(NONCE_BYTES)


def encode_bytes(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def decode_bytes(text: str) -> bytes:
    try:
        return base64.b64decode(
            text + "=" * (-len(text) % 4), altchars=b"-_", validate=True
        )
    except (binascii.Error, ValueError) as error:
        raise CodeError("not base64url") from error


@dataclass(frozen=True)
class ActiveCode:
    key: bytes = field(repr=False)
    expires_at: float
    attempts: int
    replace_name: str | None

    def expired(self, now: float) -> bool:
        return now >= self.expires_at


class ActiveCodeStore:
    """The single active pairing code, kept as its derived key, never the words."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def issue(self, code: str, replace_name: str | None, *, now: float) -> ActiveCode:
        active = ActiveCode(
            key=derive_key(code, replace_name),
            expires_at=now + CODE_TTL_SECONDS,
            attempts=0,
            replace_name=replace_name,
        )
        self._save(active)
        return active

    def load(self) -> ActiveCode | None:
        try:
            document = json.loads(self.path.read_text(encoding="utf-8"))
            replace_name = document["replace_name"]
            if replace_name is not None and not isinstance(replace_name, str):
                return None
            return ActiveCode(
                key=bytes.fromhex(document["key"]),
                expires_at=float(document["expires_at"]),
                attempts=int(document["attempts"]),
                replace_name=replace_name,
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def record_failure(self, active: ActiveCode) -> ActiveCode | None:
        attempts = active.attempts + 1
        if attempts >= MAX_ATTEMPTS:
            self.delete()
            return None
        updated = ActiveCode(
            key=active.key,
            expires_at=active.expires_at,
            attempts=attempts,
            replace_name=active.replace_name,
        )
        self._save(updated)
        return updated

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)

    def _save(self, active: ActiveCode) -> None:
        document = {
            "key": active.key.hex(),
            "expires_at": active.expires_at,
            "attempts": active.attempts,
            "replace_name": active.replace_name,
        }
        write_private(self.path, json.dumps(document).encode("utf-8"))


def write_private(path: Path, content: bytes) -> None:
    """Atomically write content to path with mode 0600."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        os.fchmod(descriptor, FILE_MODE)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
