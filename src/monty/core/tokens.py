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
    token_file: str | Path | None,
    environ: Mapping[str, str] | None = None,
    credential: str = CREDENTIAL_NAME,
) -> str:
    """Read the token from the named systemd credential, else from token_file."""
    environment = os.environ if environ is None else environ
    credentials_directory = environment.get("CREDENTIALS_DIRECTORY")
    if credentials_directory:
        credential_path = Path(credentials_directory) / credential
        if credential_path.exists():
            return _read(credential_path)
    if token_file is None:
        raise TokenError(
            f"no token configured: provide the {credential} credential "
            "or set token_file"
        )
    return _read(Path(token_file))


def _read(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except PermissionError as error:
        raise TokenError(
            f"cannot read token file {path}: run with sudo: token files are 0600 monty"
        ) from error
    except (OSError, UnicodeDecodeError) as error:
        raise TokenError(f"cannot read token file {path}") from error
    token = text.strip()
    if not token:
        raise TokenError(f"token file {path} is empty")
    return token
