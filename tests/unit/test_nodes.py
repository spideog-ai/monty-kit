import json
import time
from pathlib import Path

import pytest

from fleet_support import LOOPBACK_TOKEN, running_fleet
from monty import cli
from monty.core.config import FleetConfig
from monty.fleet.registry import WorkerRecord
from tls_support import free_port


class Clock:
    def __init__(self) -> None:
        self.now = time.time()

    def __call__(self) -> float:
        return self.now


def record(name: str, url: str, token: str) -> WorkerRecord:
    return WorkerRecord(
        name=name,
        url=url,
        worker_fp="a" * 64,
        token=token,
        paired_at=0.0,
        state="paired",
    )


def write_config(root: Path, port: int, token_file: Path | None) -> Path:
    path = root / "monty.toml"
    lines = ["[fleet]", f"mcp_port = {port}"]
    if token_file is not None:
        lines.append(f'mcp_token_file = "{token_file}"')
    path.write_text("\n".join(lines) + "\n")
    return path


@pytest.fixture
def token_file(tmp_path: Path) -> Path:
    path = tmp_path / "mcp-token"
    path.write_text(LOOPBACK_TOKEN + "\n")
    return path


def test_nodes_prints_both_workers(
    tmp_path: Path, token_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    port = free_port()
    clock = Clock()
    with running_fleet(tmp_path, FleetConfig(), port=port, clock=clock) as fleet:
        fleet.registry.add(record("worker-a", "https://worker-a.local:8765", "ta"))
        fleet.registry.add(record("worker-b", "https://worker-b.local:8765", "tb"))
        clock.now = time.time() - 12
        fleet.health.record_success("ta", ())
        clock.now = time.time()
        config = write_config(tmp_path, port, token_file)
        assert cli.main(["--config", str(config), "nodes"]) == 0
    output = capsys.readouterr().out
    lines = output.splitlines()
    assert lines[0].split() == ["NAME", "STATE", "ONLINE", "LAST", "SEEN", "URL"]
    row_a = next(line for line in lines if line.startswith("worker-a")).split()
    row_b = next(line for line in lines if line.startswith("worker-b")).split()
    assert row_a[:3] == ["worker-a", "paired", "online"]
    assert row_a[3] in {"12", "13"}
    assert row_a[4:] == ["s", "ago", "https://worker-a.local:8765"]
    assert row_b == [
        "worker-b",
        "paired",
        "offline",
        "never",
        "https://worker-b.local:8765",
    ]
    assert LOOPBACK_TOKEN not in output


def test_nodes_json_prints_the_raw_list(
    tmp_path: Path, token_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    port = free_port()
    with running_fleet(tmp_path, port=port) as fleet:
        fleet.registry.add(record("worker-a", "https://worker-a.local:8765", "ta"))
        config = write_config(tmp_path, port, token_file)
        assert cli.main(["--config", str(config), "nodes", "--json"]) == 0
    workers = json.loads(capsys.readouterr().out)
    assert workers == [
        {
            "name": "worker-a",
            "state": "paired",
            "online": False,
            "last_seen": None,
            "url": "https://worker-a.local:8765",
        }
    ]


def test_nodes_with_no_workers_says_so(
    tmp_path: Path, token_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    port = free_port()
    with running_fleet(tmp_path, port=port):
        config = write_config(tmp_path, port, token_file)
        assert cli.main(["--config", str(config), "nodes"]) == 0
    assert "no workers" in capsys.readouterr().out


def test_unreachable_fleet_exits_one_with_a_clear_message(
    tmp_path: Path, token_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = write_config(tmp_path, free_port(), token_file)
    assert cli.main(["--config", str(config), "nodes"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cannot reach the fleet at http://127.0.0.1:" in captured.err
    assert LOOPBACK_TOKEN not in captured.err


def test_wrong_token_exits_one_without_printing_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    port = free_port()
    wrong = tmp_path / "wrong-token"
    wrong.write_text("not-the-fleet-token-0123456789\n")
    with running_fleet(tmp_path, port=port):
        config = write_config(tmp_path, port, wrong)
        assert cli.main(["--config", str(config), "nodes"]) == 1
    captured = capsys.readouterr()
    assert "cannot reach the fleet" in captured.err
    assert "not-the-fleet-token-0123456789" not in captured.err + captured.out


def test_missing_token_file_setting_exits_one(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
    config = write_config(tmp_path, free_port(), None)
    assert cli.main(["--config", str(config), "nodes"]) == 1
    assert "no token configured" in capsys.readouterr().err
