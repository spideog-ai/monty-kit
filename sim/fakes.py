import io
import struct
import sys
import threading
import types
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from PIL import Image, ImageDraw, ImageFont

CHIP_ID_REGISTER = 0xD0
STATUS_REGISTER = 0xF3
CALIBRATION_REGISTER = 0x88
HUMIDITY_CALIBRATION_REGISTER = 0xE1
DATA_REGISTER = 0xF7
CHIP_ID = 0x60

TEMPERATURE_OFFSET_COUNTS = 163840
TEMPERATURE_COUNTS_PER_CELSIUS = 5120
PRESSURE_FULL_SCALE = 1048576
PRESSURE_COUNTS_PER_PASCAL = 5
HUMIDITY_COUNTS_PER_PERCENT = 655.36
ADC_16_MAX = 0xFFFF
ADC_20_MAX = 0xFFFFF

T1, T2, T3 = 10240, 16384, 0
P1 = 31250
H2 = 100

ROOM_LIMITS = {
    "temperature_c": (-30.0, 85.0),
    "humidity_percent": (0.0, 100.0),
    "pressure_hpa": (300.0, 1040.0),
}
CPU_LIMITS = (0.0, 120.0)
SAMPLE_JPEG_QUALITY = 85
MAKE_TAG = 0x010F


@dataclass
class Room:
    temperature_c: float = 21.5
    humidity_percent: float = 45.0
    pressure_hpa: float = 1013.25
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def snapshot(self) -> dict[str, float]:
        with self.lock:
            return {
                "temperature_c": self.temperature_c,
                "humidity_percent": self.humidity_percent,
                "pressure_hpa": self.pressure_hpa,
            }

    def update(self, values: dict[str, float]) -> None:
        with self.lock:
            for key, value in values.items():
                setattr(self, key, value)


def calibration_block() -> list[int]:
    main = struct.pack("<HhhHhhhhhhhh", T1, T2, T3, P1, 0, 0, 0, 0, 0, 0, 0, 0)
    return [*main, 0, 0]


def humidity_calibration_block() -> list[int]:
    return [*struct.pack("<h", H2), 0, 0, 0, 0, 0]


def encode_measurement(room: dict[str, float]) -> list[int]:
    adc_t = round(
        room["temperature_c"] * TEMPERATURE_COUNTS_PER_CELSIUS
        + TEMPERATURE_OFFSET_COUNTS
    )
    adc_p = round(
        PRESSURE_FULL_SCALE - room["pressure_hpa"] * 100 * PRESSURE_COUNTS_PER_PASCAL
    )
    adc_h = round(room["humidity_percent"] * HUMIDITY_COUNTS_PER_PERCENT)
    adc_t = min(max(adc_t, 0), ADC_20_MAX)
    adc_p = min(max(adc_p, 0), ADC_20_MAX)
    adc_h = min(max(adc_h, 0), ADC_16_MAX)
    return [
        adc_p >> 12,
        (adc_p >> 4) & 0xFF,
        (adc_p & 0xF) << 4,
        adc_t >> 12,
        (adc_t >> 4) & 0xFF,
        (adc_t & 0xF) << 4,
        adc_h >> 8,
        adc_h & 0xFF,
    ]


class FakeBme280Bus:
    def __init__(self, room: Room) -> None:
        self._room = room

    def read_byte_data(self, i2c_addr: int, register: int) -> int:
        if register == CHIP_ID_REGISTER:
            return CHIP_ID
        return 0

    def read_i2c_block_data(
        self, i2c_addr: int, register: int, length: int
    ) -> list[int]:
        if register == CALIBRATION_REGISTER:
            block = calibration_block()
        elif register == HUMIDITY_CALIBRATION_REGISTER:
            block = humidity_calibration_block()
        elif register == DATA_REGISTER:
            block = encode_measurement(self._room.snapshot())
        else:
            block = [0] * length
        return block[:length]

    def write_byte_data(self, i2c_addr: int, register: int, value: int) -> None:
        return None


def install_fake_smbus(room: Room) -> None:
    import smbus2

    def open_fake_bus(bus_number: int) -> FakeBme280Bus:
        return FakeBme280Bus(room)

    smbus2.SMBus = open_fake_bus  # pyright: ignore[reportAttributeAccessIssue]


def render_photo(worker: str, size: tuple[int, int], moment: datetime) -> bytes:
    width, height = size
    image = Image.new("RGB", size)
    draw = ImageDraw.Draw(image)
    for row in range(height):
        shade = 30 + 70 * row // height
        draw.line([(0, row), (width, row)], fill=(shade, shade + 10, shade + 40))
    draw.rectangle(
        [4, 4, width - 5, height - 5],
        outline=(255, 190, 40),
        width=max(2, width // 160),
    )
    headline = ImageFont.load_default(size=max(12, width // 7))
    detail = ImageFont.load_default(size=max(10, width // 24))
    lines = (
        ("SIMULATED", headline, (255, 190, 40), height * 0.38),
        (f"{worker} camera", detail, (235, 240, 250), height * 0.62),
        (
            moment.strftime("%Y-%m-%d %H:%M:%S UTC"),
            detail,
            (235, 240, 250),
            height * 0.74,
        ),
    )
    for text, font, colour, centre_y in lines:
        draw.text((width / 2, centre_y), text, font=font, fill=colour, anchor="mm")
    exif = Image.Exif()
    exif[MAKE_TAG] = "monty-sim camera"
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=SAMPLE_JPEG_QUALITY, exif=exif)
    return buffer.getvalue()


def fake_picamera2_module(worker: str) -> types.ModuleType:
    class Picamera2:
        def __init__(self) -> None:
            self._size = (640, 480)

        def create_still_configuration(self, main: dict[str, Any]) -> dict[str, Any]:
            return {"main": main}

        def configure(self, configuration: dict[str, Any]) -> None:
            self._size = tuple(configuration["main"]["size"])

        def start(self) -> None:
            return None

        def capture_file(self, output: io.BytesIO, format: str) -> None:
            output.write(render_photo(worker, self._size, datetime.now(UTC)))

        def close(self) -> None:
            return None

    module = types.ModuleType("picamera2")
    module.Picamera2 = Picamera2  # pyright: ignore[reportAttributeAccessIssue]
    return module


def install_fake_camera(worker: str) -> None:
    sys.modules["picamera2"] = fake_picamera2_module(worker)
