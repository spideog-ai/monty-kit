"""Revoke a worker: mark it revoking, then tell it to forget over the pinned link."""

import httpx2

from monty.core.pinning import pinned_client
from monty.fleet.registry import Registry, WorkerRecord

FORGET_PATH = "/pairing/forget"
FORGET_TIMEOUT_SECONDS = 5.0


async def send_forget(registry: Registry, record: WorkerRecord) -> bool:
    """Return True once the worker has forgotten its token and the record is gone."""
    try:
        async with pinned_client(
            record.worker_fp,
            headers={"Authorization": f"Bearer {record.token}"},
            timeout=FORGET_TIMEOUT_SECONDS,
        ) as client:
            response = await client.post(record.url + FORGET_PATH)
    except httpx2.HTTPError:
        return False
    if not response.is_success:
        return False
    registry.remove(record.token)
    return True


async def revoke_worker(registry: Registry, name: str) -> bool:
    return await send_forget(registry, registry.mark_revoking(name))
