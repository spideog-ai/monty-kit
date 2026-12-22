"""Camera access for the hardware worker."""

import importlib
import io
from typing import Any, Protocol


class CameraError(Exception):
    pass


class Camera(Protocol):
    def capture_jpeg(self) -> bytes: ...


class Picamera2Camera:
    def __init__(self, width: int, height: int) -> None:
        self._width = width
        self._height = height

    def capture_jpeg(self) -> bytes:
        try:
            picamera2 = importlib.import_module("picamera2")
        except ImportError as error:
            raise CameraError(
                "picamera2 is not installed; install python3-picamera2 with apt"
            ) from error
        try:
            camera: Any = picamera2.Picamera2()
            try:
                camera.configure(
                    camera.create_still_configuration(
                        main={"size": (self._width, self._height)}
                    )
                )
                camera.start()
                buffer = io.BytesIO()
                camera.capture_file(buffer, format="jpeg")
                return buffer.getvalue()
            finally:
                camera.close()
        except (RuntimeError, OSError) as error:
            raise CameraError(f"camera capture failed: {error}") from error
