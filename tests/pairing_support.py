import tomllib
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx2
from starlette.types import ASGIApp

from monty.core.certs import fingerprint_sha256, generate_self_signed
from monty.core.config import HwConfig, ServerConfig
from monty.core.pairing import ActiveCodeStore
from monty.core.tokens import load_token
from monty.fleet.pairing_app import build_pairing_app
from monty.fleet.registry import Registry
from monty.hw.server import build_app
from tls_support import RunningServer, serve_tls

BOOTSTRAP_TOKEN = "bootstrap-token-0123456789"


class Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@dataclass
class PairingEnv:
    root: Path
    hub: RunningServer
    worker: RunningServer
    hub_fp: str
    worker_fp: str
    clock: Clock
    worker_certs: tuple[Path, Path]
    worker_stack: ExitStack
    config_path: Path

    @property
    def store(self) -> ActiveCodeStore:
        return ActiveCodeStore(self.root / "pairing" / "active.json")

    @property
    def registry(self) -> Registry:
        return Registry(self.root / "fleet" / "workers.json")

    @property
    def token_file(self) -> Path:
        return self.root / "worker" / "token"

    @property
    def hub_fp_file(self) -> Path:
        return self.root / "worker" / "hub_fp"

    @property
    def unpaired_file(self) -> Path:
        return self.root / "worker" / "unpaired"

    @property
    def hub_address(self) -> str:
        return self.hub.base_url.removeprefix("https://")

    def worker_app(self, token: str) -> ASGIApp:
        config = HwConfig(
            server=ServerConfig(host="127.0.0.1", unpaired_file=str(self.unpaired_file))
        )
        return build_app(config, token)

    def restart_worker(self) -> None:
        port = int(self.worker.base_url.rsplit(":", 1)[1])
        self.worker_stack.close()
        self.worker_stack = ExitStack()
        cert, key = self.worker_certs
        self.worker = self.worker_stack.enter_context(
            serve_tls(self.worker_app(load_token(self.token_file)), cert, key, port)
        )


def hub_client(env: PairingEnv) -> httpx2.AsyncClient:
    from monty.core.pinning import pinned_client

    return pinned_client(env.hub_fp)


def write_config(
    env_root: Path, hub_cert: Path, hub_key: Path, worker_cert: Path
) -> Path:
    path = env_root / "monty.toml"
    path.write_text(
        f"""
[fleet]
cert_file = "{hub_cert}"
key_file = "{hub_key}"
pairing_dir = "{env_root / "pairing"}"
registry_file = "{env_root / "fleet" / "workers.json"}"

[hw.server]
cert_file = "{worker_cert}"
token_file = "{env_root / "worker" / "token"}"
hub_fp_file = "{env_root / "worker" / "hub_fp"}"
unpaired_file = "{env_root / "worker" / "unpaired"}"
"""
    )
    tomllib.loads(path.read_text())
    return path


@contextmanager
def pairing_env(root: Path) -> Iterator[PairingEnv]:
    (root / "worker").mkdir()
    hub_cert, hub_key = root / "hub.pem", root / "hub.key"
    worker_cert, worker_key = root / "worker.pem", root / "worker.key"
    generate_self_signed(hub_cert, hub_key, "127.0.0.1")
    generate_self_signed(worker_cert, worker_key, "127.0.0.1")
    hub_fp = fingerprint_sha256(hub_cert.read_bytes())
    worker_fp = fingerprint_sha256(worker_cert.read_bytes())
    clock = Clock()
    store = ActiveCodeStore(root / "pairing" / "active.json")
    registry = Registry(root / "fleet" / "workers.json")
    (root / "worker" / "unpaired").touch()
    with ExitStack() as hub_stack:
        hub = hub_stack.enter_context(
            serve_tls(
                build_pairing_app(store, registry, hub_fp, clock), hub_cert, hub_key
            )
        )
        worker_stack = ExitStack()
        env = PairingEnv(
            root=root,
            hub=hub,
            worker=hub,
            hub_fp=hub_fp,
            worker_fp=worker_fp,
            clock=clock,
            worker_certs=(worker_cert, worker_key),
            worker_stack=worker_stack,
            config_path=write_config(root, hub_cert, hub_key, worker_cert),
        )
        env.worker = worker_stack.enter_context(
            serve_tls(env.worker_app(BOOTSTRAP_TOKEN), worker_cert, worker_key)
        )
        try:
            yield env
        finally:
            env.worker_stack.close()
