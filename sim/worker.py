import json
import math
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from gpiozero import Device  # pyright: ignore[reportMissingTypeStubs]
from gpiozero.pins.mock import MockFactory  # pyright: ignore[reportMissingTypeStubs]

from monty.core.config import HwConfig, load_config
from monty.hw import server
from sim.fakes import (
    CPU_LIMITS,
    ROOM_LIMITS,
    Room,
    install_fake_camera,
    install_fake_smbus,
)
from sim.topology import CONTROL_PORT

CONFIG_PATH = "/etc/monty/monty.toml"
CPU_FILE = Path("/tmp/sim/cpu-celsius")
MOTION_HOLD_SECONDS = 0.3
MAX_BODY_BYTES = 4096


class WorkerControl:
    def __init__(
        self,
        name: str,
        config: HwConfig,
        room: Room,
        cpu_file: Path,
        factory: MockFactory,
    ) -> None:
        self.factory = factory
        self.name = name
        self.config = config
        self.room = room
        self.cpu_file = cpu_file

    def cpu_celsius(self) -> float:
        try:
            return float(self.cpu_file.read_text())
        except (OSError, ValueError):
            return 48.3

    def set_cpu(self, celsius: float) -> None:
        temporary = self.cpu_file.with_suffix(".tmp")
        temporary.write_text(f"{celsius}\n")
        temporary.replace(self.cpu_file)

    def state(self) -> dict[str, Any]:
        factory = self.factory
        pins = [
            {
                "pin": item.pin,
                "name": item.name,
                "direction": direction,
                "high": bool(factory.pin(item.pin).state),
            }
            for direction, items in (
                ("input", self.config.inputs),
                ("output", self.config.outputs),
            )
            for item in items
        ]
        return {
            "worker": self.name,
            "pins": pins,
            "room": self.room.snapshot() if self.config.bme280 else None,
            "cpu_celsius": self.cpu_celsius(),
        }

    def motion(self) -> bool:
        watched = [item for item in self.config.inputs if item.watch is not None]
        if not watched:
            return False
        pin = self.factory.pin(watched[0].pin)
        pin.drive_high()
        time.sleep(MOTION_HOLD_SECONDS)
        pin.drive_low()
        return True


def parse_room_update(body: dict[str, Any]) -> dict[str, float]:
    update: dict[str, float] = {}
    for key, value in body.items():
        if key not in ROOM_LIMITS:
            raise ValueError(f"unknown field {key}")
        low, high = ROOM_LIMITS[key]
        update[key] = bounded_number(value, low, high, key)
    if not update:
        raise ValueError("nothing to set")
    return update


def bounded_number(value: object, low: float, high: float, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{label} must be a number")
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{label} must be from {low:g} to {high:g}")
    return float(value)


def make_handler(control: WorkerControl) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status: int, document: dict[str, Any]) -> None:
            payload = json.dumps(document).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def read_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length > MAX_BODY_BYTES:
                raise ValueError("body too large")
            document = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(document, dict):
                raise ValueError("body must be an object")
            return document

        def do_GET(self) -> None:
            if self.path == "/state":
                self.reply(200, control.state())
            else:
                self.reply(404, {"error": "not found"})

        def do_POST(self) -> None:
            try:
                self.reply(*self.handle_post())
            except (ValueError, KeyError) as error:
                self.reply(400, {"error": str(error)})

        def handle_post(self) -> tuple[int, dict[str, Any]]:
            body = self.read_body()
            if self.path == "/motion":
                if not control.motion():
                    return 404, {"error": "no watched input on this worker"}
            elif self.path == "/room":
                if control.config.bme280 is None:
                    return 404, {"error": "no BME280 on this worker"}
                control.room.update(parse_room_update(body))
            elif self.path == "/cpu":
                low, high = CPU_LIMITS
                control.set_cpu(bounded_number(body["celsius"], low, high, "celsius"))
            else:
                return 404, {"error": "not found"}
            return 200, control.state()

        def log_message(self, format: str, *args: Any) -> None:
            return None

    return Handler


def start_control(control: WorkerControl) -> None:
    httpd = ThreadingHTTPServer(("0.0.0.0", CONTROL_PORT), make_handler(control))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()


def main() -> None:
    name = sys.argv[1]
    config = load_config(CONFIG_PATH).hw
    factory = MockFactory()
    Device.pin_factory = factory
    room = Room()
    install_fake_smbus(room)
    install_fake_camera(name)
    start_control(WorkerControl(name, config, room, CPU_FILE, factory))
    server.main([])


if __name__ == "__main__":
    main()
