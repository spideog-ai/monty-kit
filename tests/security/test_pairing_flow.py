import asyncio
import hmac
import os
import stat
from collections.abc import Iterator
from pathlib import Path

import httpx2
import pytest
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

import monty
from monty.core import pairing
from monty.core.pinning import pinned_client
from monty.fleet.registry import RegistryError, WorkerRecord
from monty.fleet.revoke import revoke_worker
from monty.hw.join import JoinError, join
from pairing_support import PairingEnv, hub_client, pairing_env
from tls_support import RunningServer, serve_tls

WORKER_NAME = "worker-1"


@pytest.fixture
def env(tmp_path: Path) -> Iterator[PairingEnv]:
    with pairing_env(tmp_path) as running:
        yield running


def issue(env: PairingEnv, replace_name: str | None = None) -> str:
    code = pairing.generate_code()
    env.store.issue(code, replace_name, now=env.clock())
    return code


async def join_worker(
    env: PairingEnv, code: str, name: str = WORKER_NAME, replace: bool = False
) -> None:
    await join(
        env.hub_address,
        code,
        name=name,
        url=env.worker.base_url,
        worker_fp=env.worker_fp,
        token_file=env.token_file,
        hub_fp_file=env.hub_fp_file,
        unpaired_file=env.unpaired_file,
        replace=replace,
    )


async def ping_with(env: PairingEnv, token: str) -> httpx2.Response:
    async with pinned_client(env.worker_fp) as client:
        return await client.post(
            env.worker.mcp_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        )


def assert_no_token_written(env: PairingEnv) -> None:
    assert not env.token_file.exists()
    assert not env.hub_fp_file.exists()
    assert env.unpaired_file.exists()


@pytest.mark.anyio
async def test_correct_code_pairs_and_hub_pinned_client_pings_with_the_token(
    env: PairingEnv,
) -> None:
    code = issue(env)
    await join_worker(env, code)

    token = env.token_file.read_text().strip()
    assert env.hub_fp_file.read_text().strip() == env.hub_fp
    assert not env.unpaired_file.exists()
    [record] = env.registry.records()
    assert record.token == token
    assert record.name == WORKER_NAME
    assert record.url == env.worker.base_url
    assert record.worker_fp == env.worker_fp
    assert record.state == "pending"
    assert env.store.load() is None

    env.restart_worker()
    async with (
        pinned_client(
            record.worker_fp, headers={"Authorization": f"Bearer {record.token}"}
        ) as client,
        streamable_http_client(record.url + "/mcp", http_client=client) as (
            read,
            write,
        ),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        result = await session.call_tool("ping", {})
        assert result.structured_content == {"ok": True, "version": monty.__version__}


@pytest.mark.anyio
async def test_token_and_hub_fingerprint_files_are_private(env: PairingEnv) -> None:
    await join_worker(env, issue(env))
    for path in (env.token_file, env.hub_fp_file):
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    registry_file = env.root / "fleet" / "workers.json"
    assert stat.S_IMODE(os.stat(registry_file).st_mode) == 0o600


@pytest.mark.anyio
async def test_worker_sees_the_same_fingerprint_the_hub_reads_from_its_file(
    env: PairingEnv,
) -> None:
    await join_worker(env, issue(env))
    assert env.hub_fp_file.read_text().strip() == env.hub_fp


@pytest.mark.anyio
async def test_old_bootstrap_token_is_not_accepted_after_pairing(
    env: PairingEnv,
) -> None:
    await join_worker(env, issue(env))
    env.restart_worker()
    response = await ping_with(env, "bootstrap-token-0123456789")
    assert response.status_code == 401


@pytest.mark.anyio
async def test_expired_code_fails(env: PairingEnv) -> None:
    code = issue(env)
    env.clock.now += 600
    with pytest.raises(JoinError):
        await join_worker(env, code)
    assert_no_token_written(env)
    assert env.registry.records() == ()


@pytest.mark.anyio
async def test_code_one_second_before_expiry_still_works(env: PairingEnv) -> None:
    code = issue(env)
    env.clock.now += 599
    await join_worker(env, code)
    assert len(env.registry.records()) == 1


@pytest.mark.anyio
async def test_reused_code_fails(env: PairingEnv) -> None:
    code = issue(env)
    await join_worker(env, code)
    with pytest.raises(JoinError):
        await join_worker(env, code, name="worker-2")
    assert [record.name for record in env.registry.records()] == [WORKER_NAME]


@pytest.mark.anyio
async def test_success_deletes_the_active_code_file(env: PairingEnv) -> None:
    await join_worker(env, issue(env))
    assert not (env.root / "pairing" / "active.json").exists()


@pytest.mark.anyio
async def test_five_wrong_codes_burn_the_code(env: PairingEnv) -> None:
    code = issue(env)
    for attempt in range(1, 5):
        with pytest.raises(JoinError):
            await join_worker(env, pairing.generate_code())
        active = env.store.load()
        assert active is not None
        assert active.attempts == attempt
    with pytest.raises(JoinError):
        await join_worker(env, pairing.generate_code())
    assert env.store.load() is None
    with pytest.raises(JoinError):
        await join_worker(env, code)
    assert env.registry.records() == ()
    assert_no_token_written(env)


@pytest.mark.anyio
async def test_four_wrong_codes_then_the_right_one_still_pairs(
    env: PairingEnv,
) -> None:
    code = issue(env)
    for _ in range(4):
        with pytest.raises(JoinError):
            await join_worker(env, pairing.generate_code())
    await join_worker(env, code)
    assert len(env.registry.records()) == 1


@pytest.mark.anyio
async def test_a_new_pair_command_replaces_the_active_code(env: PairingEnv) -> None:
    first = issue(env)
    second = issue(env)
    with pytest.raises(JoinError):
        await join_worker(env, first)
    await join_worker(env, second)


@pytest.mark.anyio
async def test_typo_word_is_rejected_before_any_request(env: PairingEnv) -> None:
    code = issue(env)
    broken = code.replace(code.split(" ")[0], "notaword", 1)
    with pytest.raises(pairing.CodeError):
        await join_worker(env, broken)
    active = env.store.load()
    assert active is not None
    assert active.attempts == 0


class Interceptor:
    def __init__(self, hub: RunningServer, hub_fp: str) -> None:
        self.hub = hub
        self.hub_fp = hub_fp
        self.forwarded = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        body = await request.body()
        async with pinned_client(self.hub_fp) as client:
            upstream = await client.post(
                f"{self.hub.base_url}/pair",
                content=body,
                headers={"content-type": "application/json"},
            )
        self.forwarded += 1
        response = Response(
            upstream.content,
            status_code=upstream.status_code,
            media_type="application/json",
        )
        await response(scope, receive, send)


@pytest.mark.anyio
async def test_man_in_the_middle_is_refused_and_the_worker_gets_no_token(
    env: PairingEnv, tmp_path: Path
) -> None:
    code = issue(env)
    interceptor = Interceptor(env.hub, env.hub_fp)
    with (
        serve_tls(interceptor, tmp_path / "mitm.pem", tmp_path / "mitm.key") as mitm,
        pytest.raises(JoinError),
    ):
        await join(
            mitm.base_url.removeprefix("https://"),
            code,
            name=WORKER_NAME,
            url=env.worker.base_url,
            worker_fp=env.worker_fp,
            token_file=env.token_file,
            hub_fp_file=env.hub_fp_file,
            unpaired_file=env.unpaired_file,
        )
    assert interceptor.forwarded == 1
    assert env.registry.records() == ()
    assert_no_token_written(env)
    active = env.store.load()
    assert active is not None
    assert active.attempts == 1


@pytest.mark.anyio
async def test_existing_name_is_refused_without_replace(env: PairingEnv) -> None:
    await join_worker(env, issue(env))
    [original] = env.registry.records()
    env.unpaired_file.touch()
    with pytest.raises(JoinError):
        await join_worker(env, issue(env))
    assert env.registry.records() == (original,)
    active = env.store.load()
    assert active is not None
    assert active.attempts == 0


@pytest.mark.anyio
async def test_replace_code_replaces_the_named_worker(env: PairingEnv) -> None:
    await join_worker(env, issue(env))
    [original] = env.registry.records()
    env.unpaired_file.touch()
    await join_worker(env, issue(env, WORKER_NAME), replace=True)
    old, new = env.registry.records()
    assert old.token == original.token
    assert old.state == "revoking"
    assert new.name == WORKER_NAME
    assert new.state == "pending"
    assert new.token != original.token
    assert env.token_file.read_text().strip() == new.token


@pytest.mark.anyio
async def test_replace_code_cannot_pair_another_name(env: PairingEnv) -> None:
    code = issue(env, WORKER_NAME)
    with pytest.raises(JoinError):
        await join_worker(env, code, name="worker-2", replace=True)
    assert env.registry.records() == ()


@pytest.mark.anyio
async def test_replace_code_used_without_the_replace_flag_fails(
    env: PairingEnv,
) -> None:
    code = issue(env, WORKER_NAME)
    with pytest.raises(JoinError):
        await join_worker(env, code)
    assert env.registry.records() == ()


@pytest.mark.anyio
async def test_plain_code_used_with_the_replace_flag_fails(env: PairingEnv) -> None:
    code = issue(env)
    with pytest.raises(JoinError):
        await join_worker(env, code, replace=True)
    assert env.registry.records() == ()


@pytest.mark.anyio
async def test_replace_code_for_an_unknown_name_pairs_it_new(env: PairingEnv) -> None:
    await join_worker(env, issue(env, WORKER_NAME), replace=True)
    [record] = env.registry.records()
    assert record.state == "pending"


@pytest.mark.anyio
async def test_two_concurrent_posts_with_one_code_yield_one_success(
    env: PairingEnv, tmp_path: Path
) -> None:
    code = issue(env)
    second_token = tmp_path / "second-token"
    second_fp = tmp_path / "second-hub-fp"
    second_flag = tmp_path / "second-unpaired"
    second_flag.touch()

    async def second() -> None:
        await join(
            env.hub_address,
            code,
            name="worker-2",
            url=env.worker.base_url,
            worker_fp=env.worker_fp,
            token_file=second_token,
            hub_fp_file=second_fp,
            unpaired_file=second_flag,
        )

    results = await asyncio.gather(
        join_worker(env, code), second(), return_exceptions=True
    )
    failures = [item for item in results if isinstance(item, JoinError)]
    successes = [item for item in results if item is None]
    assert len(successes) == 1
    assert len(failures) == 1
    assert len(env.registry.records()) == 1


@pytest.mark.anyio
async def test_revoke_makes_the_worker_refuse_the_old_token(env: PairingEnv) -> None:
    await join_worker(env, issue(env))
    env.restart_worker()
    token = env.token_file.read_text().strip()
    assert (await ping_with(env, token)).status_code != 401

    assert await revoke_worker(env.registry, WORKER_NAME) is True

    assert env.registry.records() == ()
    assert env.unpaired_file.exists()
    assert (await ping_with(env, token)).status_code == 401


@pytest.mark.anyio
async def test_revoke_keeps_the_record_when_the_worker_is_unreachable(
    env: PairingEnv,
) -> None:
    env.registry.add(
        WorkerRecord(
            name=WORKER_NAME,
            url="https://127.0.0.1:1",
            worker_fp=env.worker_fp,
            token="tok",
            paired_at=0.0,
            state="paired",
        )
    )
    assert await revoke_worker(env.registry, WORKER_NAME) is False
    [record] = env.registry.records()
    assert record.state == "revoking"


@pytest.mark.anyio
async def test_revoke_does_not_send_the_token_to_an_unpinned_peer(
    env: PairingEnv,
) -> None:
    env.registry.add(
        WorkerRecord(
            name=WORKER_NAME,
            url=env.worker.base_url,
            worker_fp="00" * 32,
            token="tok",
            paired_at=0.0,
            state="paired",
        )
    )
    await join_worker(env, issue(env, "worker-2"), name="worker-2", replace=True)
    env.restart_worker()
    token = env.token_file.read_text().strip()
    assert await revoke_worker(env.registry, WORKER_NAME) is False
    assert not env.unpaired_file.exists()
    assert (await ping_with(env, token)).status_code != 401


@pytest.mark.anyio
async def test_revoking_an_unknown_name_raises(env: PairingEnv) -> None:
    with pytest.raises(RegistryError):
        await revoke_worker(env.registry, "nobody")


@pytest.mark.anyio
async def test_the_code_is_never_written_to_disk(env: PairingEnv) -> None:
    code = issue(env)
    await join_worker(env, code)
    needles = {
        code,
        code.replace(" ", "-"),
        code.replace(" ", ","),
        code.replace(" ", ""),
    }
    for path in env.root.rglob("*"):
        if path.is_file():
            content = path.read_bytes().decode("latin-1")
            for needle in needles:
                assert needle not in content, path


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mutation",
    [
        {"v": 2},
        {"nonce_w": "AAAA"},
        {"name": "Bad_Name"},
        {"name": "a" * 33},
        {"name": ""},
        {"v": None},
    ],
)
async def test_malformed_requests_are_refused_without_spending_an_attempt(
    env: PairingEnv, mutation: dict[str, object]
) -> None:
    issue(env)
    body: dict[str, object] = {
        "v": 1,
        "name": WORKER_NAME,
        "url": env.worker.base_url,
        "worker_fp": env.worker_fp,
        "nonce_w": pairing.encode_bytes(bytes(32)),
        "mac_w": pairing.encode_bytes(bytes(32)),
    }
    async with hub_client(env) as client:
        response = await client.post(
            f"{env.hub.base_url}/pair", json={**body, **mutation}
        )
    assert response.status_code in (400, 403)
    assert response.content == b""
    assert env.registry.records() == ()
    active = env.store.load()
    assert active is not None
    assert active.attempts == 0


@pytest.mark.anyio
async def test_non_json_body_is_refused(env: PairingEnv) -> None:
    issue(env)
    async with hub_client(env) as client:
        response = await client.post(f"{env.hub.base_url}/pair", content=b"not json")
    assert response.status_code in (400, 403)


@pytest.mark.anyio
async def test_wrong_mac_reply_is_a_bare_403(env: PairingEnv) -> None:
    issue(env)
    body = {
        "v": 1,
        "name": WORKER_NAME,
        "url": env.worker.base_url,
        "worker_fp": env.worker_fp,
        "nonce_w": pairing.encode_bytes(bytes(32)),
        "mac_w": pairing.encode_bytes(bytes(32)),
    }
    async with hub_client(env) as client:
        response = await client.post(f"{env.hub.base_url}/pair", json=body)
    assert response.status_code == 403
    assert response.content == b""


@pytest.mark.anyio
async def test_hub_compares_the_mac_in_constant_time(
    env: PairingEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    compared: list[tuple[bytes, bytes]] = []
    real = hmac.compare_digest

    def spy(left: bytes, right: bytes) -> bool:
        compared.append((left, right))
        return real(left, right)

    monkeypatch.setattr("monty.fleet.pairing_app.hmac.compare_digest", spy)
    await join_worker(env, issue(env))
    assert any(len(left) == 32 for left, _ in compared)
