"""Camera access and JPEG metadata stripping for the hardware worker."""

import importlib
import io
from typing import Any, Protocol

SOI = b"\xff\xd8"
EOI = b"\xff\xd9"
MARKER_PREFIX = 0xFF
SOI_CODE = 0xD8
EOI_CODE = 0xD9
SOS_CODE = 0xDA
TEM_CODE = 0x01
FIRST_RESTART_CODE = 0xD0
LAST_RESTART_CODE = 0xD7
FIRST_DROPPED_APP_CODE = 0xE1
LAST_APP_CODE = 0xEF
COMMENT_CODE = 0xFE
SEGMENT_LENGTH_SIZE = 2


class JpegError(ValueError):
    pass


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


def _has_no_payload(code: int) -> bool:
    return code in (SOI_CODE, EOI_CODE, TEM_CODE) or (
        FIRST_RESTART_CODE <= code <= LAST_RESTART_CODE
    )


def _is_dropped(code: int) -> bool:
    return FIRST_DROPPED_APP_CODE <= code <= LAST_APP_CODE or code == COMMENT_CODE


def _skip_entropy_coded_data(data: bytes, position: int) -> int:
    while position < len(data):
        if data[position] != MARKER_PREFIX:
            position += 1
            continue
        if position + 1 >= len(data):
            break
        following = data[position + 1]
        is_stuffed_zero = following == 0x00
        is_restart = FIRST_RESTART_CODE <= following <= LAST_RESTART_CODE
        if is_stuffed_zero or is_restart:
            position += 2
            continue
        return position
    raise JpegError("JPEG is truncated inside image data")


def strip_jpeg_metadata(data: bytes) -> bytes:
    """Return the JPEG without APP1 to APP15 and COM segments.

    Raises JpegError, a ValueError, when the input is not a JPEG or is cut short.
    """
    if not data.startswith(SOI):
        raise JpegError("input is not a JPEG: missing start-of-image marker")
    kept = bytearray(SOI)
    position = len(SOI)
    while True:
        if position + 2 > len(data):
            raise JpegError("JPEG is truncated: no end-of-image marker")
        if data[position] != MARKER_PREFIX:
            raise JpegError(f"invalid JPEG: expected a marker at byte {position}")
        code = data[position + 1]
        if code == MARKER_PREFIX:
            position += 1
            continue
        if code == 0x00:
            raise JpegError(
                f"invalid JPEG: stuffed byte outside image data at {position}"
            )
        if code == EOI_CODE:
            kept += EOI
            return bytes(kept)
        if _has_no_payload(code):
            kept += data[position : position + 2]
            position += 2
            continue
        length_end = position + 2 + SEGMENT_LENGTH_SIZE
        if length_end > len(data):
            raise JpegError("JPEG is truncated inside a segment header")
        length = int.from_bytes(data[position + 2 : length_end], "big")
        if length < SEGMENT_LENGTH_SIZE:
            raise JpegError(f"invalid JPEG: segment length {length} at byte {position}")
        segment_end = position + 2 + length
        if segment_end > len(data):
            raise JpegError("JPEG is truncated inside a segment")
        if not _is_dropped(code):
            kept += data[position:segment_end]
        position = segment_end
        if code == SOS_CODE:
            data_end = _skip_entropy_coded_data(data, position)
            kept += data[position:data_end]
            position = data_end
