from pathlib import Path
from typing import Any

import pytest
import uvicorn

from monty.core.auth import BearerAuthMiddleware
from monty.core.config import ConfigError, HwConfig
from monty.hw import server

TOKEN = "main-test-token"


class Layout:
    def __init__(self, root: Path) -> None:
        self.config = root / "monty.toml"
        self.cert = root / "cert.pem"
        self.key = root / "key.pem"
        self.token = root / "token"
        self.cert.write_text("cert")
        self.key.write_text("key")
        self.token.write_text(TOKEN + "\n")
        self.write_config()

    def write_config(
        self,
        cert: bool = True,
        key: bool = True,
        token: bool = True,
        extra: str = "",
    ) -> None:
        lines = ["[hw.server]"]
        if cert:
            lines.append(f'cert_file = "{self.cert}"')
        if key:
            lines.append(f'key_file = "{self.key}"')
        if token:
            lines.append(f'token_file = "{self.token}"')
        self.config.write_text("\n".join(lines) + "\n" + extra)


@pytest.fixture
def layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Layout:
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    return Layout(tmp_path)


def test_default_config_path_is_etc_monty() -> None:
    assert server.DEFAULT_CONFIG_PATH == "/etc/monty/monty.toml"
    assert server.parse_args([]).config == "/etc/monty/monty.toml"
    assert server.parse_args(["--config", "x.toml"]).config == "x.toml"


def test_kwargs_carry_tls_files_host_and_port(layout: Layout) -> None:
    kwargs = server.uvicorn_kwargs(["--config", str(layout.config)])
    assert kwargs["host"] == "0.0.0.0"
    assert kwargs["port"] == 8765
    assert kwargs["ssl_certfile"] == str(layout.cert)
    assert kwargs["ssl_keyfile"] == str(layout.key)
    assert kwargs["timeout_graceful_shutdown"] == server.GRACEFUL_SHUTDOWN_SECONDS
    assert isinstance(kwargs["app"], BearerAuthMiddleware)


def test_host_and_port_come_from_config(layout: Layout) -> None:
    layout.config.write_text(
        layout.config.read_text() + 'host = "192.0.2.7"\nport = 9001\n'
    )
    kwargs = server.uvicorn_kwargs(["--config", str(layout.config)])
    assert (kwargs["host"], kwargs["port"]) == ("192.0.2.7", 9001)


def test_default_path_is_loaded_when_no_config_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    def fake_load(path: str | Path) -> Any:
        seen.append(str(path))
        raise ConfigError("stop here")

    monkeypatch.setattr(server, "load_config", fake_load)
    with pytest.raises(SystemExit):
        server.main([])
    assert seen == ["/etc/monty/monty.toml"]


def test_hw_config_reaches_build_server(
    layout: Layout, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout.write_config(extra='[hw.outputs.17]\nname = "lamp"\n')
    seen: list[HwConfig | None] = []
    real = server.build_server

    def spy(hw_config: HwConfig | None = None, **rest: Any) -> Any:
        seen.append(hw_config)
        return real(hw_config, **rest)

    monkeypatch.setattr(server, "build_server", spy)
    server.uvicorn_kwargs(["--config", str(layout.config)])
    assert len(seen) == 1
    assert seen[0] is not None
    assert [output.name for output in seen[0].outputs] == ["lamp"]


def test_main_runs_uvicorn_with_the_kwargs(
    layout: Layout, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(uvicorn, "run", lambda **kwargs: calls.append(kwargs))
    server.main(["--config", str(layout.config)])
    assert len(calls) == 1
    assert calls[0]["ssl_certfile"] == str(layout.cert)
    assert calls[0]["ssl_keyfile"] == str(layout.key)


def refuses(
    argv: list[str], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> str:
    ran: list[object] = []
    monkeypatch.setattr(uvicorn, "run", lambda **kwargs: ran.append(kwargs))
    with pytest.raises(SystemExit) as exit_info:
        server.main(argv)
    assert exit_info.value.code not in (0, None)
    assert ran == []
    return str(exit_info.value.code) + capsys.readouterr().err


def test_missing_config_exits_nonzero_with_a_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    message = refuses(["--config", str(tmp_path / "absent.toml")], capsys, monkeypatch)
    assert "cannot read config" in message


def test_missing_token_exits_nonzero(
    layout: Layout, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    layout.write_config(token=False)
    message = refuses(["--config", str(layout.config)], capsys, monkeypatch)
    assert "no token configured" in message


def test_empty_token_exits_nonzero(
    layout: Layout, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    layout.token.write_text("\n")
    message = refuses(["--config", str(layout.config)], capsys, monkeypatch)
    assert "is empty" in message


def test_missing_cert_setting_exits_nonzero(
    layout: Layout, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    layout.write_config(cert=False)
    message = refuses(["--config", str(layout.config)], capsys, monkeypatch)
    assert "cert_file" in message


def test_missing_key_setting_exits_nonzero(
    layout: Layout, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    layout.write_config(key=False)
    message = refuses(["--config", str(layout.config)], capsys, monkeypatch)
    assert "key_file" in message


def test_cert_file_that_does_not_exist_exits_nonzero(
    layout: Layout, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    layout.cert.unlink()
    message = refuses(["--config", str(layout.config)], capsys, monkeypatch)
    assert "TLS certificate file" in message


def test_key_file_that_does_not_exist_exits_nonzero(
    layout: Layout, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    layout.key.unlink()
    message = refuses(["--config", str(layout.config)], capsys, monkeypatch)
    assert "TLS key file" in message


def test_errors_never_print_the_token(
    layout: Layout, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    layout.cert.unlink()
    assert TOKEN not in refuses(["--config", str(layout.config)], capsys, monkeypatch)


def test_credentials_directory_token_is_used(
    layout: Layout, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    creds = tmp_path / "creds"
    creds.mkdir()
    (creds / "monty-hw-token").write_text("systemd-token")
    layout.write_config(token=False)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(creds))
    kwargs = server.uvicorn_kwargs(["--config", str(layout.config)])
    assert isinstance(kwargs["app"], BearerAuthMiddleware)
