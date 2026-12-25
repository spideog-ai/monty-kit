import base64
from pathlib import Path

import pytest

from monty.core.tokens import TokenError, generate_token, load_token


def test_generate_token_is_urlsafe_and_long() -> None:
    token = generate_token()
    assert len(token) >= 43
    assert token == token.strip()
    assert generate_token() != token


def test_credentials_directory_wins_over_token_file(tmp_path: Path) -> None:
    credentials = tmp_path / "creds"
    credentials.mkdir()
    (credentials / "monty-hw-token").write_text("from-creds\n")
    fallback = tmp_path / "token"
    fallback.write_text("from-file")
    token = load_token(fallback, {"CREDENTIALS_DIRECTORY": str(credentials)})
    assert token == "from-creds"


def test_token_file_is_used_without_credentials_directory(tmp_path: Path) -> None:
    fallback = tmp_path / "token"
    fallback.write_text("from-file")
    assert load_token(fallback, {}) == "from-file"


def test_whitespace_and_newlines_are_stripped(tmp_path: Path) -> None:
    fallback = tmp_path / "token"
    fallback.write_text("  abc123 \r\n\n")
    assert load_token(fallback, {}) == "abc123"


def test_missing_everywhere_is_an_error() -> None:
    with pytest.raises(TokenError, match="no token configured"):
        load_token(None, {})


def test_missing_token_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(TokenError, match="cannot read token file"):
        load_token(tmp_path / "absent", {})


def test_empty_token_file_is_an_error(tmp_path: Path) -> None:
    fallback = tmp_path / "token"
    fallback.write_text(" \n")
    with pytest.raises(TokenError, match="is empty"):
        load_token(fallback, {})


def test_empty_credentials_file_does_not_fall_back(tmp_path: Path) -> None:
    credentials = tmp_path / "creds"
    credentials.mkdir()
    (credentials / "monty-hw-token").write_text("\n")
    fallback = tmp_path / "token"
    fallback.write_text("from-file")
    with pytest.raises(TokenError, match="is empty"):
        load_token(fallback, {"CREDENTIALS_DIRECTORY": str(credentials)})


def test_credentials_directory_without_the_file_falls_back(tmp_path: Path) -> None:
    credentials = tmp_path / "creds"
    credentials.mkdir()
    fallback = tmp_path / "token"
    fallback.write_text("from-file")
    token = load_token(fallback, {"CREDENTIALS_DIRECTORY": str(credentials)})
    assert token == "from-file"


def test_generate_token_carries_32_bytes_of_entropy() -> None:
    assert len(base64.urlsafe_b64decode(generate_token() + "=")) == 32


def test_a_named_credential_is_read_instead_of_the_worker_one(tmp_path: Path) -> None:
    credentials = tmp_path / "creds"
    credentials.mkdir()
    (credentials / "monty-hw-token").write_text("worker\n")
    (credentials / "monty-fleet-token").write_text("fleet\n")
    environment = {"CREDENTIALS_DIRECTORY": str(credentials)}
    assert load_token(None, environment, credential="monty-fleet-token") == "fleet"
    assert load_token(None, environment) == "worker"


def test_an_unreadable_token_file_says_to_use_sudo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token_file = tmp_path / "token"
    token_file.write_text("abc")

    def deny(self: Path, *args: object, **kwargs: object) -> str:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "read_text", deny)
    with pytest.raises(TokenError, match="run with sudo: token files are 0600 monty"):
        load_token(token_file, {})
