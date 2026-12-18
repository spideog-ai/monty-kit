"""Bearer token creation and loading."""

import os
import secrets
from collections.abc import Mapping
from pathlib import Path

CREDENTIAL_NAME = "monty-hw-token"
TOKEN_BYTES = 32


class TokenError(ValueError):
    pass


def generate_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def load_token(
    token_file: str | Path | None, environ: Mapping[str, str] | None = None
) -> str:
    """Read the token from the systemd credential, else from token_file."""
    environment = os.environ if environ is None else environ
    credentials_directory = environment.get("CREDENTIALS_DIRECTORY")
    if credentials_directory:
        credential = Path(credentials_directory) / CREDENTIAL_NAME
        if credential.exists():
            return _read(credential)
    if token_file is None:
        raise TokenError(
            "no token configured: provide the monty-hw-token credential "
            "or set [hw.server] token_file"
        )
    return _read(Path(token_file))


def _read(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise TokenError(f"cannot read token file {path}") from error
    token = text.strip()
    if not token:
        raise TokenError(f"token file {path} is empty")
    return token
