from pathlib import Path

import pytest

from monty.core.auth import BearerAuthMiddleware
from monty.fleet import service

TOKEN = "fleet-token-0123456789"


class Layout:
    def __init__(self, root: Path) -> None:
        self.config = root / "monty.toml"
        self.cert = root / "hub.pem"
        self.key = root / "hub.key"
        self.token = root / "fleet-token"
        self.cert.write_text("cert")
        self.key.write_text("key")
        self.token.write_text(TOKEN + "\n")
        self.write()

    def write(
        self, cert: bool = True, key: bool = True, token: bool = True, extra: str = ""
    ) -> None:
        lines = ["[fleet]"]
        if cert:
            lines.append(f'cert_file = "{self.cert}"')
        if key:
            lines.append(f'key_file = "{self.key}"')
        if token:
            lines.append(f'mcp_token_file = "{self.token}"')
        self.config.write_text("\n".join(lines) + "\n" + extra)

    def settings(self) -> service.FleetSettings:
        return service.load_settings(["--config", str(self.config)])


@pytest.fixture
def layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Layout:
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    return Layout(tmp_path)


def test_default_config_path_is_etc_monty() -> None:
    assert service.DEFAULT_CONFIG_PATH == "/etc/monty/monty.toml"
    assert service.parse_args([]).config == "/etc/monty/monty.toml"


def test_settings_carry_tls_files_and_the_token(layout: Layout) -> None:
    settings = layout.settings()
    assert settings.cert_file == str(layout.cert)
    assert settings.key_file == str(layout.key)
    assert settings.token == TOKEN
    assert settings.config.mcp_host == "127.0.0.1"


@pytest.mark.parametrize("missing", ["cert", "key", "token"])
def test_missing_cert_key_or_token_refuses_to_start(
    layout: Layout, missing: str
) -> None:
    layout.write(cert=missing != "cert", key=missing != "key", token=missing != "token")
    with pytest.raises(service.StartupError):
        layout.settings()


def test_nonexistent_cert_file_refuses_to_start(layout: Layout) -> None:
    layout.cert.unlink()
    with pytest.raises(service.StartupError, match="certificate"):
        layout.settings()


def test_nonexistent_key_file_refuses_to_start(layout: Layout) -> None:
    layout.key.unlink()
    with pytest.raises(service.StartupError, match="key"):
        layout.settings()


def test_unreadable_token_refuses_to_start(layout: Layout) -> None:
    layout.token.unlink()
    with pytest.raises(service.StartupError):
        layout.settings()


def test_non_loopback_mcp_host_refuses_to_start(layout: Layout) -> None:
    layout.write(extra='mcp_host = "0.0.0.0"\n')
    with pytest.raises(service.StartupError, match="mcp_host"):
        layout.settings()


def test_the_credential_directory_supplies_the_token(
    layout: Layout, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    credentials = tmp_path / "creds"
    credentials.mkdir()
    (credentials / "monty-fleet-token").write_text("from-credential\n")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(credentials))
    layout.write(token=False)
    assert layout.settings().token == "from-credential"


def test_main_exits_with_a_message_instead_of_a_traceback(
    layout: Layout, capsys: pytest.CaptureFixture[str]
) -> None:
    layout.write(token=False)
    with pytest.raises(SystemExit) as raised:
        service.main(["--config", str(layout.config)])
    assert "monty-fleet" in str(raised.value)


def test_the_loopback_app_is_behind_the_bearer_middleware(layout: Layout) -> None:
    app = service.build_mcp_app(
        layout.settings(),
        service.new_registry(layout.settings()),
        service.new_health(layout.settings()),
    )
    assert isinstance(app, BearerAuthMiddleware)


def test_hooks_are_off_by_default_and_load_no_hooks_token(layout: Layout) -> None:
    assert layout.settings().hooks_token is None


def test_disabled_hooks_ignore_a_missing_hooks_token_file(layout: Layout) -> None:
    layout.write(extra='[fleet.hooks]\ntoken_file = "/nonexistent/hooks"\n')
    assert layout.settings().hooks_token is None


def test_enabled_hooks_load_their_own_token(layout: Layout, tmp_path: Path) -> None:
    hooks_token = tmp_path / "hooks-token"
    hooks_token.write_text("hooks-secret-0123456789\n")
    layout.write(extra=f'[fleet.hooks]\nenabled = true\ntoken_file = "{hooks_token}"\n')
    assert layout.settings().hooks_token == "hooks-secret-0123456789"


def test_enabled_hooks_without_a_token_refuse_to_start(layout: Layout) -> None:
    layout.write(extra="[fleet.hooks]\nenabled = true\n")
    with pytest.raises(service.StartupError):
        layout.settings()


def test_the_settings_repr_hides_both_tokens(layout: Layout, tmp_path: Path) -> None:
    hooks_token = tmp_path / "hooks-token"
    hooks_token.write_text("hooks-secret-0123456789\n")
    layout.write(extra=f'[fleet.hooks]\nenabled = true\ntoken_file = "{hooks_token}"\n')
    text = repr(layout.settings())
    assert TOKEN not in text
    assert "hooks-secret-0123456789" not in text
