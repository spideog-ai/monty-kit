"""Read-only safety checks for the OpenClaw config, tokens and monty files."""

import hmac
import ipaddress
import json
import os
import pwd
import re
import stat
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from monty.core.config import FleetConfig, MontyConfig, is_loopback_http_url

ENV_REFERENCE = re.compile(r"^(Bearer )?\$\{[A-Z][A-Z0-9_]*\}$")
VARIABLE_REFERENCE = re.compile(r"^\$\{([A-Z][A-Z0-9_]*)\}$")
SECRET_KEY_NAMES = {"token", "apikey", "password", "authorization"}
SECRET_SHAPES = [
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"gsk_[A-Za-z0-9]{8,}"),
    re.compile(r"(?i)bearer\s+(?!\$\{)\S{8,}"),
    re.compile(r"[A-Fa-f0-9]{32,}"),
    re.compile(r"[A-Za-z0-9+/_-]{40,}={0,2}"),
]
PRIVATE_FILE_MODE = 0o600
SERVICE_USER = "monty"
DEFAULT_OPENCLAW_PATH = "~/.openclaw/openclaw.json"
LITERAL_SECRET_ID = "openclaw-literal-secret"
PRIVATE_FILE_SLUGS = (
    "fleet-key",
    "mcp-token",
    "registry",
    "hw-key",
    "hw-token",
    "active-codes",
    "hooks-token",
)
REQUIRED_FILE_SLUGS = ("fleet-key", "mcp-token")
OPENCLAW_CHECK_IDS = (
    "openclaw-auto-update",
    "openclaw-update-check",
    "openclaw-exec",
    "openclaw-bundled-skills",
    "openclaw-skill-archives",
    "openclaw-clawhub",
    "openclaw-gateway-bind",
    "openclaw-hooks-policy",
    "openclaw-hooks-agents",
    "openclaw-fleet-endpoint",
    LITERAL_SECRET_ID,
)
CHECK_IDS = (
    *OPENCLAW_CHECK_IDS,
    "openclaw-config-unreadable",
    "env-file-unreadable",
    "hooks-token-unset",
    "gateway-token-unset",
    "tokens-equal",
    "fleet-mcp-host",
    "fleet-mcp-token-unset",
    "fleet-hooks-url",
    "hw-output-max-on",
    *(f"file-mode-{slug}" for slug in PRIVATE_FILE_SLUGS),
    *(f"file-missing-{slug}" for slug in REQUIRED_FILE_SLUGS),
)
MISSING = object()


@dataclass(frozen=True)
class Finding:
    id: str
    problem: str
    fix: str

    def render(self) -> str:
        return f"FAIL {self.id}: {self.problem} -> {self.fix}"


def string_leaves(node: Any, path: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(node, dict):
        for key, value in cast("dict[str, Any]", node).items():
            yield from string_leaves(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(cast("list[Any]", node)):
            yield from string_leaves(value, f"{path}[{index}]")
    elif isinstance(node, str):
        yield path, node


def literal_secret_paths(config: dict[str, Any]) -> list[str]:
    offenders: list[str] = []
    for path, value in string_leaves(config):
        key = path.rsplit(".", 1)[-1].lower()
        if ENV_REFERENCE.match(value):
            continue
        if key in SECRET_KEY_NAMES or any(
            shape.search(value) for shape in SECRET_SHAPES
        ):
            offenders.append(path)
    return offenders


def lookup(config: dict[str, Any], *path: str) -> Any:
    node: Any = config
    for key in path:
        if not isinstance(node, dict) or key not in node:
            return MISSING
        node = cast("dict[str, Any]", node)[key]
    return node


def openclaw_findings(config: dict[str, Any]) -> list[Finding]:
    hooks_enabled = lookup(config, "hooks", "enabled")
    hooks_session_key = lookup(config, "hooks", "allowRequestSessionKey")
    fleet = lookup(config, "mcp", "servers", "monty-fleet")
    fleet_ok = isinstance(fleet, dict) and (
        cast("dict[str, Any]", fleet).get("enabled") is True
        and cast("dict[str, Any]", fleet).get("url") == "http://127.0.0.1:8766/mcp"
        and cast("dict[str, Any]", fleet).get("transport") == "streamable-http"
    )
    checks: list[tuple[bool, Finding]] = [
        (
            lookup(config, "update", "auto", "enabled") is not False,
            Finding(
                "openclaw-auto-update",
                "auto-update on",
                "set update.auto.enabled to false",
            ),
        ),
        (
            lookup(config, "update", "checkOnStart") is not False,
            Finding(
                "openclaw-update-check",
                "update check on start",
                "set update.checkOnStart to false",
            ),
        ),
        (
            lookup(config, "tools", "exec") != {"mode": "allowlist", "safeBins": []},
            Finding(
                "openclaw-exec",
                "exec is not an empty allowlist",
                'set tools.exec to {"mode": "allowlist", "safeBins": []}',
            ),
        ),
        (
            lookup(config, "skills", "allowBundled") != [],
            Finding(
                "openclaw-bundled-skills",
                "bundled skills allowed",
                "set skills.allowBundled to []",
            ),
        ),
        (
            lookup(config, "skills", "install", "allowUploadedArchives") is not False,
            Finding(
                "openclaw-skill-archives",
                "uploaded skill archives allowed",
                "set skills.install.allowUploadedArchives to false",
            ),
        ),
        (
            lookup(config, "gateway", "controlUi", "experimental")
            != {"templates": False, "customPlugins": False},
            Finding(
                "openclaw-clawhub",
                "ClawHub templates or custom plugins on",
                "set gateway.controlUi.experimental templates and customPlugins "
                "to false",
            ),
        ),
        (
            lookup(config, "gateway", "bind") != "loopback",
            Finding(
                "openclaw-gateway-bind",
                "gateway not on loopback",
                'set gateway.bind to "loopback"',
            ),
        ),
        (
            hooks_enabled is not True or hooks_session_key is not False,
            Finding(
                "openclaw-hooks-policy",
                "hooks policy",
                "enable hooks and set hooks.allowRequestSessionKey to false",
            ),
        ),
        (
            lookup(config, "hooks", "allowedAgentIds") != ["main"],
            Finding(
                "openclaw-hooks-agents",
                "hooks agent allowlist",
                'set hooks.allowedAgentIds to ["main"]',
            ),
        ),
        (
            not fleet_ok,
            Finding(
                "openclaw-fleet-endpoint",
                "monty-fleet endpoint",
                "enable mcp.servers.monty-fleet at http://127.0.0.1:8766/mcp "
                "over streamable-http",
            ),
        ),
    ]
    found = [finding for failed, finding in checks if failed]
    found.extend(
        Finding(
            LITERAL_SECRET_ID,
            f"literal secret at {path}",
            "replace it with a ${VARIABLE} reference",
        )
        for path in literal_secret_paths(config)
    )
    return found


def violations(config: dict[str, Any]) -> list[str]:
    return [finding.problem for finding in openclaw_findings(config)]


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        stripped = stripped.removeprefix("export ")
        name, _, value = stripped.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name.strip()] = value
    return values


def _resolve_token(
    config: dict[str, Any], section: str, environ: Mapping[str, str]
) -> tuple[str | None, str]:
    setting = f"{section}.token" if section == "hooks" else f"{section}.auth.token"
    path = ("hooks", "token") if section == "hooks" else ("gateway", "auth", "token")
    configured = lookup(config, *path)
    if not isinstance(configured, str) or not configured:
        return None, f"{setting} is not set"
    reference = VARIABLE_REFERENCE.match(configured)
    if reference is None:
        return configured, setting
    variable = reference.group(1)
    value = environ.get(variable, "")
    if not value:
        return None, f"{variable} (for {setting}) is not set"
    return value, setting


def token_findings(config: dict[str, Any], environ: Mapping[str, str]) -> list[Finding]:
    hooks, hooks_label = _resolve_token(config, "hooks", environ)
    gateway, gateway_label = _resolve_token(config, "gateway", environ)
    found: list[Finding] = []
    if hooks is None:
        found.append(
            Finding(
                "hooks-token-unset",
                hooks_label,
                "export it or pass --env-file",
            )
        )
    if gateway is None:
        found.append(
            Finding(
                "gateway-token-unset",
                gateway_label,
                "export it or pass --env-file",
            )
        )
    if (
        hooks is not None
        and gateway is not None
        and hmac.compare_digest(hooks.encode("utf-8"), gateway.encode("utf-8"))
    ):
        found.append(
            Finding(
                "tokens-equal",
                "the hooks token and the Gateway token are the same",
                "give each its own random value",
            )
        )
    return found


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def fleet_configured(fleet: FleetConfig) -> bool:
    return fleet.cert_file is not None or fleet.key_file is not None


def worker_only(config: MontyConfig) -> bool:
    return config.hw.server.token_file is not None and not fleet_configured(
        config.fleet
    )


def config_findings(config: MontyConfig) -> list[Finding]:
    found: list[Finding] = []
    fleet = config.fleet
    if not _is_loopback(fleet.mcp_host):
        found.append(
            Finding(
                "fleet-mcp-host",
                "[fleet] mcp_host is not a loopback address",
                'set it to "127.0.0.1"',
            )
        )
    if fleet_configured(fleet) and fleet.mcp_token_file is None:
        found.append(
            Finding(
                "fleet-mcp-token-unset",
                "[fleet] mcp_token_file is not set",
                "set it to a file holding the loopback bearer token",
            )
        )
    if not is_loopback_http_url(fleet.hooks.url):
        found.append(
            Finding(
                "fleet-hooks-url",
                "[fleet.hooks] url is not an http URL on a loopback host",
                'set it to "http://127.0.0.1:18789/hooks/agent"',
            )
        )
    for output in config.hw.outputs:
        if not output.max_on_seconds > 0:
            found.append(
                Finding(
                    "hw-output-max-on",
                    f"[hw.outputs.{output.pin}] has no positive max_on_seconds",
                    "set max_on_seconds above 0",
                )
            )
    return found


def _private_files(config: MontyConfig) -> list[tuple[str, str, str | None]]:
    fleet = config.fleet
    server = config.hw.server
    return [
        ("fleet-key", "fleet private key", fleet.key_file),
        ("mcp-token", "fleet MCP token", fleet.mcp_token_file),
        ("registry", "worker registry", fleet.registry_file),
        ("hw-key", "worker private key", server.key_file),
        ("hw-token", "worker token", server.token_file),
        (
            "active-codes",
            "active pairing code",
            str(Path(fleet.pairing_dir) / "active.json"),
        ),
        ("hooks-token", "hooks token", fleet.hooks.token_file),
    ]


def file_findings(config: MontyConfig, uid: int) -> list[Finding]:
    found: list[Finding] = []
    for slug, label, configured in _private_files(config):
        if configured is None:
            continue
        path = Path(configured)
        try:
            status = path.stat()
        except FileNotFoundError:
            if slug in REQUIRED_FILE_SLUGS:
                found.append(
                    Finding(
                        f"file-missing-{slug}",
                        f"{label} {path} does not exist",
                        "create it or fix the path in the config",
                    )
                )
            continue
        except OSError as error:
            found.append(
                Finding(
                    f"file-mode-{slug}",
                    f"{label} {path} cannot be inspected: {error.strerror}",
                    "fix its permissions",
                )
            )
            continue
        mode = stat.S_IMODE(status.st_mode)
        if mode != PRIVATE_FILE_MODE or status.st_uid != uid:
            found.append(
                Finding(
                    f"file-mode-{slug}",
                    f"{label} {path} has mode {mode:04o} and owner uid {status.st_uid}",
                    f"chmod 600 and chown it to uid {uid}",
                )
            )
    return found


def expected_owner_uid() -> int:
    uid = os.getuid()
    if uid != 0:
        return uid
    try:
        return pwd.getpwnam(SERVICE_USER).pw_uid
    except KeyError:
        return uid


def run_doctor(
    openclaw_path: Path,
    env_file: Path | None,
    config: MontyConfig,
    environ: Mapping[str, str] | None = None,
    uid: int | None = None,
) -> list[Finding]:
    found: list[Finding] = []
    variables = dict(os.environ if environ is None else environ)
    env_ok = True
    if env_file is not None:
        try:
            variables.update(parse_env_file(env_file))
        except (OSError, UnicodeDecodeError) as error:
            env_ok = False
            found.append(
                Finding(
                    "env-file-unreadable",
                    f"cannot read env file {env_file}: {_reason(error)}",
                    "check the path and its permissions",
                )
            )
    try:
        document: Any = json.loads(openclaw_path.read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            raise ValueError("not a JSON object")
        openclaw = cast("dict[str, Any]", document)
    except (OSError, UnicodeDecodeError, ValueError) as error:
        if not (isinstance(error, FileNotFoundError) and worker_only(config)):
            found.append(
                Finding(
                    "openclaw-config-unreadable",
                    f"cannot read OpenClaw config {openclaw_path}: {_reason(error)}",
                    "pass --openclaw PATH to a valid JSON config",
                )
            )
    else:
        found.extend(openclaw_findings(openclaw))
        if env_ok:
            found.extend(token_findings(openclaw, variables))
    found.extend(config_findings(config))
    found.extend(file_findings(config, expected_owner_uid() if uid is None else uid))
    return found


def _reason(error: Exception) -> str:
    if isinstance(error, OSError):
        return error.strerror or type(error).__name__
    return type(error).__name__
