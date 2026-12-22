"""Camera tool for the hardware worker."""

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from monty.core.config import CameraConfig
from monty.core.jpeg import JpegError, strip_jpeg_metadata
from monty.hw.camera import Camera, CameraError, Picamera2Camera


class CameraTools:
    def __init__(self, camera: Camera) -> None:
        self._camera = camera

    def take_photo(self) -> Image:
        try:
            jpeg = self._camera.capture_jpeg()
            return Image(data=strip_jpeg_metadata(jpeg), format="jpeg")
        except (CameraError, JpegError) as error:
            raise ToolError(str(error)) from error


def register(
    server: MCPServer, config: CameraConfig, camera: Camera | None = None
) -> None:
    tools = CameraTools(camera or Picamera2Camera(config.width, config.height))

    def take_photo() -> Image:
        """Take a photo with the camera and return it as a JPEG without metadata."""
        return tools.take_photo()

    server.add_tool(take_photo)
