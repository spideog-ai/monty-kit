import hmac
import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Literal

from monty.fleet.events import MESSAGE_TEMPLATE
from sim.fleetclient import ToolOutcome, call_tool
from sim.journal import Journal
from sim.topology import (
    AGENT_PORT,
    LAMP_PIN,
    LAMP_PULSE_SECONDS,
    LAMP_WORKER,
    PIR_WORKER,
)

ALERT_PREFIX = "monty-fleet: "
PIR_NAME = "pir"
MAX_BODY_BYTES = 16 * 1024
MAX_MESSAGE_CHARS = 1000
PLACEHOLDERS = {
    "worker": r"(?P<worker>[a-z0-9-]{1,32})",
    "pin": r"(?P<pin>[a-z0-9_-]{1,32})",
    "edge": r"(?P<edge>rising|falling)",
    "at": r"(?P<at>\S{1,64})",
}


def event_pattern() -> re.Pattern[str]:
    escaped = re.escape(MESSAGE_TEMPLATE)
    for name, expression in PLACEHOLDERS.items():
        escaped = escaped.replace(re.escape("{" + name + "}"), expression)
    return re.compile(escaped)


EVENT_PATTERN = event_pattern()


@dataclass(frozen=True)
class Decision:
    kind: Literal["pulse", "alert", "ignore"]
    detail: str
    tool: str | None = None
    arguments: dict[str, Any] | None = None


def decide(message: str) -> Decision:
    if message.startswith(ALERT_PREFIX) and "\n" not in message:
        return Decision("alert", message[len(ALERT_PREFIX) :])
    found = EVENT_PATTERN.fullmatch(message)
    if found is None:
        return Decision("ignore", "not a recognised event")
    if (
        found["worker"] == PIR_WORKER
        and found["pin"] == PIR_NAME
        and found["edge"] == "rising"
    ):
        return Decision(
            "pulse",
            f"{PIR_NAME} rose on {PIR_WORKER}",
            tool=f"{LAMP_WORKER}__pulse",
            arguments={"pin": LAMP_PIN, "seconds": LAMP_PULSE_SECONDS},
        )
    return Decision(
        "ignore", f"no rule for {found['pin']} {found['edge']} on {found['worker']}"
    )


def handle_message(
    message: str,
    journal: Journal,
    call: Callable[[str, dict[str, Any] | None], ToolOutcome] = call_tool,
) -> Decision:
    decision = decide(message[:MAX_MESSAGE_CHARS])
    journal.record("hook", message[:MAX_MESSAGE_CHARS])
    if decision.kind == "alert":
        journal.say(f"Fleet alert: {decision.detail}")
    elif decision.kind == "ignore":
        journal.record("ignored", decision.detail)
    elif decision.tool is not None:
        journal.say(
            f"Motion at {PIR_WORKER}. Switching the lamp on {LAMP_WORKER} on "
            f"for {LAMP_PULSE_SECONDS} seconds."
        )
        outcome = call(decision.tool, decision.arguments)
        journal.record(
            "tool",
            f"{decision.tool} {json.dumps(decision.arguments)}: "
            f"{'error' if outcome.is_error else 'ok'}",
        )
        if outcome.is_error:
            journal.say(f"I could not switch the lamp on: {outcome.summary}")
        else:
            journal.mark_relay_done()
            journal.say("The lamp is on.")
    return decision


def make_handler(token: str, journal: Journal) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            presented = self.headers.get("Authorization", "")
            expected = f"Bearer {token}"
            if self.path != "/hooks/agent" or not hmac.compare_digest(
                presented.encode(), expected.encode()
            ):
                self.send_error(401 if self.path == "/hooks/agent" else 404)
                return
            message = self.read_message()
            if message is None:
                self.send_error(400)
                return
            threading.Thread(
                target=handle_message, args=(message, journal), daemon=True
            ).start()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def read_message(self) -> str | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_BODY_BYTES:
                    return None
                document = json.loads(self.rfile.read(length))
            except (ValueError, UnicodeDecodeError):
                return None
            message = document.get("message") if isinstance(document, dict) else None
            return message if isinstance(message, str) else None

        def log_message(self, format: str, *args: Any) -> None:
            return None

    return Handler


def start_agent(token: str, journal: Journal) -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", AGENT_PORT), make_handler(token, journal))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
