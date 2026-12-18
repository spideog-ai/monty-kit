"""The hub's record of paired workers."""

import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Literal

from monty.core.pairing import write_private

State = Literal["pending", "paired", "revoking"]
STATES: tuple[State, ...] = ("pending", "paired", "revoking")


class RegistryError(Exception):
    pass


@dataclass(frozen=True)
class WorkerRecord:
    name: str
    url: str
    worker_fp: str
    token: str
    paired_at: float
    state: State


class Registry:
    """Workers keyed by name among live records; revoking records may share a name."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def records(self) -> tuple[WorkerRecord, ...]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ()
        except (OSError, UnicodeDecodeError) as error:
            raise RegistryError(f"cannot read {self.path}") from error
        try:
            entries = json.loads(text)["workers"]
            return tuple(_record(entry) for entry in entries)
        except (ValueError, KeyError, TypeError) as error:
            raise RegistryError(f"invalid registry {self.path}") from error

    def live(self, name: str) -> WorkerRecord | None:
        for record in self.records():
            if record.name == name and record.state != "revoking":
                return record
        return None

    def name_in_use(self, name: str) -> bool:
        return any(record.name == name for record in self.records())

    def add(self, record: WorkerRecord) -> None:
        if self.live(record.name) is not None:
            raise RegistryError(f"{record.name} is already registered")
        self._save((*self.records(), record))

    def mark_paired(self, name: str) -> None:
        self._transition(name, "pending", "paired")

    def mark_revoking(self, name: str) -> WorkerRecord:
        live = self.live(name)
        if live is None:
            raise RegistryError(f"no live worker named {name}")
        self._replace(live, "revoking")
        return live

    def remove(self, token: str) -> None:
        self._save(tuple(item for item in self.records() if item.token != token))

    def drop_revoking(self, name: str) -> tuple[WorkerRecord, ...]:
        dropped = tuple(
            record
            for record in self.records()
            if record.name == name and record.state == "revoking"
        )
        if dropped:
            self._save(tuple(item for item in self.records() if item not in dropped))
        return dropped

    def _transition(self, name: str, source: State, target: State) -> None:
        live = self.live(name)
        if live is None:
            if not self.name_in_use(name):
                raise RegistryError(f"no worker named {name}")
            return
        if live.state == source:
            self._replace(live, target)

    def _replace(self, record: WorkerRecord, state: State) -> None:
        changed = replace(record, state=state)
        self._save(
            tuple(changed if item == record else item for item in self.records())
        )

    def _save(self, records: tuple[WorkerRecord, ...]) -> None:
        document = {"workers": [asdict(record) for record in records]}
        write_private(self.path, json.dumps(document, indent=2).encode("utf-8"))


def _record(entry: dict[str, Any]) -> WorkerRecord:
    state = entry["state"]
    if state not in STATES:
        raise ValueError(f"unknown state {state!r}")
    return WorkerRecord(
        name=str(entry["name"]),
        url=str(entry["url"]),
        worker_fp=str(entry["worker_fp"]),
        token=str(entry["token"]),
        paired_at=float(entry["paired_at"]),
        state=state,
    )
