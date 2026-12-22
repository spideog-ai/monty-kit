"""JPEG marker parsing shared by the hardware worker and the fleet hub."""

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
NON_FRAME_CODES = (0xC4, 0xC8, 0xCC)
FIRST_FRAME_CODE = 0xC0
LAST_FRAME_CODE = 0xCF
FRAME_HEADER_SIZE = 5


class JpegError(ValueError):
    pass


def _has_no_payload(code: int) -> bool:
    return code in (SOI_CODE, EOI_CODE, TEM_CODE) or (
        FIRST_RESTART_CODE <= code <= LAST_RESTART_CODE
    )


def _is_dropped(code: int) -> bool:
    return FIRST_DROPPED_APP_CODE <= code <= LAST_APP_CODE or code == COMMENT_CODE


def _is_frame_header(code: int) -> bool:
    return FIRST_FRAME_CODE <= code <= LAST_FRAME_CODE and code not in NON_FRAME_CODES


def _require_soi(data: bytes) -> None:
    if not data.startswith(SOI):
        raise JpegError("input is not a JPEG: missing start-of-image marker")


def _segment_length(data: bytes, position: int) -> int:
    length_end = position + 2 + SEGMENT_LENGTH_SIZE
    if length_end > len(data):
        raise JpegError("JPEG is truncated inside a segment header")
    length = int.from_bytes(data[position + 2 : length_end], "big")
    if length < SEGMENT_LENGTH_SIZE:
        raise JpegError(f"invalid JPEG: segment length {length} at byte {position}")
    return length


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


def _frame_size(data: bytes, position: int, length: int) -> tuple[int, int]:
    if length < SEGMENT_LENGTH_SIZE + FRAME_HEADER_SIZE:
        raise JpegError("JPEG frame header is too short")
    body_start = position + 2 + SEGMENT_LENGTH_SIZE
    body = data[body_start : body_start + FRAME_HEADER_SIZE]
    if len(body) < FRAME_HEADER_SIZE:
        raise JpegError("JPEG is truncated inside the frame header")
    height = int.from_bytes(body[1:3], "big")
    width = int.from_bytes(body[3:5], "big")
    if width == 0 or height == 0:
        raise JpegError("JPEG frame header has a zero dimension")
    return width, height


def strip_jpeg_metadata(data: bytes) -> bytes:
    """Return the JPEG without APP1 to APP15 and COM segments.

    Raises JpegError, a ValueError, when the input is not a JPEG or is cut short.
    """
    _require_soi(data)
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
        length = _segment_length(data, position)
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


def jpeg_dimensions(data: bytes) -> tuple[int, int]:
    """Return (width, height) from the first frame header.

    Raises JpegError, a ValueError, when the input is not a JPEG or has no frame
    header before the image data.
    """
    _require_soi(data)
    position = len(SOI)
    while position + 2 <= len(data):
        if data[position] != MARKER_PREFIX:
            raise JpegError(f"invalid JPEG: expected a marker at byte {position}")
        code = data[position + 1]
        if code == MARKER_PREFIX:
            position += 1
            continue
        if code in (SOS_CODE, EOI_CODE):
            break
        if _has_no_payload(code):
            position += 2
            continue
        length = _segment_length(data, position)
        if _is_frame_header(code):
            return _frame_size(data, position, length)
        position += 2 + length
    raise JpegError("JPEG has no frame header")
