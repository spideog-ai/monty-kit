import argparse
import base64
import functools
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from sim.topology import (
    DASHBOARD_PORT,
    LAMP_PIN,
    LAMP_WORKER,
    PIR_WORKER,
    PROJECT,
    WORKER_PORT,
    WORKERS,
)

ROOT = Path(__file__).resolve().parent.parent
COMPOSE_FILE = ROOT / "sim" / "compose.yaml"
DASHBOARD_URL = f"http://127.0.0.1:{DASHBOARD_PORT}"
BUILD_INPUTS = (
    "pyproject.toml",
    "uv.lock",
    "README.md",
    "LICENSE",
    "src/monty",
    "sim",
)
SOURCE_LABEL = "monty-sim.source"
DEFAULT_PHOTO_PATH = "monty-sim-photo.jpg"
POLL_SECONDS = 0.4
PORT_RELEASE_DEADLINE = 8.0
READY_DEADLINE = 90.0
PAIR_DEADLINE = 60.0
ONLINE_DEADLINE = 45.0
OFFLINE_DEADLINE = 30.0
ALERT_DEADLINE = 20.0
LAMP_DEADLINE = 15.0
EVENTS_RESUME_DEADLINE = 45.0
EVENT_RATE_LIMIT_SECONDS = 2.0
PULSE_CHECK_SECONDS = 4
EMULATION_DEADLINE_SCALE = 8.0
deadline_scale = 1.0
JPEG_START = b"\xff\xd8"
JPEG_START_OF_SCAN = 0xDA
JPEG_FRAME_CODES = range(0xC0, 0xC4)
PIN_REFUSAL = "pin 5 is not an allowed output"
UNAUTHENTICATED_PROBE = (
    "import ssl, sys, urllib.request, urllib.error\n"
    "context = ssl.create_default_context()\n"
    "context.check_hostname = False\n"
    "context.verify_mode = ssl.CERT_NONE\n"
    "request = urllib.request.Request(sys.argv[1], data=b'{}', method='POST',\n"
    "    headers={'Content-Type': 'application/json'})\n"
    "try:\n"
    "    print(urllib.request.urlopen(request, context=context, timeout=5).status)\n"
    "except urllib.error.HTTPError as error:\n"
    "    print(error.code)\n"
)


class SimError(Exception):
    pass


def native_arch() -> str:
    return "arm64" if platform.machine().lower() in ("aarch64", "arm64") else "amd64"


@functools.cache
def source_fingerprint(root: Path = ROOT) -> str:
    digest = hashlib.sha256()
    for name in BUILD_INPUTS:
        base = root / name
        files = sorted(base.rglob("*")) if base.is_dir() else [base]
        for path in files:
            if path.is_file() and "__pycache__" not in path.parts:
                digest.update(f"{path.relative_to(root)}\0".encode())
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def sim_environment(arch: str) -> dict[str, str]:
    return {
        **os.environ,
        "SIM_ARCH": arch,
        "SIM_PLATFORM": f"linux/{arch}",
        "SIM_SOURCE": source_fingerprint(),
        "BUILDX_BUILDER": "default",
    }


def current_arch() -> str:
    return os.environ.get("SIM_ARCH") or native_arch()


def run(
    command: Sequence[str],
    *,
    arch: str | None = None,
    stream: bool = False,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    try:
        completed = subprocess.run(
            list(command),
            env=sim_environment(arch or current_arch()),
            text=True,
            capture_output=not stream,
            check=False,
        )
    except FileNotFoundError as error:
        raise SimError("docker is not installed or not on PATH") from error
    if check and completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip().splitlines()
        reason = detail[-1] if detail else completed.returncode
        raise SimError(f"{' '.join(command[:4])} failed: {reason}")
    return completed


def compose(*arguments: str, **options: Any) -> subprocess.CompletedProcess[str]:
    return run(
        ["docker", "compose", "-f", str(COMPOSE_FILE), "-p", PROJECT, *arguments],
        **options,
    )


def exec_in(service: str, *command: str) -> subprocess.CompletedProcess[str]:
    return compose("exec", "-T", service, *command)


def ensure_docker() -> None:
    if shutil.which("docker") is None:
        raise SimError("docker is not installed or not on PATH")
    if run(["docker", "info"], check=False).returncode != 0:
        raise SimError("docker is not running: start Docker and try again")
    if run(["docker", "compose", "version"], check=False).returncode != 0:
        raise SimError("the docker compose plugin is missing")


def hub_running() -> bool:
    return bool(compose("ps", "-q", "--status", "running", "hub").stdout.strip())


def port_is_free() -> bool:
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", DASHBOARD_PORT))
        except OSError:
            return False
    return True


def ensure_port_free() -> None:
    try:
        wait_for(port_is_free, PORT_RELEASE_DEADLINE, "the dashboard port")
    except SimError as error:
        raise SimError(
            f"port {DASHBOARD_PORT} on 127.0.0.1 is in use: stop what uses it, "
            "or run `python -m sim down` if it is an old simulator"
        ) from error


def api(path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    request = urllib.request.Request(
        DASHBOARD_URL + path,
        data=None if body is None else json.dumps(body).encode(),
        method="GET" if body is None else "POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as error:
        detail = json.load(error).get("error", error.reason)
        raise SimError(f"{path}: {detail}") from error
    except (urllib.error.URLError, OSError) as error:
        raise SimError(
            f"the dashboard at {DASHBOARD_URL} is not reachable: "
            "run `python -m sim up` first"
        ) from error


def wait_for[T](
    probe: Callable[[], T | None], deadline_seconds: float, what: str
) -> tuple[T, float]:
    started = time.monotonic()
    limit = deadline_seconds * deadline_scale
    while True:
        try:
            value = probe()
        except SimError:
            value = None
        if value:
            return value, time.monotonic() - started
        if time.monotonic() - started > limit:
            raise SimError(f"timed out after {limit:.0f} s waiting for {what}")
        time.sleep(POLL_SECONDS)


def fleet_nodes() -> list[dict[str, Any]] | None:
    result = compose("exec", "-T", "hub", "monty", "nodes", "--json", check=False)
    if result.returncode != 0:
        return None
    return json.loads(result.stdout)


def pair_worker(worker: str) -> None:
    output = exec_in("hub", "monty", "pair").stdout
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    code = lines[1]
    exec_in(worker, "monty", "join", "hub.local", *code.split(), "--name", worker)


def worker_card(state: dict[str, Any], name: str) -> dict[str, Any]:
    return next(card for card in state["workers"] if card["name"] == name)


def worker_online(name: str) -> bool:
    fleet = worker_card(api("/api/state"), name)["fleet"]
    return bool(fleet and fleet["online"] and fleet["state"] == "paired")


def lamp_is(expected: bool) -> bool:
    return api("/api/state")["lamp"] is expected


def hubcall(tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    result = exec_in(
        "hub", "python", "-m", "sim.hubcall", tool, json.dumps(arguments or {})
    )
    return json.loads(result.stdout)


def new_lines(since_seq: int) -> list[str]:
    state = api("/api/state")
    items = [*state["chat"], *state["log"]]
    return [
        item["text"]
        for item in sorted(items, key=lambda entry: entry["seq"])
        if item["seq"] > since_seq
    ]


def jpeg_segments(data: bytes) -> tuple[list[int], tuple[int, int]]:
    codes: list[int] = []
    size = (0, 0)
    position = 2
    while position + 4 <= len(data):
        code = data[position + 1]
        codes.append(code)
        length = int.from_bytes(data[position + 2 : position + 4], "big")
        if code in JPEG_FRAME_CODES:
            size = (
                int.from_bytes(data[position + 7 : position + 9], "big"),
                int.from_bytes(data[position + 5 : position + 7], "big"),
            )
        if code == JPEG_START_OF_SCAN:
            break
        position += 2 + length
    return codes, size


def image_source(arch: str) -> str:
    template = f'{{{{index .Config.Labels "{SOURCE_LABEL}"}}}}'
    return run(
        ["docker", "image", "inspect", f"monty-sim:{arch}", "--format", template],
        check=False,
    ).stdout.strip()


def hub_container() -> tuple[str, str] | None:
    """Return the image tag and source fingerprint of the hub container, if any."""
    container = compose("ps", "-a", "-q", "hub").stdout.strip()
    if not container:
        return None
    template = f'{{{{.Config.Image}}}} {{{{index .Config.Labels "{SOURCE_LABEL}"}}}}'
    described = run(["docker", "inspect", container, "--format", template]).stdout
    tag, _, source = described.strip().partition(" ")
    return tag, source


def ensure_current_code() -> None:
    container = hub_container()
    if container is None:
        raise SimError("the simulator is not running: run `python -m sim up` first")
    if container[1] != source_fingerprint():
        raise SimError(
            "the simulator is running older code: run `python -m sim up` to rebuild it"
        )


def command_up(arguments: argparse.Namespace) -> int:
    ensure_docker()
    arch = "arm64" if arguments.arm64 else native_arch()
    os.environ["SIM_ARCH"] = arch
    global deadline_scale
    deadline_scale = 1.0 if arch == native_arch() else EMULATION_DEADLINE_SCALE
    wanted = (f"monty-sim:{arch}", source_fingerprint())
    if hub_container() not in (None, wanted):
        print("the running simulator is out of date: replacing it")
        compose("down", "--remove-orphans", stream=True, arch=arch)
    if not hub_running():
        ensure_port_free()
    print(f"starting the simulator ({arch})")
    if image_source(arch) != source_fingerprint():
        compose("build", "hub", stream=True, arch=arch)
    compose("up", "-d", "--no-recreate", "--remove-orphans", stream=True, arch=arch)
    wait_for(lambda: fleet_nodes() is not None, READY_DEADLINE, "the hub to answer")
    known = {node["name"] for node in fleet_nodes() or []}
    for worker in WORKERS:
        if worker not in known:
            print(f"pairing {worker} with a real one-time code")
            pair_worker(worker)
    wait_for(
        lambda: all(worker_online(name) for name in WORKERS),
        PAIR_DEADLINE,
        "both workers to be paired and online",
    )
    print(exec_in("hub", "monty", "nodes").stdout.rstrip())
    print(f"\nDashboard: {DASHBOARD_URL}")
    return 0


def command_down(_: argparse.Namespace) -> int:
    ensure_docker()
    compose("down", "--remove-orphans", stream=True)
    return 0


def command_nodes(_: argparse.Namespace) -> int:
    ensure_docker()
    print(exec_in("hub", "monty", "nodes").stdout.rstrip())
    return 0


def command_motion(_: argparse.Namespace) -> int:
    api("/api/motion", {})
    print(f"motion sent to {PIR_WORKER}")
    return 0


def command_temp(arguments: argparse.Namespace) -> int:
    api("/api/room", {"temperature_c": arguments.celsius})
    print(f"room temperature set to {arguments.celsius:g} C")
    return 0


def command_cpu(arguments: argparse.Namespace) -> int:
    api("/api/cpu", {"worker": arguments.worker, "celsius": arguments.celsius})
    print(f"{arguments.worker} CPU temperature set to {arguments.celsius:g} C")
    return 0


def take_photo(path: Path) -> int:
    result = hubcall(f"{PIR_WORKER}__take_photo")
    if result["is_error"] or not result["images"]:
        raise SimError(f"photo failed: {' '.join(result['text'])}")
    data = base64.b64decode(result["images"][0])
    path.write_bytes(data)
    print(f"saved {len(data)} bytes to {path}")
    return 0


def command_photo(arguments: argparse.Namespace) -> int:
    ensure_docker()
    return take_photo(Path(arguments.path))


def command_unplug(arguments: argparse.Namespace) -> int:
    ensure_docker()
    compose("kill", arguments.worker)
    print(f"{arguments.worker} unplugged")
    return 0


def command_plug(arguments: argparse.Namespace) -> int:
    ensure_docker()
    compose("start", arguments.worker)
    print(f"{arguments.worker} plugged in")
    return 0


def narrate(message: str) -> None:
    print(f"\n== {message}")


def command_demo(_: argparse.Namespace) -> int:
    ensure_docker()
    narrate("The fleet: a hub and two simulated Pis, paired with real codes")
    print(exec_in("hub", "monty", "nodes").stdout.rstrip())
    api("/api/lamp", {"on": False})
    wait_for(lambda: lamp_is(False), LAMP_DEADLINE, "the lamp to be dark")
    narrate(f"Motion on {PIR_WORKER} should light the lamp on {LAMP_WORKER}")
    mark = api("/api/state")["seq"]
    api("/api/motion", {})
    wait_for(lambda: lamp_is(True), LAMP_DEADLINE, "the lamp to light")
    for line in new_lines(mark):
        print(f"  {line}")
    print(f"  lamp is ON, {api('/api/state')['relay']['seconds']} s after the motion")
    narrate(f"A photo from {PIR_WORKER}")
    with tempfile.TemporaryDirectory() as directory:
        take_photo(Path(directory) / "demo.jpg")
    narrate(f"Pulling the power on {PIR_WORKER}")
    mark = api("/api/state")["seq"]
    compose("kill", PIR_WORKER)
    wait_for(
        lambda: not worker_online(PIR_WORKER), OFFLINE_DEADLINE, "an offline status"
    )
    wait_for(
        lambda: [line for line in new_lines(mark) if "offline" in line],
        ALERT_DEADLINE,
        "the offline alert",
    )
    for line in new_lines(mark):
        print(f"  {line}")
    narrate(f"Plugging {PIR_WORKER} back in")
    compose("start", PIR_WORKER)
    wait_for(lambda: worker_online(PIR_WORKER), ONLINE_DEADLINE, "the worker to return")
    print(exec_in("hub", "monty", "nodes").stdout.rstrip())
    print(f"\nDashboard: {DASHBOARD_URL}")
    return 0


class Report:
    def __init__(self) -> None:
        self.failures = 0

    def run(self, name: str, check: Callable[[], str]) -> None:
        try:
            detail = check()
        except (SimError, AssertionError, KeyError, IndexError, ValueError) as error:
            self.failures += 1
            print(f"FAIL {name}: {error}", flush=True)
        else:
            print(f"PASS {name}: {detail}", flush=True)


def check_nodes() -> str:
    wait_for(
        lambda: all(worker_online(name) for name in WORKERS),
        ONLINE_DEADLINE,
        "both workers online",
    )
    for name in WORKERS:
        result = hubcall(f"{name}__ping")
        assert not result["is_error"], result["text"]
    return "worker-1 and worker-2 are paired, online and answer a ping"


def check_motion() -> str:
    api("/api/lamp", {"on": False})
    wait_for(lambda: lamp_is(False), LAMP_DEADLINE, "the lamp to be dark")
    time.sleep(EVENT_RATE_LIMIT_SECONDS + POLL_SECONDS)
    before = (api("/api/state")["relay"] or {}).get("count", 0)
    api("/api/motion", {})
    wait_for(lambda: lamp_is(True), LAMP_DEADLINE, "the lamp to light")
    relay = wait_for(
        lambda: (r := api("/api/state")["relay"]) and r["count"] > before and r,
        LAMP_DEADLINE,
        "the relay timing",
    )[0]
    return f"motion lit the lamp, {relay['seconds']} s from motion to pulse"


def check_set_output_off() -> str:
    result = hubcall(f"{LAMP_WORKER}__set_output", {"pin": LAMP_PIN, "on": False})
    assert not result["is_error"], result["text"]
    wait_for(lambda: lamp_is(False), LAMP_DEADLINE, "the lamp to go dark")
    return "set_output off darkened the lamp"


def check_pulse_ends() -> str:
    result = hubcall(
        f"{LAMP_WORKER}__pulse", {"pin": LAMP_PIN, "seconds": PULSE_CHECK_SECONDS}
    )
    assert not result["is_error"], result["text"]
    wait_for(lambda: lamp_is(True), LAMP_DEADLINE, "the pulse to light the lamp")
    _, seconds = wait_for(lambda: lamp_is(False), LAMP_DEADLINE, "the pulse to end")
    return (
        f"a {PULSE_CHECK_SECONDS} s pulse ended by itself "
        f"({seconds:.1f} s after it was seen)"
    )


def check_read_env() -> str:
    api("/api/room", {"temperature_c": 27.5, "humidity_percent": 61})
    result = hubcall(f"{PIR_WORKER}__read_env")
    assert not result["is_error"], result["text"]
    reading = result["structured"]
    assert abs(reading["temperature_c"] - 27.5) < 0.05, reading
    assert abs(reading["humidity_percent"] - 61) < 0.5, reading
    api("/api/room", {"temperature_c": 21.5, "humidity_percent": 45})
    return f"read_env returned {reading['temperature_c']:.2f} C for the 27.5 C set"


def check_photo() -> str:
    result = hubcall(f"{PIR_WORKER}__take_photo")
    assert not result["is_error"] and result["images"], result["text"]
    data = base64.b64decode(result["images"][0])
    assert data.startswith(JPEG_START), "not a JPEG"
    codes, size = jpeg_segments(data)
    metadata = [code for code in codes if 0xE1 <= code <= 0xEF or code == 0xFE]
    assert not metadata and b"Exif" not in data, f"metadata markers {metadata}"
    return f"JPEG {size[0]}x{size[1]}, {len(data)} bytes, no EXIF"


def check_pin_refused() -> str:
    result = hubcall(f"{LAMP_WORKER}__set_output", {"pin": 5, "on": True})
    reason = " ".join(result["text"])
    assert result["is_error"], "pin 5 was accepted"
    assert PIN_REFUSAL in reason, f"failed for another reason: {reason[:80]}"
    return f"pin 5 refused: {reason[:80]}"


def check_unauthenticated() -> str:
    url = f"https://{PIR_WORKER}.local:{WORKER_PORT}/mcp"
    status = exec_in("hub", "python", "-c", UNAUTHENTICATED_PROBE, url).stdout.strip()
    assert status == "401", f"got {status}"
    return "POST without a token got 401"


def check_hot_alert() -> str:
    mark = api("/api/state")["seq"]
    api("/api/cpu", {"worker": PIR_WORKER, "celsius": 85})
    try:
        wait_for(
            lambda: [line for line in new_lines(mark) if "CPU is 85" in line],
            ALERT_DEADLINE,
            "the hot CPU alert",
        )
    finally:
        api("/api/cpu", {"worker": PIR_WORKER, "celsius": 48})
    return "an 85 C CPU raised the hot alert"


def check_unplug() -> str:
    mark = api("/api/state")["seq"]
    compose("kill", PIR_WORKER)
    _, offline = wait_for(
        lambda: not worker_online(PIR_WORKER), OFFLINE_DEADLINE, "an offline status"
    )
    wait_for(
        lambda: [
            line for line in new_lines(mark) if f"{PIR_WORKER} is offline" in line
        ],
        ALERT_DEADLINE,
        "the offline alert",
    )
    return f"offline status and alert {offline:.0f} s after unplugging"


def check_plug() -> str:
    compose("start", PIR_WORKER)
    _, online = wait_for(
        lambda: worker_online(PIR_WORKER), ONLINE_DEADLINE, "the worker to come back"
    )
    state = worker_card(api("/api/state"), PIR_WORKER)["fleet"]
    assert state["state"] == "paired", state
    api("/api/lamp", {"on": False})
    wait_for(lambda: lamp_is(False), LAMP_DEADLINE, "the lamp to be dark")
    api("/api/motion", {})
    _, relayed = wait_for(
        lambda: lamp_is(True), EVENTS_RESUME_DEADLINE, "motion events to resume"
    )
    api("/api/lamp", {"on": False})
    return (
        f"online again {online:.0f} s after plugging in, still paired, no new code; "
        f"motion lit the lamp {relayed:.0f} s later"
    )


CHECKS: tuple[tuple[str, Callable[[], str]], ...] = (
    ("both nodes paired and online", check_nodes),
    ("motion lights the lamp", check_motion),
    ("lamp off via set_output", check_set_output_off),
    ("lamp off after the pulse ends", check_pulse_ends),
    ("read_env returns the set temperature", check_read_env),
    ("photo is a JPEG without EXIF", check_photo),
    ("pin outside the allowlist is refused", check_pin_refused),
    ("unauthenticated POST gets 401", check_unauthenticated),
    ("hot CPU alert", check_hot_alert),
    ("unplug gives offline status and alert", check_unplug),
    ("plug gives online again without re-pairing", check_plug),
)


def command_check(_: argparse.Namespace) -> int:
    ensure_docker()
    ensure_current_code()
    started = time.monotonic()
    report = Report()
    try:
        for name, check in CHECKS:
            report.run(name, check)
    finally:
        if not worker_online_quietly(PIR_WORKER):
            compose("start", PIR_WORKER, check=False)
    verdict = "FAIL" if report.failures else "PASS"
    passed = len(CHECKS) - report.failures
    elapsed = time.monotonic() - started
    print(f"{verdict}: {passed}/{len(CHECKS)} checks in {elapsed:.0f} s")
    return 1 if report.failures else 0


def worker_online_quietly(name: str) -> bool:
    try:
        return worker_online(name)
    except SimError:
        return False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m sim")
    commands = parser.add_subparsers(dest="command", required=True)
    up = commands.add_parser("up", help="build, start and pair the simulator")
    up.add_argument("--arm64", action="store_true", help="build and run linux/arm64")
    up.set_defaults(handler=command_up)
    commands.add_parser("down", help="remove the monty-sim project").set_defaults(
        handler=command_down
    )
    commands.add_parser("nodes", help="show monty nodes").set_defaults(
        handler=command_nodes
    )
    commands.add_parser("motion", help="trigger the PIR").set_defaults(
        handler=command_motion
    )
    temp = commands.add_parser("temp", help="set the room temperature")
    temp.add_argument("celsius", type=float)
    temp.set_defaults(handler=command_temp)
    cpu = commands.add_parser("cpu", help="set a CPU temperature")
    cpu.add_argument("celsius", type=float)
    cpu.add_argument("--worker", choices=WORKERS, default=PIR_WORKER)
    cpu.set_defaults(handler=command_cpu)
    photo = commands.add_parser("photo", help="take a photo through the hub")
    photo.add_argument("path", nargs="?", default=DEFAULT_PHOTO_PATH)
    photo.set_defaults(handler=command_photo)
    for name, handler in (("unplug", command_unplug), ("plug", command_plug)):
        sub = commands.add_parser(name, help=f"{name} a worker")
        sub.add_argument("worker", choices=WORKERS)
        sub.set_defaults(handler=handler)
    commands.add_parser("demo", help="narrated run of the launch story").set_defaults(
        handler=command_demo
    )
    commands.add_parser("check", help="end-to-end assertions").set_defaults(
        handler=command_check
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        return arguments.handler(arguments)
    except SimError as error:
        print(f"sim: {error}", file=sys.stderr)
        return 1
