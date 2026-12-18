import io
import re
import struct

import pytest
from PIL import Image

from monty.hw.camera import JpegError, strip_jpeg_metadata

SOI = b"\xff\xd8"
EOI = b"\xff\xd9"
ICC_PROFILE = b"\x00" * 128 + b"fake-icc-profile"
GPS_IFD_POINTER = 0x8825
MAKE_TAG = 0x010F


def gradient_image() -> Image.Image:
    image = Image.new("RGB", (48, 32))
    image.putdata(
        [
            (x * 5 % 256, y * 7 % 256, (x + y) * 3 % 256)
            for y in range(32)
            for x in range(48)
        ]
    )
    return image


def tagged_jpeg(progressive: bool = False, restart_blocks: int = 0) -> bytes:
    exif = Image.Exif()
    exif[MAKE_TAG] = "SecretMake"
    exif.get_ifd(GPS_IFD_POINTER)[2] = (12.0, 34.0, 56.0)
    exif.get_ifd(GPS_IFD_POINTER)[1] = "N"
    buffer = io.BytesIO()
    gradient_image().save(
        buffer,
        format="JPEG",
        exif=exif,
        comment=b"secret comment",
        icc_profile=ICC_PROFILE,
        progressive=progressive,
        **({"restart_marker_blocks": restart_blocks} if restart_blocks else {}),
        quality=90,
    )
    return buffer.getvalue()


def marker_codes(data: bytes) -> list[int]:
    codes: list[int] = []
    position = 2
    while position < len(data):
        assert data[position] == 0xFF
        code = data[position + 1]
        codes.append(code)
        if code == 0xD9:
            break
        (length,) = struct.unpack(">H", data[position + 2 : position + 4])
        position += 2 + length
        if code == 0xDA:
            while not (
                data[position] == 0xFF
                and data[position + 1] not in (0x00, *range(0xD0, 0xD8))
            ):
                position += 1
    return codes


def test_fixture_really_carries_metadata() -> None:
    data = tagged_jpeg()
    codes = marker_codes(data)
    assert 0xE1 in codes
    assert 0xFE in codes
    assert any(code == 0xE2 for code in codes)
    with Image.open(io.BytesIO(data)) as image:
        assert image.getexif()[MAKE_TAG] == "SecretMake"
        assert image.getexif().get_ifd(GPS_IFD_POINTER)
        assert image.info["comment"] == b"secret comment"
        assert image.info["icc_profile"] == ICC_PROFILE


@pytest.mark.parametrize("progressive", [False, True])
def test_stripped_image_has_no_exif_comment_or_icc(progressive: bool) -> None:
    stripped = strip_jpeg_metadata(tagged_jpeg(progressive))
    with Image.open(io.BytesIO(stripped)) as image:
        assert len(image.getexif()) == 0
        assert not image.getexif().get_ifd(GPS_IFD_POINTER)
        assert "comment" not in image.info
        assert "icc_profile" not in image.info
        assert "exif" not in image.info
        assert "xmp" not in image.info


@pytest.mark.parametrize("progressive", [False, True])
def test_stripped_image_has_no_dropped_markers(progressive: bool) -> None:
    codes = marker_codes(strip_jpeg_metadata(tagged_jpeg(progressive)))
    assert not [code for code in codes if 0xE1 <= code <= 0xEF or code == 0xFE]
    assert 0xE0 in codes


@pytest.mark.parametrize("progressive", [False, True])
def test_stripped_image_decodes_to_same_pixels(progressive: bool) -> None:
    original = tagged_jpeg(progressive)
    stripped = strip_jpeg_metadata(original)
    with (
        Image.open(io.BytesIO(original)) as before,
        Image.open(io.BytesIO(stripped)) as after,
    ):
        assert after.size == before.size == (48, 32)
        assert after.mode == before.mode
        assert after.tobytes() == before.tobytes()


def test_stripped_output_starts_with_soi_and_ends_with_eoi() -> None:
    stripped = strip_jpeg_metadata(tagged_jpeg())
    assert stripped.startswith(SOI)
    assert stripped.endswith(EOI)


def test_stripped_output_keeps_required_segments() -> None:
    codes = marker_codes(strip_jpeg_metadata(tagged_jpeg()))
    assert codes.count(0xDB) >= 1
    assert 0xC0 in codes or 0xC2 in codes
    assert 0xC4 in codes
    assert 0xDA in codes
    assert codes[-1] == 0xD9


def test_clean_jpeg_is_unchanged_apart_from_dropped_segments() -> None:
    buffer = io.BytesIO()
    gradient_image().save(buffer, format="JPEG")
    clean = buffer.getvalue()
    assert strip_jpeg_metadata(clean) == clean


def test_stripping_is_idempotent() -> None:
    once = strip_jpeg_metadata(tagged_jpeg())
    assert strip_jpeg_metadata(once) == once


def test_bytes_after_eoi_are_dropped() -> None:
    stripped = strip_jpeg_metadata(tagged_jpeg() + b"trailing-gps-blob")
    assert stripped.endswith(EOI)
    assert b"trailing-gps-blob" not in stripped


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\xff",
        b"not a jpeg at all",
        b"\x89PNG\r\n\x1a\n" + b"\x00" * 32,
        b"\xd8\xff" + b"\x00" * 8,
    ],
)
def test_non_jpeg_input_is_rejected(data: bytes) -> None:
    with pytest.raises(JpegError, match="not a JPEG"):
        strip_jpeg_metadata(data)


def test_jpeg_error_is_a_value_error() -> None:
    assert issubclass(JpegError, ValueError)


def test_input_without_any_segment_after_soi_is_truncated() -> None:
    with pytest.raises(JpegError, match="truncated"):
        strip_jpeg_metadata(SOI)


def test_every_truncation_point_is_rejected() -> None:
    original = tagged_jpeg()
    for cut in range(2, len(original) - 2):
        with pytest.raises(JpegError):
            strip_jpeg_metadata(original[:cut])


def test_missing_eoi_is_rejected() -> None:
    with pytest.raises(JpegError, match="truncated"):
        strip_jpeg_metadata(tagged_jpeg()[:-2])


def test_segment_length_beyond_input_is_rejected() -> None:
    with pytest.raises(JpegError, match="truncated"):
        strip_jpeg_metadata(SOI + b"\xff\xe1\xff\xff" + b"abc")


def test_segment_length_below_minimum_is_rejected() -> None:
    with pytest.raises(JpegError, match="invalid"):
        strip_jpeg_metadata(SOI + b"\xff\xe1\x00\x01" + EOI)


def test_stray_byte_between_segments_is_rejected() -> None:
    with pytest.raises(JpegError, match="invalid"):
        strip_jpeg_metadata(SOI + b"\x00\x00" + EOI)


def restart_marker_count(data: bytes) -> int:
    return len(re.findall(b"\xff[\xd0-\xd7]", data))


def test_restart_markers_are_preserved() -> None:
    original = tagged_jpeg(restart_blocks=1)
    stripped = strip_jpeg_metadata(original)
    assert restart_marker_count(original) > 0
    assert restart_marker_count(stripped) == restart_marker_count(original)
    with (
        Image.open(io.BytesIO(original)) as before,
        Image.open(io.BytesIO(stripped)) as after,
    ):
        assert len(after.getexif()) == 0
        assert "comment" not in after.info
        assert after.tobytes() == before.tobytes()


def test_fill_bytes_are_skipped() -> None:
    original = tagged_jpeg()
    padded = original.replace(b"\xff\xdb", b"\xff\xff\xff\xdb", 1)
    padded = padded[:-2] + b"\xff\xff" + EOI
    assert len(padded) > len(original) + 2
    stripped = strip_jpeg_metadata(padded)
    with (
        Image.open(io.BytesIO(stripped)) as after,
        Image.open(io.BytesIO(original)) as before,
    ):
        assert len(after.getexif()) == 0
        assert "comment" not in after.info
        assert after.tobytes() == before.tobytes()
    assert 0xFE not in marker_codes(stripped)
    assert stripped.endswith(EOI)
