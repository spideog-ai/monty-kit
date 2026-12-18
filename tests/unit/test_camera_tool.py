import base64
import io
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, ImageContent
from PIL import Image

from monty.core.config import CameraConfig
from monty.hw.camera import CameraError
from monty.hw.server import build_server
from monty.hw.tools.camera import CameraTools, register

COMMENT = b"secret comment"


def jpeg_with_comment() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (16, 8), (200, 10, 30)).save(
        buffer, format="JPEG", comment=COMMENT
    )
    return buffer.getvalue()


class FakeCamera:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.captures = 0

    def capture_jpeg(self) -> bytes:
        self.captures += 1
        return self.payload


class BrokenCamera:
    def capture_jpeg(self) -> bytes:
        raise CameraError("no camera attached")


def test_take_photo_returns_stripped_jpeg_image() -> None:
    camera = FakeCamera(jpeg_with_comment())
    image = CameraTools(camera).take_photo()
    assert camera.captures == 1
    assert image._mime_type == "image/jpeg"
    assert image.data is not None
    assert COMMENT not in image.data
    with Image.open(io.BytesIO(image.data)) as decoded:
        assert decoded.size == (16, 8)
        assert "comment" not in decoded.info


def test_take_photo_rejects_non_jpeg_from_camera() -> None:
    with pytest.raises(ToolError, match="not a JPEG"):
        CameraTools(FakeCamera(b"garbage bytes")).take_photo()


def test_take_photo_reports_camera_failure() -> None:
    with pytest.raises(ToolError, match="no camera attached"):
        CameraTools(BrokenCamera()).take_photo()


@pytest.mark.anyio
async def test_tool_is_listed_when_camera_is_configured() -> None:
    from monty.core.config import HwConfig

    server = build_server(
        HwConfig(camera=CameraConfig()), camera=FakeCamera(jpeg_with_comment())
    )
    names = {tool.name for tool in await server.list_tools()}
    assert "take_photo" in names


@pytest.mark.anyio
async def test_tool_is_absent_when_camera_is_not_configured() -> None:
    names = {tool.name for tool in await build_server().list_tools()}
    assert "take_photo" not in names


@pytest.mark.anyio
async def test_registered_tool_returns_image_content_without_metadata() -> None:
    from mcp.server.mcpserver import MCPServer

    server = MCPServer("test")
    register(server, CameraConfig(), camera=FakeCamera(jpeg_with_comment()))
    result = await server.call_tool("take_photo", {})
    assert isinstance(result, CallToolResult)
    assert len(result.content) == 1
    content = result.content[0]
    assert isinstance(content, ImageContent)
    assert content.mime_type == "image/jpeg"
    assert COMMENT not in base64.b64decode(content.data)


def test_picamera2_camera_does_not_import_picamera2_on_construction() -> None:
    import sys

    from monty.hw.camera import Picamera2Camera

    Picamera2Camera(width=640, height=480)
    assert "picamera2" not in sys.modules


def test_picamera2_camera_reports_missing_library() -> None:
    from monty.hw.camera import Picamera2Camera

    with pytest.raises(CameraError, match="picamera2"):
        Picamera2Camera(width=640, height=480).capture_jpeg()


def test_module_has_no_picamera2_import_at_top_level() -> None:
    import monty.hw.camera as module

    source = Path(module.__file__ or "").read_text()
    top_level = [
        line
        for line in source.splitlines()
        if line.startswith(("import picamera2", "from picamera2"))
    ]
    assert top_level == []
