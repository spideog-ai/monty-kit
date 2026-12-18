"""Revoke a worker: mark it revoking, then tell it to forget over the pinned link."""

import httpx2

from monty.core.pinning import pinned_client
from monty.fleet.registry import Registry

FORGET_PATH = "/pairing/forget"
FORGET_TIMEOUT_SECONDS = 5.0


async def revoke_worker(registry: Registry, name: str) -> bool:
    """Return True once the worker has forgotten its token and the record is gone."""
    record = registry.mark_revoking(name)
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
