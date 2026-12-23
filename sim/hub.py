import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from monty.core.config import load_config
from monty.core.tokens import load_token
from sim.agent import start_agent
from sim.dashboard import DashboardApp, serve_dashboard
from sim.fleetclient import CONFIG_PATH, call_tool, fleet_workers
from sim.journal import Journal, now_iso
from sim.topology import (
    CONTROL_PORT,
    LAMP_PIN,
    LAMP_WORKER,
    PIR_WORKER,
    SIM_LABEL,
    WORKERS,
)

REFRESH_SECONDS = 1.0
CONTROL_TIMEOUT_SECONDS = 2.0
ROOM_FIELDS = frozenset({"temperature_c", "humidity_percent"})


def control_request(
    worker: str, path: str, body: dict[str, Any] | None = None
) -> tuple[int, dict[str, Any]]:
    url = f"http://{worker}.local:{CONTROL_PORT}{path}"
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        url,
        data=data,
        method="GET" if body is None else "POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=CONTROL_TIMEOUT_SECONDS) as reply:
            return reply.status, json.load(reply)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)
    except (urllib.error.URLError, OSError, ValueError):
        return 503, {"error": f"{worker} is not reachable"}


class SimHub:
    def __init__(self, journal: Journal) -> None:
        self._journal = journal
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {"fleet_reachable": False, "workers": []}

    def refresh(self) -> None:
        workers = fleet_workers()
        reported = {} if workers is None else {item["name"]: item for item in workers}
        cards: list[dict[str, Any]] = []
        lamp: bool | None = None
        for name in WORKERS:
            status, hardware = control_request(name, "/state")
            reachable = status == 200
            card = {
                "name": name,
                "fleet": reported.get(name),
                "reachable": reachable,
                "cpu_celsius": hardware.get("cpu_celsius") if reachable else None,
                "room": hardware.get("room") if reachable else None,
                "pins": hardware.get("pins", []) if reachable else [],
            }
            cards.append(card)
            if name == LAMP_WORKER and reachable:
                lamp = any(
                    pin["pin"] == LAMP_PIN and pin["high"] for pin in card["pins"]
                )
        with self._lock:
            self._state = {
                "fleet_reachable": workers is not None,
                "workers": cards,
                "lamp": lamp,
            }

    def run_monitor(self) -> None:
        while True:
            started = time.monotonic()
            self.refresh()
            time.sleep(max(0.0, REFRESH_SECONDS - (time.monotonic() - started)))

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            state = dict(self._state)
        return {
            "label": SIM_LABEL,
            "now": now_iso(),
            **state,
            **self._journal.snapshot(),
        }

    def act(self, action: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if action == "motion":
            return self._motion()
        if action == "room":
            return self._room(body)
        if action == "cpu":
            return self._cpu(body)
        if action == "lamp":
            return self._lamp(body)
        return self._photo()

    def _motion(self) -> tuple[int, dict[str, Any]]:
        self._journal.mark_motion()
        status, reply = control_request(PIR_WORKER, "/motion", {})
        self._journal.record("action", f"motion on {PIR_WORKER}: {status}")
        return status, reply

    def _room(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if not body or not set(body) <= ROOM_FIELDS:
            return 400, {"error": "send temperature_c and/or humidity_percent"}
        status, reply = control_request(PIR_WORKER, "/room", body)
        self._journal.record("action", f"room {json.dumps(body)}: {status}")
        return status, reply

    def _cpu(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        worker = body.get("worker")
        if worker not in WORKERS or "celsius" not in body:
            return 400, {"error": "send worker and celsius"}
        status, reply = control_request(worker, "/cpu", {"celsius": body["celsius"]})
        self._journal.record("action", f"cpu {worker} {body['celsius']}: {status}")
        return status, reply

    def _lamp(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        on = body.get("on")
        if not isinstance(on, bool):
            return 400, {"error": "send on as true or false"}
        arguments = {"pin": LAMP_PIN, "on": on}
        outcome = call_tool(f"{LAMP_WORKER}__set_output", arguments)
        self._journal.record(
            "tool",
            f"{LAMP_WORKER}__set_output {json.dumps(arguments)}: "
            f"{'error' if outcome.is_error else 'ok'}",
        )
        if outcome.is_error:
            return 502, {"error": outcome.summary}
        return 200, {"on": on}

    def _photo(self) -> tuple[int, dict[str, Any]]:
        outcome = call_tool(f"{PIR_WORKER}__take_photo")
        self._journal.record(
            "tool", f"{PIR_WORKER}__take_photo: {'error' if outcome.is_error else 'ok'}"
        )
        if outcome.is_error or not outcome.images:
            return 502, {"error": outcome.summary}
        self._journal.set_photo(PIR_WORKER, outcome.images[0])
        return 200, {"bytes": len(outcome.images[0])}


def main() -> None:
    fleet = load_config(CONFIG_PATH).fleet
    hooks_token = load_token(fleet.hooks.token_file, credential="monty-hooks-token")
    journal = Journal()
    hub = SimHub(journal)
    start_agent(hooks_token, journal)
    threading.Thread(target=hub.run_monitor, daemon=True).start()
    serve_dashboard(DashboardApp(hub, journal))


if __name__ == "__main__":
    main()
