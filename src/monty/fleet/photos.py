"""Saves the photos a worker returns to a folder the agent can read."""

import base64
import binascii
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from mcp.types import CallToolResult, ContentBlock, ImageContent, TextContent

from monty.core.config import PhotosConfig
from monty.core.jpeg import JpegError, jpeg_dimensions, strip_jpeg_metadata
from monty.core.pairing import write_private

JPEG_MIME = "image/jpeg"
MAX_LONG_SIDE = 1280
DIRECTORY_MODE = 0o700
TIMESTAMP_FORMAT = "%Y%m%dT%H%M%SZ"
SAVED_NAME = re.compile(
    r"(?P<worker>[a-z0-9-]{1,32})-(?P<stamp>\d{8}T\d{6}Z)-(?P<nonce>[0-9a-f]{8})\.jpg"
)


class PhotoError(Exception):
    pass


@dataclass(frozen=True)
class ValidPhoto:
    data: bytes
    width: int
    height: int


@dataclass(frozen=True)
class SavedPhoto:
    path: Path
    width: int
    height: int
    size: int

    def structured(self) -> dict[str, object]:
        return {
            "path": str(self.path),
            "width": self.width,
            "height": self.height,
            "bytes": self.size,
        }


def validate_photo(item: ImageContent, max_bytes: int) -> ValidPhoto:
    if item.mime_type != JPEG_MIME:
        raise PhotoError(f"photo is {item.mime_type}, not {JPEG_MIME}")
    try:
        data = base64.b64decode(item.data, validate=True)
    except (binascii.Error, ValueError) as error:
        raise PhotoError("photo is not valid base64") from error
    if len(data) > max_bytes:
        raise PhotoError(f"photo is {len(data)} bytes, over the {max_bytes} limit")
    try:
        width, height = jpeg_dimensions(data)
        stripped = strip_jpeg_metadata(data)
    except JpegError as error:
        raise PhotoError(f"photo is not a usable JPEG: {error}") from error
    if max(width, height) > MAX_LONG_SIDE:
        raise PhotoError(
            f"photo is {width}x{height}, over {MAX_LONG_SIDE} pixels on the long side"
        )
    if len(stripped) != len(data):
        raise PhotoError("photo carries metadata segments beyond APP0")
    return ValidPhoto(data, width, height)


def save_photo(
    directory: Path,
    worker: str,
    photo: ValidPhoto,
    keep: int,
    now: datetime | None = None,
) -> SavedPhoto:
    stamp = (now or datetime.now(UTC)).strftime(TIMESTAMP_FORMAT)
    name = f"{worker}-{stamp}-{secrets.token_hex(4)}.jpg"
    root = directory.resolve()
    destination = (root / name).resolve()
    if destination.parent != root or SAVED_NAME.fullmatch(name) is None:
        raise PhotoError(f"worker name {worker!r} cannot be used in a photo path")
    directory.mkdir(mode=DIRECTORY_MODE, parents=True, exist_ok=True)
    write_private(destination, photo.data)
    prune(root, keep)
    return SavedPhoto(destination, photo.width, photo.height, len(photo.data))


def prune(directory: Path, keep: int) -> None:
    saved = _saved_entries(directory)
    for entry in saved[: max(0, len(saved) - keep)]:
        entry.unlink(missing_ok=True)


def _saved_entries(directory: Path) -> list[Path]:
    matched: list[tuple[str, Path]] = []
    for entry in directory.iterdir():
        match = SAVED_NAME.fullmatch(entry.name)
        if match is None or not entry.is_file() or entry.is_symlink():
            continue
        matched.append((match["stamp"], entry))
    matched.sort(key=lambda item: (item[0], item[1].name))
    return [entry for _, entry in matched]


def store_photos(
    config: PhotosConfig, worker: str, result: CallToolResult
) -> CallToolResult:
    if not config.enabled or config.dir is None:
        return result
    if not any(isinstance(item, ImageContent) for item in result.content):
        return result
    checked = [_check(item, config.max_bytes) for item in result.content]
    refused = any(isinstance(entry, PhotoError) for entry in checked)
    content: list[ContentBlock] = []
    saved: list[SavedPhoto] = []
    directory = Path(config.dir)
    for entry in checked:
        if isinstance(entry, PhotoError):
            content.append(TextContent(text=f"photo refused: {entry}"))
            continue
        if not isinstance(entry, ValidPhoto):
            content.append(entry)
            continue
        if refused:
            content.append(
                TextContent(text="photo not saved: another photo was refused")
            )
            continue
        try:
            photo = save_photo(directory, worker, entry, config.keep)
        except (PhotoError, OSError) as error:
            refused = True
            content.append(TextContent(text=f"photo not saved: {error}"))
            continue
        saved.append(photo)
        content.append(
            TextContent(
                text=f"photo saved to {photo.path} "
                f"({photo.width}x{photo.height}, {photo.size} bytes)"
            )
        )
    return CallToolResult(
        content=content,
        structured_content=None if refused else _structured(saved),
        is_error=refused or result.is_error,
    )


def _check(
    item: ContentBlock, max_bytes: int
) -> ContentBlock | ValidPhoto | PhotoError:
    if not isinstance(item, ImageContent):
        return item
    try:
        return validate_photo(item, max_bytes)
    except PhotoError as error:
        return error


def _structured(saved: list[SavedPhoto]) -> dict[str, object] | None:
    if not saved:
        return None
    if len(saved) == 1:
        return saved[0].structured()
    return {"photos": [photo.structured() for photo in saved]}
