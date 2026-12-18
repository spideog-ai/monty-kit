"""Configuration loading for monty services."""

import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

DEFAULT_MAX_ON_SECONDS = 60
MAX_ON_SECONDS_CEILING = 3600
FIRST_PIN = 0
LAST_PIN = 27
DEFAULT_I2C_BUS = 1
DEFAULT_BME280_ADDRESS = 0x76
BME280_ADDRESSES = (0x76, 0x77)
DEFAULT_CAMERA_WIDTH = 1280
DEFAULT_CAMERA_HEIGHT = 720
MAX_CAMERA_DIMENSION = 8192


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class OutputPin:
    pin: int
    name: str
    max_on_seconds: float


@dataclass(frozen=True)
class InputPin:
    pin: int
    name: str
    pull_up: bool


@dataclass(frozen=True)
class Bme280Config:
    bus: int = DEFAULT_I2C_BUS
    address: int = DEFAULT_BME280_ADDRESS


@dataclass(frozen=True)
class CameraConfig:
    width: int = DEFAULT_CAMERA_WIDTH
    height: int = DEFAULT_CAMERA_HEIGHT


@dataclass(frozen=True)
class HwConfig:
    outputs: tuple[OutputPin, ...] = ()
    inputs: tuple[InputPin, ...] = ()
    bme280: Bme280Config | None = None
    camera: CameraConfig | None = None


@dataclass(frozen=True)
class MontyConfig:
    hw: HwConfig = HwConfig()


def load_config(path: str | Path) -> MontyConfig:
    location = Path(path)
    try:
        text = location.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"cannot read config {location}: {error}") from error
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"invalid TOML in {location}: {error}") from error
    return _parse_root(document)


def _parse_root(document: Mapping[str, Any]) -> MontyConfig:
    _reject_unknown(document, {"hw"}, "config")
    if "hw" not in document:
        return MontyConfig()
    return MontyConfig(hw=_parse_hw(_table(document["hw"], "hw")))


def _parse_hw(table: Mapping[str, Any]) -> HwConfig:
    _reject_unknown(table, {"outputs", "inputs", "bme280", "camera"}, "hw")
    outputs = tuple(
        _parse_output(pin, entry)
        for pin, entry in _pin_entries(table.get("outputs", {}), "hw.outputs")
    )
    inputs = tuple(
        _parse_input(pin, entry)
        for pin, entry in _pin_entries(table.get("inputs", {}), "hw.inputs")
    )
    _check_unique(outputs, inputs)
    bme280 = (
        _parse_bme280(_table(table["bme280"], "hw.bme280"))
        if "bme280" in table
        else None
    )
    camera = (
        _parse_camera(_table(table["camera"], "hw.camera"))
        if "camera" in table
        else None
    )
    return HwConfig(outputs=outputs, inputs=inputs, bme280=bme280, camera=camera)


def _pin_entries(value: Any, where: str) -> list[tuple[int, Mapping[str, Any]]]:
    table = _table(value, where)
    return [
        (_parse_pin(key), _table(entry, f"{where}.{key}"))
        for key, entry in table.items()
    ]


def _parse_pin(key: str) -> int:
    canonical = key.isascii() and key.isdecimal() and str(int(key)) == key
    if not canonical or not FIRST_PIN <= int(key) <= LAST_PIN:
        raise ConfigError(
            f"pin {key} is not a BCM pin number ({FIRST_PIN} to {LAST_PIN})"
        )
    return int(key)


def _parse_output(pin: int, entry: Mapping[str, Any]) -> OutputPin:
    where = f"hw.outputs.{pin}"
    _reject_unknown(entry, {"name", "max_on_seconds"}, where)
    return OutputPin(
        pin=pin,
        name=_parse_name(entry, where),
        max_on_seconds=_parse_max_on_seconds(entry, where),
    )


def _parse_input(pin: int, entry: Mapping[str, Any]) -> InputPin:
    where = f"hw.inputs.{pin}"
    _reject_unknown(entry, {"name", "pull_up"}, where)
    pull_up = entry.get("pull_up", False)
    if not isinstance(pull_up, bool):
        raise ConfigError(f"{where}.pull_up must be true or false")
    return InputPin(pin=pin, name=_parse_name(entry, where), pull_up=pull_up)


def _parse_bme280(entry: Mapping[str, Any]) -> Bme280Config:
    where = "hw.bme280"
    _reject_unknown(entry, {"bus", "address"}, where)
    bus = entry.get("bus", DEFAULT_I2C_BUS)
    if isinstance(bus, bool) or not isinstance(bus, int) or bus < 0:
        raise ConfigError(f"{where}.bus must be a non-negative integer")
    address = entry.get("address", DEFAULT_BME280_ADDRESS)
    if isinstance(address, bool) or not isinstance(address, int):
        raise ConfigError(f"{where}.address must be an integer")
    if address not in BME280_ADDRESSES:
        allowed = " or ".join(f"{value:#04x}" for value in BME280_ADDRESSES)
        raise ConfigError(f"{where}.address must be {allowed}")
    return Bme280Config(bus=bus, address=address)


def _parse_camera(entry: Mapping[str, Any]) -> CameraConfig:
    where = "hw.camera"
    _reject_unknown(entry, {"width", "height"}, where)
    return CameraConfig(
        width=_parse_dimension(entry, "width", DEFAULT_CAMERA_WIDTH, where),
        height=_parse_dimension(entry, "height", DEFAULT_CAMERA_HEIGHT, where),
    )


def _parse_dimension(
    entry: Mapping[str, Any], key: str, default: int, where: str
) -> int:
    value = entry.get(key, default)
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 < value <= MAX_CAMERA_DIMENSION
    ):
        raise ConfigError(
            f"{where}.{key} must be an integer from 1 to {MAX_CAMERA_DIMENSION}"
        )
    return value


def _parse_name(entry: Mapping[str, Any], where: str) -> str:
    name = entry.get("name")
    if not isinstance(name, str) or not name:
        raise ConfigError(f"{where}.name must be a non-empty string")
    return name


def _parse_max_on_seconds(entry: Mapping[str, Any], where: str) -> float:
    value = entry.get("max_on_seconds", DEFAULT_MAX_ON_SECONDS)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ConfigError(f"{where}.max_on_seconds must be a number")
    if not math.isfinite(value) or not 0 < value <= MAX_ON_SECONDS_CEILING:
        raise ConfigError(
            f"{where}.max_on_seconds must be above 0 and at most "
            f"{MAX_ON_SECONDS_CEILING}"
        )
    return float(value)


def _check_unique(outputs: tuple[OutputPin, ...], inputs: tuple[InputPin, ...]) -> None:
    output_pins = {output.pin for output in outputs}
    for input_pin in inputs:
        if input_pin.pin in output_pins:
            raise ConfigError(
                f"pin {input_pin.pin} cannot be both an input and an output"
            )
    seen: set[str] = set()
    for named in (*outputs, *inputs):
        if named.name in seen:
            raise ConfigError(f"name {named.name!r} is used more than once")
        seen.add(named.name)


def _table(value: Any, where: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a table")
    return cast("dict[str, Any]", value)


def _reject_unknown(table: Mapping[str, Any], allowed: set[str], where: str) -> None:
    for key in table:
        if key not in allowed:
            raise ConfigError(f"unknown key {key!r} in {where}")
