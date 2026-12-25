"""Configuration loading for monty services."""

import ipaddress
import math
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal, cast, get_args
from urllib.parse import urlsplit

DEFAULT_MAX_ON_SECONDS = 60
MAX_ON_SECONDS_CEILING = 3600
FIRST_PIN = 0
LAST_PIN = 27
DEFAULT_I2C_BUS = 1
DEFAULT_BME280_ADDRESS = 0x76
BME280_ADDRESSES = (0x76, 0x77)
DEFAULT_CAMERA_WIDTH = 1280
DEFAULT_CAMERA_HEIGHT = 720
MIN_CAMERA_DIMENSION = 64
MAX_CAMERA_DIMENSION = 1280
DEFAULT_SERVER_HOST = "0.0.0.0"
DEFAULT_SERVER_PORT = 8765
DEFAULT_FLEET_PORT = 8767
DEFAULT_UNPAIRED_FILE = "/var/lib/monty/unpaired"
DEFAULT_HUB_FP_FILE = "/var/lib/monty/hub_fp"
DEFAULT_PAIRING_DIR = "/var/lib/monty/pairing"
DEFAULT_REGISTRY_FILE = "/var/lib/monty/fleet/workers.json"
MAX_PORT = 65535
DEFAULT_MCP_HOST = "127.0.0.1"
DEFAULT_MCP_PORT = 8766
DEFAULT_HEARTBEAT_SECONDS = 15.0
DEFAULT_OFFLINE_AFTER_SECONDS = 60.0
DEFAULT_CALL_TIMEOUT_SECONDS = 30.0
OFFLINE_REPORT_LIMIT_SECONDS = 120.0
DEFAULT_DEBOUNCE_MS = 50
MAX_DEBOUNCE_MS = 5000
DEFAULT_HOOKS_URL = "http://127.0.0.1:18789/hooks/agent"
DEFAULT_EVENT_MIN_INTERVAL_SECONDS = 5.0
MAX_EVENT_MIN_INTERVAL_SECONDS = 3600.0
DEFAULT_HOT_CELSIUS = 80.0
HOT_CELSIUS_RANGE = (50.0, 100.0)
DEFAULT_COOL_MARGIN_CELSIUS = 5.0
COOL_MARGIN_CELSIUS_RANGE = (1.0, 20.0)
EVENT_PIN_PATTERN = re.compile(r"[a-z0-9_-]{1,32}")
DEFAULT_PHOTOS_KEEP = 50
PHOTOS_KEEP_RANGE = (1, 1000)
DEFAULT_PHOTOS_MAX_BYTES = 4 * 1024 * 1024
PHOTOS_MAX_BYTES_RANGE = (64 * 1024, 16 * 1024 * 1024)
WatchMode = Literal["rising", "falling", "both"]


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
    watch: WatchMode | None = None
    debounce_ms: int = DEFAULT_DEBOUNCE_MS


@dataclass(frozen=True)
class Bme280Config:
    bus: int = DEFAULT_I2C_BUS
    address: int = DEFAULT_BME280_ADDRESS


@dataclass(frozen=True)
class CameraConfig:
    width: int = DEFAULT_CAMERA_WIDTH
    height: int = DEFAULT_CAMERA_HEIGHT


@dataclass(frozen=True)
class ServerConfig:
    host: str = DEFAULT_SERVER_HOST
    port: int = DEFAULT_SERVER_PORT
    cert_file: str | None = None
    key_file: str | None = None
    token_file: str | None = None
    hub_fp_file: str = DEFAULT_HUB_FP_FILE
    unpaired_file: str = DEFAULT_UNPAIRED_FILE


@dataclass(frozen=True)
class HooksConfig:
    url: str = DEFAULT_HOOKS_URL
    token_file: str | None = None
    channel: str | None = None
    to: str | None = None
    event_min_interval_seconds: float = DEFAULT_EVENT_MIN_INTERVAL_SECONDS
    enabled: bool = False


@dataclass(frozen=True)
class AlertsConfig:
    hot_celsius: float = DEFAULT_HOT_CELSIUS
    cool_margin_celsius: float = DEFAULT_COOL_MARGIN_CELSIUS


@dataclass(frozen=True)
class PhotosConfig:
    enabled: bool = False
    dir: str | None = None
    keep: int = DEFAULT_PHOTOS_KEEP
    max_bytes: int = DEFAULT_PHOTOS_MAX_BYTES


@dataclass(frozen=True)
class FleetConfig:
    host: str = DEFAULT_SERVER_HOST
    port: int = DEFAULT_FLEET_PORT
    cert_file: str | None = None
    key_file: str | None = None
    pairing_dir: str = DEFAULT_PAIRING_DIR
    registry_file: str = DEFAULT_REGISTRY_FILE
    mcp_host: str = DEFAULT_MCP_HOST
    mcp_port: int = DEFAULT_MCP_PORT
    mcp_token_file: str | None = None
    heartbeat_seconds: float = DEFAULT_HEARTBEAT_SECONDS
    offline_after_seconds: float = DEFAULT_OFFLINE_AFTER_SECONDS
    call_timeout_seconds: float = DEFAULT_CALL_TIMEOUT_SECONDS
    hooks: HooksConfig = HooksConfig()
    alerts: AlertsConfig = AlertsConfig()
    photos: PhotosConfig = PhotosConfig()


@dataclass(frozen=True)
class HwConfig:
    outputs: tuple[OutputPin, ...] = ()
    inputs: tuple[InputPin, ...] = ()
    bme280: Bme280Config | None = None
    camera: CameraConfig | None = None
    server: ServerConfig = ServerConfig()


@dataclass(frozen=True)
class MontyConfig:
    hw: HwConfig = HwConfig()
    fleet: FleetConfig = FleetConfig()


def load_config(path: str | Path) -> MontyConfig:
    location = Path(path)
    try:
        text = location.read_text(encoding="utf-8")
    except PermissionError as error:
        raise ConfigError(
            f"cannot read config {location}: run with sudo: token files are 0600 monty"
        ) from error
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"cannot read config {location}: {error}") from error
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"invalid TOML in {location}: {error}") from error
    return _parse_root(document)


def _parse_root(document: Mapping[str, Any]) -> MontyConfig:
    _reject_unknown(document, {"hw", "fleet"}, "config")
    hw = _parse_hw(_table(document["hw"], "hw")) if "hw" in document else HwConfig()
    fleet = (
        _parse_fleet(_table(document["fleet"], "fleet"))
        if "fleet" in document
        else FleetConfig()
    )
    return MontyConfig(hw=hw, fleet=fleet)


def _parse_hw(table: Mapping[str, Any]) -> HwConfig:
    _reject_unknown(table, {"outputs", "inputs", "bme280", "camera", "server"}, "hw")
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
    server = (
        _parse_server(_table(table["server"], "hw.server"))
        if "server" in table
        else ServerConfig()
    )
    return HwConfig(
        outputs=outputs, inputs=inputs, bme280=bme280, camera=camera, server=server
    )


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
    _reject_unknown(entry, {"name", "pull_up", "watch", "debounce_ms"}, where)
    pull_up = entry.get("pull_up", False)
    if not isinstance(pull_up, bool):
        raise ConfigError(f"{where}.pull_up must be true or false")
    name = _parse_name(entry, where)
    watch = _parse_watch(entry, where)
    if watch is not None and EVENT_PIN_PATTERN.fullmatch(name) is None:
        raise ConfigError(
            f"{where}.name must match {EVENT_PIN_PATTERN.pattern} to be watched"
        )
    return InputPin(
        pin=pin,
        name=name,
        pull_up=pull_up,
        watch=watch,
        debounce_ms=_parse_debounce(entry, where),
    )


def _parse_watch(entry: Mapping[str, Any], where: str) -> WatchMode | None:
    if "watch" not in entry:
        return None
    value = entry["watch"]
    modes = get_args(WatchMode)
    if value not in modes:
        raise ConfigError(f"{where}.watch must be one of {', '.join(modes)}")
    return cast("WatchMode", value)


def _parse_debounce(entry: Mapping[str, Any], where: str) -> int:
    value = entry.get("debounce_ms", DEFAULT_DEBOUNCE_MS)
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value <= MAX_DEBOUNCE_MS
    ):
        raise ConfigError(
            f"{where}.debounce_ms must be an integer from 0 to {MAX_DEBOUNCE_MS}"
        )
    return value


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


def _parse_server(entry: Mapping[str, Any]) -> ServerConfig:
    where = "hw.server"
    _reject_unknown(
        entry,
        {
            "host",
            "port",
            "cert_file",
            "key_file",
            "token_file",
            "hub_fp_file",
            "unpaired_file",
        },
        where,
    )
    return ServerConfig(
        host=_optional_text(entry, "host", where) or DEFAULT_SERVER_HOST,
        port=_parse_port(entry, DEFAULT_SERVER_PORT, where),
        cert_file=_optional_text(entry, "cert_file", where),
        key_file=_optional_text(entry, "key_file", where),
        token_file=_optional_text(entry, "token_file", where),
        hub_fp_file=_optional_text(entry, "hub_fp_file", where) or DEFAULT_HUB_FP_FILE,
        unpaired_file=_optional_text(entry, "unpaired_file", where)
        or DEFAULT_UNPAIRED_FILE,
    )


def _parse_fleet(entry: Mapping[str, Any]) -> FleetConfig:
    where = "fleet"
    _reject_unknown(
        entry,
        {
            "host",
            "port",
            "cert_file",
            "key_file",
            "pairing_dir",
            "registry_file",
            "mcp_host",
            "mcp_port",
            "mcp_token_file",
            "heartbeat_seconds",
            "offline_after_seconds",
            "call_timeout_seconds",
            "hooks",
            "alerts",
            "photos",
        },
        where,
    )
    heartbeat = _parse_seconds(
        entry, "heartbeat_seconds", DEFAULT_HEARTBEAT_SECONDS, where
    )
    offline_after = _parse_seconds(
        entry, "offline_after_seconds", DEFAULT_OFFLINE_AFTER_SECONDS, where
    )
    if heartbeat + offline_after > OFFLINE_REPORT_LIMIT_SECONDS:
        raise ConfigError(
            f"{where}.offline_after_seconds plus {where}.heartbeat_seconds "
            f"must be at most {OFFLINE_REPORT_LIMIT_SECONDS:g}"
        )
    call_timeout = _parse_seconds(
        entry, "call_timeout_seconds", DEFAULT_CALL_TIMEOUT_SECONDS, where
    )
    if heartbeat + call_timeout >= offline_after:
        raise ConfigError(
            f"{where}.heartbeat_seconds plus {where}.call_timeout_seconds "
            f"must be below {where}.offline_after_seconds"
        )
    return FleetConfig(
        host=_optional_text(entry, "host", where) or DEFAULT_SERVER_HOST,
        port=_parse_port(entry, DEFAULT_FLEET_PORT, where),
        cert_file=_optional_text(entry, "cert_file", where),
        key_file=_optional_text(entry, "key_file", where),
        pairing_dir=_optional_text(entry, "pairing_dir", where) or DEFAULT_PAIRING_DIR,
        registry_file=_optional_text(entry, "registry_file", where)
        or DEFAULT_REGISTRY_FILE,
        mcp_host=_parse_loopback_host(entry, where),
        mcp_port=_parse_port(entry, DEFAULT_MCP_PORT, where, key="mcp_port"),
        mcp_token_file=_optional_text(entry, "mcp_token_file", where),
        heartbeat_seconds=heartbeat,
        offline_after_seconds=offline_after,
        call_timeout_seconds=call_timeout,
        hooks=(
            _parse_hooks(_table(entry["hooks"], f"{where}.hooks"))
            if "hooks" in entry
            else HooksConfig()
        ),
        alerts=(
            _parse_alerts(_table(entry["alerts"], f"{where}.alerts"))
            if "alerts" in entry
            else AlertsConfig()
        ),
        photos=(
            _parse_photos(_table(entry["photos"], f"{where}.photos"))
            if "photos" in entry
            else PhotosConfig()
        ),
    )


def _parse_photos(entry: Mapping[str, Any]) -> PhotosConfig:
    where = "fleet.photos"
    _reject_unknown(entry, {"enabled", "dir", "keep", "max_bytes"}, where)
    enabled = entry.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError(f"{where}.enabled must be true or false")
    directory = _optional_text(entry, "dir", where)
    if directory is not None and not PurePosixPath(directory).is_absolute():
        raise ConfigError(f"{where}.dir must be an absolute path")
    if enabled and directory is None:
        raise ConfigError(f"{where}.dir is required when {where}.enabled is true")
    return PhotosConfig(
        enabled=enabled,
        dir=directory,
        keep=_parse_int_range(
            entry, "keep", DEFAULT_PHOTOS_KEEP, PHOTOS_KEEP_RANGE, where
        ),
        max_bytes=_parse_int_range(
            entry, "max_bytes", DEFAULT_PHOTOS_MAX_BYTES, PHOTOS_MAX_BYTES_RANGE, where
        ),
    )


def _parse_alerts(entry: Mapping[str, Any]) -> AlertsConfig:
    where = "fleet.alerts"
    _reject_unknown(entry, {"hot_celsius", "cool_margin_celsius"}, where)
    return AlertsConfig(
        hot_celsius=_parse_range(
            entry, "hot_celsius", DEFAULT_HOT_CELSIUS, HOT_CELSIUS_RANGE, where
        ),
        cool_margin_celsius=_parse_range(
            entry,
            "cool_margin_celsius",
            DEFAULT_COOL_MARGIN_CELSIUS,
            COOL_MARGIN_CELSIUS_RANGE,
            where,
        ),
    )


def _parse_int_range(
    entry: Mapping[str, Any],
    key: str,
    default: int,
    bounds: tuple[int, int],
    where: str,
) -> int:
    value = entry.get(key, default)
    low, high = bounds
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not low <= value <= high
    ):
        raise ConfigError(f"{where}.{key} must be an integer from {low} to {high}")
    return value


def _parse_range(
    entry: Mapping[str, Any],
    key: str,
    default: float,
    bounds: tuple[float, float],
    where: str,
) -> float:
    value = entry.get(key, default)
    low, high = bounds
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise ConfigError(f"{where}.{key} must be from {low:g} to {high:g}")
    return float(value)


def _parse_hooks(entry: Mapping[str, Any]) -> HooksConfig:
    where = "fleet.hooks"
    _reject_unknown(
        entry,
        {
            "url",
            "token_file",
            "channel",
            "to",
            "event_min_interval_seconds",
            "enabled",
        },
        where,
    )
    enabled = entry.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError(f"{where}.enabled must be true or false")
    interval = entry.get(
        "event_min_interval_seconds", DEFAULT_EVENT_MIN_INTERVAL_SECONDS
    )
    if (
        isinstance(interval, bool)
        or not isinstance(interval, int | float)
        or not math.isfinite(interval)
        or not 0 <= interval <= MAX_EVENT_MIN_INTERVAL_SECONDS
    ):
        raise ConfigError(
            f"{where}.event_min_interval_seconds must be from 0 to "
            f"{MAX_EVENT_MIN_INTERVAL_SECONDS:g}"
        )
    return HooksConfig(
        url=_parse_hooks_url(entry, where),
        token_file=_optional_text(entry, "token_file", where),
        channel=_optional_text(entry, "channel", where),
        to=_optional_text(entry, "to", where),
        event_min_interval_seconds=float(interval),
        enabled=enabled,
    )


def _parse_hooks_url(entry: Mapping[str, Any], where: str) -> str:
    url = _optional_text(entry, "url", where) or DEFAULT_HOOKS_URL
    if not is_loopback_http_url(url):
        raise ConfigError(f"{where}.url must be an http URL on a loopback host")
    return url


def is_loopback_http_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port
    except ValueError:
        return False
    if parts.scheme != "http" or not host or "@" in parts.netloc:
        return False
    return host == "localhost" or _is_loopback_address(host)


def _parse_loopback_host(entry: Mapping[str, Any], where: str) -> str:
    host = _optional_text(entry, "mcp_host", where) or DEFAULT_MCP_HOST
    if host != "localhost" and not _is_loopback_address(host):
        raise ConfigError(f"{where}.mcp_host must be a loopback address, not {host!r}")
    return host


def _is_loopback_address(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _parse_seconds(
    entry: Mapping[str, Any], key: str, default: float, where: str
) -> float:
    value = entry.get(key, default)
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or value <= 0
        or value > OFFLINE_REPORT_LIMIT_SECONDS
    ):
        raise ConfigError(
            f"{where}.{key} must be above 0 and at most "
            f"{OFFLINE_REPORT_LIMIT_SECONDS:g} seconds"
        )
    return float(value)


def _parse_port(
    entry: Mapping[str, Any], default: int, where: str, key: str = "port"
) -> int:
    port = entry.get(key, default)
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port <= MAX_PORT:
        raise ConfigError(f"{where}.{key} must be an integer from 1 to {MAX_PORT}")
    return port


def _optional_text(entry: Mapping[str, Any], key: str, where: str) -> str | None:
    if key not in entry:
        return None
    value = entry[key]
    if not isinstance(value, str) or not value:
        raise ConfigError(f"{where}.{key} must be a non-empty string")
    return value


def _parse_dimension(
    entry: Mapping[str, Any], key: str, default: int, where: str
) -> int:
    return _parse_int_range(
        entry,
        key,
        default,
        (MIN_CAMERA_DIMENSION, MAX_CAMERA_DIMENSION),
        where,
    )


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
