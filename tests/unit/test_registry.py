import json
import os
import stat
from pathlib import Path

import pytest

from monty.fleet.registry import Registry, RegistryError, WorkerRecord


def record(name: str = "worker-1", token: str = "tok-1") -> WorkerRecord:
    return WorkerRecord(
        name=name,
        url=f"https://{name}.local:8765",
        worker_fp="aa" * 32,
        token=token,
        paired_at=1234.0,
        state="pending",
    )


def test_empty_registry_has_no_records(tmp_path: Path) -> None:
    assert Registry(tmp_path / "fleet" / "workers.json").records() == ()


def test_add_persists_a_private_file(tmp_path: Path) -> None:
    path = tmp_path / "fleet" / "workers.json"
    registry = Registry(path)
    registry.add(record())
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert Registry(path).records() == (record(),)
    assert json.loads(path.read_text())["workers"][0]["state"] == "pending"


def test_name_in_use_counts_every_state(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "workers.json")
    assert not registry.name_in_use("worker-1")
    registry.add(record())
    assert registry.name_in_use("worker-1")
    registry.mark_revoking("worker-1")
    assert registry.name_in_use("worker-1")
    assert not registry.name_in_use("worker-2")


def test_two_live_records_cannot_share_a_name(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "workers.json")
    registry.add(record())
    with pytest.raises(RegistryError):
        registry.add(record(token="tok-2"))


def test_a_new_record_may_follow_a_revoking_one(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "workers.json")
    registry.add(record())
    registry.mark_revoking("worker-1")
    registry.add(record(token="tok-2"))
    states = [(item.token, item.state) for item in registry.records()]
    assert states == [("tok-1", "revoking"), ("tok-2", "pending")]


def test_mark_paired_moves_pending_to_paired(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "workers.json")
    registry.add(record())
    registry.mark_paired("worker-1")
    assert registry.live("worker-1") is not None
    assert registry.records()[0].state == "paired"


def test_mark_paired_does_not_revive_a_revoking_record(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "workers.json")
    registry.add(record())
    registry.mark_revoking("worker-1")
    registry.mark_paired("worker-1")
    assert registry.records()[0].state == "revoking"


def test_mark_revoking_only_touches_live_records(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "workers.json")
    registry.add(record())
    registry.mark_revoking("worker-1")
    registry.add(record(token="tok-2"))
    registry.mark_revoking("worker-1")
    assert [item.state for item in registry.records()] == ["revoking", "revoking"]


def test_remove_deletes_by_token(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "workers.json")
    registry.add(record())
    registry.mark_revoking("worker-1")
    registry.add(record(token="tok-2"))
    registry.remove("tok-1")
    assert [item.token for item in registry.records()] == ["tok-2"]


def test_unknown_names_raise(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "workers.json")
    with pytest.raises(RegistryError):
        registry.mark_revoking("nobody")
    with pytest.raises(RegistryError):
        registry.mark_paired("nobody")


def test_corrupt_registry_raises(tmp_path: Path) -> None:
    path = tmp_path / "workers.json"
    path.write_text("{")
    with pytest.raises(RegistryError):
        Registry(path).records()
