import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

from monty import cli
from monty.core import pairing
from monty.core.config import load_config
from monty.fleet.registry import Registry, WorkerRecord


@pytest.fixture
def config_path(tmp_path: Path) -> Path:
    path = tmp_path / "monty.toml"
    path.write_text(
        f"""
[fleet]
pairing_dir = "{tmp_path / "pairing"}"
registry_file = "{tmp_path / "fleet" / "workers.json"}"

[hw.server]
cert_file = "{tmp_path / "worker.pem"}"
token_file = "{tmp_path / "token"}"
hub_fp_file = "{tmp_path / "hub_fp"}"
unpaired_file = "{tmp_path / "unpaired"}"
"""
    )
    return path


def run(config_path: Path, *arguments: str) -> int:
    return cli.main(["--config", str(config_path), *arguments])


def test_pair_prints_a_six_word_code_and_stores_its_key(
    config_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(config_path, "pair") == 0
    printed = capsys.readouterr().out
    code = next(line for line in printed.splitlines() if line.count(" ") == 5)
    assert pairing.check_code(code) == code
    active_path = tmp_path / "pairing" / "active.json"
    assert stat.S_IMODE(os.stat(active_path).st_mode) == 0o600
    document = json.loads(active_path.read_text())
    assert document["key"] == pairing.derive_key(code).hex()
    assert code not in active_path.read_text()
    assert document["replace_name"] is None


def test_pair_replace_binds_the_code_to_the_name(
    config_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(config_path, "pair", "--replace", "worker-1") == 0
    code = next(
        line for line in capsys.readouterr().out.splitlines() if line.count(" ") == 5
    )
    document = json.loads((tmp_path / "pairing" / "active.json").read_text())
    assert document["replace_name"] == "worker-1"
    assert document["key"] == pairing.derive_key(code, "worker-1").hex()


def test_pair_rejects_an_invalid_replace_name(
    config_path: Path, tmp_path: Path
) -> None:
    assert run(config_path, "pair", "--replace", "Bad Name") != 0
    assert not (tmp_path / "pairing" / "active.json").exists()


def test_second_pair_replaces_the_first(config_path: Path, tmp_path: Path) -> None:
    run(config_path, "pair")
    first = (tmp_path / "pairing" / "active.json").read_text()
    run(config_path, "pair")
    assert (tmp_path / "pairing" / "active.json").read_text() != first


def test_join_with_a_typo_fails_before_any_network_use(
    config_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = run(
        config_path,
        "join",
        "127.0.0.1:1",
        "abandon",
        "ability",
        "able",
        "about",
        "above",
        "abxent",
        "--name",
        "worker-1",
    )
    assert status != 0
    assert "abxent" in capsys.readouterr().err
    assert not (tmp_path / "token").exists()


def test_join_rejects_an_invalid_name(config_path: Path) -> None:
    status = run(
        config_path,
        "join",
        "127.0.0.1:1",
        *["abandon", "ability", "able", "about", "above", "absent"],
        "--name",
        "Not Valid",
    )
    assert status != 0


def test_unpair_sets_the_flag(config_path: Path, tmp_path: Path) -> None:
    assert run(config_path, "unpair") == 0
    assert (tmp_path / "unpaired").exists()


def test_revoke_of_an_unknown_name_fails(
    config_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(config_path, "revoke", "nobody") != 0
    assert "nobody" in capsys.readouterr().err


def test_revoke_marks_the_record_revoking_when_the_worker_is_down(
    config_path: Path, tmp_path: Path
) -> None:
    Registry(tmp_path / "fleet" / "workers.json").add(
        WorkerRecord(
            name="worker-1",
            url="https://127.0.0.1:1",
            worker_fp="aa" * 32,
            token="tok",
            paired_at=0.0,
            state="paired",
        )
    )
    assert run(config_path, "revoke", "worker-1") != 0
    [record] = Registry(tmp_path / "fleet" / "workers.json").records()
    assert record.state == "revoking"


def test_fleet_and_server_config_paths_are_parsed(
    config_path: Path, tmp_path: Path
) -> None:
    config = load_config(config_path)
    assert config.fleet.pairing_dir == str(tmp_path / "pairing")
    assert config.fleet.registry_file == str(tmp_path / "fleet" / "workers.json")
    assert config.hw.server.hub_fp_file == str(tmp_path / "hub_fp")
    assert config.hw.server.unpaired_file == str(tmp_path / "unpaired")


def test_default_paths_match_the_adr() -> None:
    from monty.core.config import FleetConfig, ServerConfig

    assert FleetConfig().pairing_dir == "/var/lib/monty/pairing"
    assert FleetConfig().registry_file == "/var/lib/monty/fleet/workers.json"
    assert FleetConfig().port == 8767
    assert ServerConfig().unpaired_file == "/var/lib/monty/unpaired"


def add_record(tmp_path: Path, name: str, state: str, token: str) -> None:
    from typing import cast

    from monty.fleet.registry import State

    Registry(tmp_path / "fleet" / "workers.json").add(
        WorkerRecord(
            name=name,
            url="https://127.0.0.1:1",
            worker_fp="aa" * 32,
            token=token,
            paired_at=0.0,
            state=cast("State", state),
        )
    )


def test_revoke_force_drops_revoking_records_without_contacting_the_worker(
    config_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from monty.fleet import revoke

    async def forbidden(*_: object, **__: object) -> bool:
        raise AssertionError("force must not contact the worker")

    monkeypatch.setattr(revoke, "send_forget", forbidden)
    monkeypatch.setattr(cli, "revoke_worker", forbidden)
    add_record(tmp_path, "worker-1", "paired", "tok-live")
    registry = Registry(tmp_path / "fleet" / "workers.json")
    registry.mark_revoking("worker-1")
    add_record(tmp_path, "worker-2", "paired", "tok-other")
    assert run(config_path, "revoke", "--force", "worker-1") == 0
    assert [record.name for record in registry.records()] == ["worker-2"]
    assert "worker-1" in capsys.readouterr().out


def test_revoke_force_leaves_live_records_alone(
    config_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    add_record(tmp_path, "worker-1", "paired", "tok-live")
    assert run(config_path, "revoke", "--force", "worker-1") != 0
    [record] = Registry(tmp_path / "fleet" / "workers.json").records()
    assert record.state == "paired"
    assert "worker-1" in capsys.readouterr().err


def test_an_unreadable_config_says_to_use_sudo(
    config_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def deny(self: Path, *args: object, **kwargs: object) -> str:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "read_text", deny)
    assert run(config_path, "nodes") == 1
    assert "run with sudo: token files are 0600 monty" in capsys.readouterr().err


def test_an_unreadable_token_says_to_use_sudo(
    config_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    token = config_path.parent / "mcp-token"
    token.write_text("secret")
    config_path.write_text(
        config_path.read_text().replace(
            "[fleet]", f'[fleet]\nmcp_token_file = "{token}"', 1
        )
    )
    real = Path.read_text

    def deny(self: Path, *args: object, **kwargs: object) -> str:
        if self == token:
            raise PermissionError(13, "Permission denied")
        return real(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_text", deny)
    assert run(config_path, "nodes") == 1
    assert "run with sudo: token files are 0600 monty" in capsys.readouterr().err


def test_the_restart_message_is_quiet_when_the_wrapper_restarts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[object] = []

    def fail(*args: object, **kwargs: object) -> None:
        calls.append(args)
        raise OSError("no systemctl")

    monkeypatch.setattr(subprocess, "run", fail)
    monkeypatch.setenv(cli.WRAPPER_RESTARTS_ENV, "1")
    cli._restart_worker()
    assert calls == []
    assert capsys.readouterr().err == ""
    monkeypatch.delenv(cli.WRAPPER_RESTARTS_ENV)
    cli._restart_worker()
    assert "restart monty-hw yourself" in capsys.readouterr().err
