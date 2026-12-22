import base64
import io
import stat
from collections.abc import Iterator
from contextlib import AbstractContextManager
from dataclasses import replace
from pathlib import Path

import pytest
from mcp.server.mcpserver import Image
from mcp.types import CallToolResult, ImageContent
from PIL import Image as PilImage

from fleet_support import (
    Fleet,
    Worker,
    fast_config,
    fleet_session,
    make_worker,
    running_fleet,
    supervised,
    tool_names,
    wait_until,
)
from monty.core.config import PhotosConfig


def jpeg_bytes(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    PilImage.new("RGB", (width, height), (1, 2, 3)).save(buffer, format="JPEG")
    return buffer.getvalue()


SENT = jpeg_bytes(48, 24)
OVERSIZED = jpeg_bytes(1281, 8)


def take_photo() -> Image:
    return Image(data=SENT, format="jpeg")


def take_big_photo() -> Image:
    return Image(data=OVERSIZED, format="jpeg")


def fleet_with(root: Path, photos: PhotosConfig) -> AbstractContextManager[Fleet]:
    root.mkdir(exist_ok=True)
    return running_fleet(root, replace(fast_config(), photos=photos))


@pytest.fixture
def worker(tmp_path: Path) -> Iterator[Worker]:
    running = make_worker(tmp_path, "worker-a", 1.0)
    running.extra_tools = {"take_photo": take_photo, "take_big_photo": take_big_photo}
    running.start()
    try:
        yield running
    finally:
        running.stop()


async def call(fleet: Fleet, worker: Worker, tool: str) -> CallToolResult:
    fleet.registry.add(worker.record())
    async with supervised(fleet), fleet_session(fleet) as session:

        async def listed() -> bool:
            return f"worker-a__{tool}" in await tool_names(session)

        await wait_until(listed)
        return await session.call_tool(f"worker-a__{tool}", {})


@pytest.mark.anyio
async def test_photo_is_saved_through_the_proxy(tmp_path: Path, worker: Worker) -> None:
    directory = tmp_path / "photos"
    photos = PhotosConfig(enabled=True, dir=str(directory))
    with fleet_with(tmp_path / "hub", photos) as fleet:
        result = await call(fleet, worker, "take_photo")
    assert result.is_error is False
    assert not any(isinstance(item, ImageContent) for item in result.content)
    assert isinstance(result.structured_content, dict)
    path = Path(result.structured_content["path"])
    assert result.structured_content["width"] == 48
    assert result.structured_content["height"] == 24
    assert result.structured_content["bytes"] == len(SENT)
    assert path.read_bytes() == SENT
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert path.name.startswith("worker-a-")


@pytest.mark.anyio
async def test_oversized_photo_is_refused_and_nothing_is_written(
    tmp_path: Path, worker: Worker
) -> None:
    directory = tmp_path / "photos"
    photos = PhotosConfig(enabled=True, dir=str(directory))
    with fleet_with(tmp_path / "hub", photos) as fleet:
        result = await call(fleet, worker, "take_big_photo")
    assert result.is_error is True
    assert not directory.exists()


@pytest.mark.anyio
async def test_disabled_proxy_forwards_the_image_unchanged(
    tmp_path: Path, worker: Worker
) -> None:
    directory = tmp_path / "photos"
    with fleet_with(tmp_path / "hub", PhotosConfig(dir=str(directory))) as fleet:
        result = await call(fleet, worker, "take_photo")
    images = [item for item in result.content if isinstance(item, ImageContent)]
    assert len(images) == 1
    assert base64.b64decode(images[0].data) == SENT
    assert not directory.exists()
