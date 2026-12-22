import base64
import io
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest
from mcp.types import CallToolResult, ImageContent, TextContent
from PIL import Image

from monty.core.config import ConfigError, PhotosConfig, load_config
from monty.core.jpeg import jpeg_dimensions
from monty.fleet.photos import (
    PhotoError,
    ValidPhoto,
    prune,
    save_photo,
    store_photos,
    validate_photo,
)

MAX_BYTES = 1_000_000


def jpeg(
    width: int = 32, height: int = 16, exif: bool = False, comment: bool = False
) -> bytes:
    buffer = io.BytesIO()
    options: dict[str, object] = {}
    if exif:
        tags = Image.Exif()
        tags[0x010F] = "Make"
        options["exif"] = tags
    if comment:
        options["comment"] = b"note"
    Image.new("RGB", (width, height), (10, 200, 30)).save(
        buffer, format="JPEG", **options
    )
    return buffer.getvalue()


def image_item(data: bytes, mime: str = "image/jpeg") -> ImageContent:
    return ImageContent(data=base64.b64encode(data).decode(), mime_type=mime)


def result_with(*items: ImageContent | TextContent) -> CallToolResult:
    return CallToolResult(content=list(items))


def enabled(directory: Path, keep: int = 50) -> PhotosConfig:
    return PhotosConfig(
        enabled=True, dir=str(directory), keep=keep, max_bytes=MAX_BYTES
    )


def listing(directory: Path) -> list[str]:
    if not directory.exists():
        return []
    return sorted(entry.name for entry in directory.iterdir())


def test_jpeg_dimensions_reads_width_and_height() -> None:
    assert jpeg_dimensions(jpeg(40, 24)) == (40, 24)


def test_a_valid_photo_is_saved_exactly_with_private_modes(tmp_path: Path) -> None:
    directory = tmp_path / "photos"
    data = jpeg(64, 32)
    outcome = store_photos(
        enabled(directory), "worker-a", result_with(image_item(data))
    )
    assert outcome.is_error is False
    assert isinstance(outcome.structured_content, dict)
    path = Path(str(outcome.structured_content["path"]))
    assert outcome.structured_content["width"] == 64
    assert outcome.structured_content["height"] == 32
    assert outcome.structured_content["bytes"] == len(data)
    assert path.parent == directory.resolve()
    assert path.read_bytes() == data
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert not any(isinstance(item, ImageContent) for item in outcome.content)
    first = outcome.content[0]
    assert isinstance(first, TextContent)
    assert str(path) in first.text


def refusal_cases() -> list[tuple[str, ImageContent]]:
    good = jpeg()
    return [
        ("not-jpeg-mime", image_item(good, "image/png")),
        ("bad-base64", ImageContent(data="@@not base64@@", mime_type="image/jpeg")),
        ("over-max-bytes", image_item(good + b"\x00" * MAX_BYTES)),
        ("no-soi", image_item(b"\x00\x01" + good[2:])),
        ("no-sof", image_item(b"\xff\xd8\xff\xd9")),
        ("long-side-1281", image_item(jpeg(1281, 8))),
        ("long-side-1281-tall", image_item(jpeg(8, 1281))),
        ("app1-exif", image_item(jpeg(exif=True))),
        ("com-segment", image_item(jpeg(comment=True))),
    ]


REFUSALS = refusal_cases()


@pytest.mark.parametrize(
    "item",
    [item for _, item in REFUSALS],
    ids=[name for name, _ in REFUSALS],
)
def test_refusals_write_nothing(tmp_path: Path, item: ImageContent) -> None:
    directory = tmp_path / "photos"
    outcome = store_photos(enabled(directory), "worker-a", result_with(item))
    assert outcome.is_error is True
    assert not any(isinstance(entry, ImageContent) for entry in outcome.content)
    assert outcome.structured_content is None
    assert listing(directory) == []
    assert not directory.exists()


def test_a_refused_photo_stops_a_valid_sibling_from_being_written(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "photos"
    outcome = store_photos(
        enabled(directory),
        "worker-a",
        result_with(image_item(jpeg()), image_item(b"junk")),
    )
    assert outcome.is_error is True
    assert listing(directory) == []


def test_exactly_max_bytes_is_accepted() -> None:
    data = jpeg()
    assert validate_photo(image_item(data), len(data)).data == data
    with pytest.raises(PhotoError):
        validate_photo(image_item(data), len(data) - 1)


def test_long_side_1280_is_accepted() -> None:
    assert validate_photo(image_item(jpeg(1280, 8)), MAX_BYTES).width == 1280


@pytest.mark.parametrize("worker", ["../escape", "a/b", "..", "UPPER", ""])
def test_worker_names_that_escape_the_directory_are_refused(
    tmp_path: Path, worker: str
) -> None:
    directory = tmp_path / "photos"
    photo = ValidPhoto(jpeg(), 32, 16)
    with pytest.raises(PhotoError):
        save_photo(directory, worker, photo, keep=5)
    assert listing(tmp_path) == []


def test_prune_keeps_the_newest_of_our_pattern_and_leaves_others(
    tmp_path: Path,
) -> None:
    names = [f"worker-a-2026010{day}T000000Z-0000000{day}.jpg" for day in range(1, 8)]
    for name in names:
        (tmp_path / name).write_bytes(b"x")
    unrelated = [
        "holiday.jpg",
        "notes.txt",
        "worker-a-2026.jpg",
        "worker-a-20260101T000000Z-0000000g.jpg",
    ]
    for name in unrelated:
        (tmp_path / name).write_bytes(b"x")
    prune(tmp_path, 3)
    assert listing(tmp_path) == sorted(names[-3:] + unrelated)


def test_saving_prunes_to_keep(tmp_path: Path) -> None:
    directory = tmp_path / "photos"
    config = enabled(directory, keep=2)
    for _ in range(4):
        store_photos(config, "worker-a", result_with(image_item(jpeg())))
    saved = [name for name in listing(directory) if name.endswith(".jpg")]
    assert len(saved) == 2


def test_save_orders_by_timestamp_then_prunes_oldest(tmp_path: Path) -> None:
    photo = ValidPhoto(jpeg(), 32, 16)
    first = save_photo(tmp_path, "worker-a", photo, 2, datetime(2026, 1, 1, tzinfo=UTC))
    second = save_photo(
        tmp_path, "worker-a", photo, 2, datetime(2026, 1, 2, tzinfo=UTC)
    )
    third = save_photo(tmp_path, "worker-a", photo, 2, datetime(2026, 1, 3, tzinfo=UTC))
    assert not first.path.exists()
    assert second.path.exists()
    assert third.path.exists()


def test_disabled_passes_the_result_through_unchanged(tmp_path: Path) -> None:
    original = result_with(image_item(jpeg(1281, 8), "image/png"))
    config = PhotosConfig(enabled=False, dir=str(tmp_path / "photos"))
    assert store_photos(config, "worker-a", original) is original
    assert listing(tmp_path) == []


def test_results_without_images_pass_through(tmp_path: Path) -> None:
    original = result_with(TextContent(text="hello"))
    assert store_photos(enabled(tmp_path / "p"), "worker-a", original) is original


def load_photos(tmp_path: Path, body: str) -> PhotosConfig:
    path = tmp_path / "monty.toml"
    path.write_text(f"[fleet.photos]\n{body}\n")
    return load_config(path).fleet.photos


def test_photos_default_to_disabled() -> None:
    assert PhotosConfig() == PhotosConfig(
        enabled=False, dir=None, keep=50, max_bytes=4194304
    )


def test_photos_parse_at_the_edges(tmp_path: Path) -> None:
    low = load_photos(
        tmp_path, 'enabled = true\ndir = "/srv/p"\nkeep = 1\nmax_bytes = 65536'
    )
    high = load_photos(tmp_path, 'dir = "/srv/p"\nkeep = 1000\nmax_bytes = 16777216')
    assert low == PhotosConfig(True, "/srv/p", 1, 65536)
    assert high == PhotosConfig(False, "/srv/p", 1000, 16777216)


@pytest.mark.parametrize(
    "body",
    [
        "enabled = true",
        'enabled = true\ndir = "relative/p"',
        'dir = "relative/p"',
        'enabled = "yes"',
        'dir = "/p"\nkeep = 0',
        'dir = "/p"\nkeep = 1001',
        'dir = "/p"\nkeep = true',
        'dir = "/p"\nmax_bytes = 65535',
        'dir = "/p"\nmax_bytes = 16777217',
        'dir = "/p"\nfps = 3',
    ],
)
def test_bad_photo_settings_are_refused(tmp_path: Path, body: str) -> None:
    with pytest.raises(ConfigError):
        load_photos(tmp_path, body)
