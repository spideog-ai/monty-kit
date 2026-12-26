import copy
import hmac
import json
import os
import pwd
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest

from monty import cli, doctor
from monty.core.config import (
    FleetConfig,
    HooksConfig,
    HwConfig,
    MontyConfig,
    OutputPin,
    ServerConfig,
)

OPENCLAW_DIR = Path(__file__).resolve().parents[2] / "hub" / "openclaw"
HOOKS_SECRET = "hooks-secret-aaaaaaaaaaaaaaaa"
GATEWAY_SECRET = "gateway-secret-bbbbbbbbbbbbbbb"
FLEET_SECRET = "fleet-secret-cccccccccccccccccc"
PRIVATE_FILE_SLUGS = [
    "fleet-key",
    "mcp-token",
    "registry",
    "hw-key",
    "hw-token",
    "active-codes",
    "hooks-token",
]
REQUIRED_FILE_SLUGS = ["fleet-key", "mcp-token"]


@dataclass
class World:
    root: Path
    openclaw: dict[str, Any]
    environ: dict[str, str]
    config: MontyConfig
    openclaw_text: str | None = None
    env_file: Path | None = None
    uid_offset: int = 0
    extra_secrets: list[str] = field(default_factory=lambda: [])

    def path(self, slug: str) -> Path:
        return self.root / slug

    def run(self) -> list[doctor.Finding]:
        openclaw_path = self.root / "openclaw.json"
        if self.openclaw_text is None:
            openclaw_path.write_text(json.dumps(self.openclaw))
        else:
            openclaw_path.write_text(self.openclaw_text)
        return doctor.run_doctor(
            openclaw_path=openclaw_path,
            env_file=self.env_file,
            config=self.config,
            environ=self.environ,
            uid=os.getuid() + self.uid_offset,
        )

    def set_fleet(self, **changes: Any) -> None:
        self.config = replace(self.config, fleet=replace(self.config.fleet, **changes))

    def set_server(self, **changes: Any) -> None:
        server = replace(self.config.hw.server, **changes)
        self.config = replace(self.config, hw=replace(self.config.hw, server=server))


@pytest.fixture
def world(tmp_path: Path) -> World:
    for slug in PRIVATE_FILE_SLUGS:
        path = tmp_path / slug
        path.write_text("x")
        path.chmod(0o600)
    config = MontyConfig(
        hw=HwConfig(
            outputs=(OutputPin(pin=17, name="lamp", max_on_seconds=30.0),),
            server=ServerConfig(
                key_file=str(tmp_path / "hw-key"),
                token_file=str(tmp_path / "hw-token"),
            ),
        ),
        fleet=FleetConfig(
            key_file=str(tmp_path / "fleet-key"),
            mcp_token_file=str(tmp_path / "mcp-token"),
            registry_file=str(tmp_path / "registry"),
            pairing_dir=str(tmp_path / "pairing"),
            hooks=HooksConfig(token_file=str(tmp_path / "hooks-token")),
        ),
    )
    (tmp_path / "pairing").mkdir()
    (tmp_path / "active-codes").rename(tmp_path / "pairing" / "active.json")
    return World(
        root=tmp_path,
        openclaw=json.loads((OPENCLAW_DIR / "openclaw.json").read_text()),
        environ={
            "MONTY_HOOKS_TOKEN": HOOKS_SECRET,
            "OPENCLAW_GATEWAY_TOKEN": GATEWAY_SECRET,
            "MONTY_FLEET_TOKEN": FLEET_SECRET,
        },
        config=config,
    )


def active_codes(world: World) -> Path:
    return world.root / "pairing" / "active.json"


def private_path(world: World, slug: str) -> Path:
    return active_codes(world) if slug == "active-codes" else world.path(slug)


def edit(change: Callable[[dict[str, Any]], object]) -> Callable[[World], None]:
    def apply(world: World) -> None:
        change(world.openclaw)

    return apply


def chmod_private(slug: str, mode: int) -> Callable[[World], None]:
    def apply(world: World) -> None:
        private_path(world, slug).chmod(mode)

    return apply


def remove_private(slug: str) -> Callable[[World], None]:
    def apply(world: World) -> None:
        private_path(world, slug).unlink()

    return apply


def public_hooks_url(world: World) -> None:
    hooks = replace(world.config.fleet.hooks, url="http://hub.local:18789/hooks/agent")
    world.set_fleet(hooks=hooks)


def unset_token_file(world: World) -> None:
    world.set_fleet(mcp_token_file=None)


def set_hooks_to_gateway_value(world: World) -> None:
    world.environ["MONTY_HOOKS_TOKEN"] = GATEWAY_SECRET


def remove_environ(name: str) -> Callable[[World], None]:
    def apply(world: World) -> None:
        del world.environ[name]

    return apply


def blank_hooks_var(world: World) -> None:
    world.environ["MONTY_HOOKS_TOKEN"] = ""


def delete_hooks_token(world: World) -> None:
    del world.openclaw["hooks"]["token"]


def break_openclaw_json(world: World) -> None:
    world.openclaw_text = "{not json"


def point_env_file_nowhere(world: World) -> None:
    world.env_file = world.root / "absent.env"


def unbounded_output(world: World) -> None:
    outputs = (OutputPin(pin=17, name="lamp", max_on_seconds=0.0),)
    world.config = replace(world.config, hw=replace(world.config.hw, outputs=outputs))


def public_mcp_host(world: World) -> None:
    world.set_fleet(mcp_host="0.0.0.0")


CASES: dict[str, Callable[[World], None]] = {
    "openclaw-auto-update": edit(lambda c: c["update"]["auto"].update(enabled=True)),
    "openclaw-update-check": edit(lambda c: c["update"].update(checkOnStart=True)),
    "openclaw-exec": edit(lambda c: c["tools"]["exec"].update(mode="full")),
    "openclaw-bundled-skills": edit(lambda c: c["skills"].update(allowBundled=["x"])),
    "openclaw-skill-archives": edit(
        lambda c: c["skills"]["install"].update(allowUploadedArchives=True)
    ),
    "openclaw-clawhub": edit(
        lambda c: c["gateway"]["controlUi"]["experimental"].update(customPlugins=True)
    ),
    "openclaw-gateway-bind": edit(lambda c: c["gateway"].update(bind="lan")),
    "openclaw-hooks-policy": edit(
        lambda c: c["hooks"].update(allowRequestSessionKey=True)
    ),
    "openclaw-hooks-agents": edit(
        lambda c: c["hooks"].update(allowedAgentIds=["main", "other"])
    ),
    "openclaw-fleet-endpoint": edit(
        lambda c: c["mcp"]["servers"]["monty-fleet"].update(
            url="http://0.0.0.0:8766/mcp"
        )
    ),
    "openclaw-literal-secret": edit(
        lambda c: c["mcp"]["servers"]["monty-fleet"]["headers"].update(
            Authorization="Bearer hunter2hunter2"
        )
    ),
    "openclaw-config-unreadable": break_openclaw_json,
    "env-file-unreadable": point_env_file_nowhere,
    "hooks-token-unset": remove_environ("MONTY_HOOKS_TOKEN"),
    "gateway-token-unset": remove_environ("OPENCLAW_GATEWAY_TOKEN"),
    "tokens-equal": set_hooks_to_gateway_value,
    "fleet-mcp-host": public_mcp_host,
    "fleet-mcp-token-unset": unset_token_file,
    "fleet-hooks-url": public_hooks_url,
    "hw-output-max-on": unbounded_output,
    **{f"file-mode-{slug}": chmod_private(slug, 0o644) for slug in PRIVATE_FILE_SLUGS},
    **{f"file-missing-{slug}": remove_private(slug) for slug in REQUIRED_FILE_SLUGS},
}


def test_the_fixture_world_has_no_findings(world: World) -> None:
    assert world.run() == []


def test_every_check_id_has_a_case() -> None:
    assert set(CASES) == set(doctor.CHECK_IDS)


@pytest.mark.parametrize("check_id", sorted(CASES))
def test_each_unsafe_setting_fires_only_its_own_check(
    world: World, check_id: str
) -> None:
    CASES[check_id](world)
    assert {finding.id for finding in world.run()} == {check_id}


@pytest.mark.parametrize(
    "slug", ["registry", "hw-key", "hw-token", "active-codes", "hooks-token"]
)
def test_a_missing_optional_private_file_is_not_a_finding(
    world: World, slug: str
) -> None:
    private_path(world, slug).unlink()
    assert world.run() == []


def test_a_wrong_owner_fires_the_mode_check_of_every_existing_file(
    world: World,
) -> None:
    world.uid_offset = 1
    ids = {finding.id for finding in world.run()}
    assert ids == {f"file-mode-{item}" for item in PRIVATE_FILE_SLUGS}


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o700, 0o400])
def test_only_mode_0600_passes(world: World, mode: int) -> None:
    world.path("fleet-key").chmod(mode)
    assert {finding.id for finding in world.run()} == {"file-mode-fleet-key"}


def test_a_missing_mcp_token_var_names_the_variable_not_a_value(world: World) -> None:
    del world.environ["MONTY_HOOKS_TOKEN"]
    (finding,) = world.run()
    assert "MONTY_HOOKS_TOKEN" in finding.problem
    assert finding.render().startswith("FAIL hooks-token-unset: ")
    assert " -> " in finding.render()


def test_blank_token_variable_counts_as_unset(world: World) -> None:
    blank_hooks_var(world)
    assert {finding.id for finding in world.run()} == {"hooks-token-unset"}


def test_missing_hooks_token_setting_is_a_finding(world: World) -> None:
    delete_hooks_token(world)
    assert "hooks-token-unset" in {finding.id for finding in world.run()}


def test_missing_openclaw_file_is_a_finding(world: World) -> None:
    openclaw_path = world.root / "openclaw.json"
    findings = doctor.run_doctor(
        openclaw_path=openclaw_path,
        env_file=None,
        config=world.config,
        environ=world.environ,
        uid=os.getuid(),
    )
    assert {finding.id for finding in findings} == {"openclaw-config-unreadable"}


def test_env_file_supplies_tokens_the_process_lacks(world: World) -> None:
    world.environ.clear()
    world.env_file = world.root / "hub.env"
    world.env_file.write_text(
        "# comment\n\n"
        f"MONTY_HOOKS_TOKEN={HOOKS_SECRET}\n"
        f'OPENCLAW_GATEWAY_TOKEN="{GATEWAY_SECRET}"\n'
        f"export MONTY_FLEET_TOKEN='{FLEET_SECRET}'\n"
    )
    assert world.run() == []


def test_env_file_equal_tokens_are_caught(world: World) -> None:
    world.environ.clear()
    world.env_file = world.root / "hub.env"
    world.env_file.write_text(
        f"MONTY_HOOKS_TOKEN={HOOKS_SECRET}\nOPENCLAW_GATEWAY_TOKEN={HOOKS_SECRET}\n"
    )
    assert {finding.id for finding in world.run()} == {"tokens-equal"}


def test_tokens_are_compared_with_compare_digest(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    compared: list[tuple[bytes, bytes]] = []
    real = hmac.compare_digest

    def spy(left: bytes, right: bytes) -> bool:
        compared.append((left, right))
        return real(left, right)

    monkeypatch.setattr("monty.doctor.hmac.compare_digest", spy)
    world.run()
    assert (HOOKS_SECRET.encode(), GATEWAY_SECRET.encode()) in compared or (
        GATEWAY_SECRET.encode(),
        HOOKS_SECRET.encode(),
    ) in compared


@pytest.mark.parametrize("name", ["openclaw.json", "openclaw.scaleway.json"])
def test_shipped_configs_pass_with_a_matching_environment(
    world: World, name: str
) -> None:
    world.openclaw = json.loads((OPENCLAW_DIR / name).read_text())
    assert world.run() == []


@pytest.mark.parametrize("name", ["openclaw.json", "openclaw.scaleway.json"])
def test_shipped_configs_deny_web_and_browser_tools(name: str) -> None:
    shipped = json.loads((OPENCLAW_DIR / name).read_text())
    assert shipped["tools"]["deny"] == ["group:web", "browser", "nodes"]
    assert shipped["tools"]["allow"] == [
        "bundle-mcp",
        "message",
        "read",
        "view_image",
        "automations",
    ]
    assert "discord" in shipped["plugins"]["allow"]
    assert shipped["tools"]["web"]["search"] == {"enabled": False}


def test_violations_for_the_shipped_config_are_empty() -> None:
    shipped = json.loads((OPENCLAW_DIR / "openclaw.json").read_text())
    assert doctor.violations(shipped) == []
    mutated = copy.deepcopy(shipped)
    mutated["gateway"]["bind"] = "lan"
    assert doctor.violations(mutated) == ["gateway not on loopback"]


def test_the_check_is_read_only(world: World) -> None:
    world.path("fleet-key").chmod(0o644)
    world.run()

    def snapshot() -> dict[Path, tuple[int, int, bytes]]:
        return {
            path: (path.stat().st_mode, path.stat().st_mtime_ns, path.read_bytes())
            for path in world.root.rglob("*")
            if path.is_file() and path.name != "openclaw.json"
        }

    before = snapshot()
    world.run()
    assert snapshot() == before


def write_config_toml(world: World) -> Path:
    path = world.root / "monty.toml"
    fleet = world.config.fleet
    server = world.config.hw.server
    path.write_text(
        f"""
[fleet]
key_file = "{fleet.key_file}"
mcp_token_file = "{fleet.mcp_token_file}"
registry_file = "{fleet.registry_file}"
pairing_dir = "{fleet.pairing_dir}"

[hw.outputs.17]
name = "lamp"
max_on_seconds = 30

[hw.server]
key_file = "{server.key_file}"
token_file = "{server.token_file}"
"""
    )
    return path


def doctor_command(world: World, *extra: str) -> list[str]:
    openclaw_path = world.root / "openclaw.json"
    openclaw_path.write_text(json.dumps(world.openclaw))
    return [
        "--config",
        str(write_config_toml(world)),
        "doctor",
        "--openclaw",
        str(openclaw_path),
        *extra,
    ]


def test_cli_doctor_reports_no_problems(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name, value in world.environ.items():
        monkeypatch.setenv(name, value)
    assert cli.main(doctor_command(world)) == 0
    assert capsys.readouterr().out.strip() == "no problems found"


def test_cli_doctor_exits_one_and_never_prints_a_secret(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    literal = "sk-or-v1-abcdef0123456789literal"
    provider = next(iter(world.openclaw["models"]["providers"].values()))
    provider["apiKey"] = literal
    world.openclaw["hooks"]["token"] = "${MONTY_HOOKS_TOKEN}"
    world.environ["MONTY_HOOKS_TOKEN"] = GATEWAY_SECRET
    for name, value in world.environ.items():
        monkeypatch.setenv(name, value)
    world.path("fleet-key").chmod(0o644)
    assert cli.main(doctor_command(world)) == 1
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert "FAIL openclaw-literal-secret: " in output
    assert "FAIL tokens-equal: " in output
    assert "FAIL file-mode-fleet-key: " in output
    for secret in (literal, HOOKS_SECRET, GATEWAY_SECRET, FLEET_SECRET):
        assert secret not in output


def test_cli_doctor_takes_an_env_file(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name in world.environ:
        monkeypatch.delenv(name, raising=False)
    env_file = world.root / "hub.env"
    env_file.write_text(
        "\n".join(f"{name}={value}" for name, value in world.environ.items())
    )
    assert cli.main(doctor_command(world, "--env-file", str(env_file))) == 0
    assert capsys.readouterr().out.strip() == "no problems found"


def test_a_worker_config_without_fleet_has_no_mcp_token_finding(world: World) -> None:
    world.set_fleet(key_file=None, cert_file=None, mcp_token_file=None)
    assert "fleet-mcp-token-unset" not in {f.id for f in world.run()}


def test_a_hub_config_without_the_mcp_token_still_fires(world: World) -> None:
    world.set_fleet(mcp_token_file=None)
    assert "fleet-mcp-token-unset" in {f.id for f in world.run()}


@pytest.mark.parametrize(
    ("content", "expected"),
    [(None, set()), ("{broken", {"openclaw-config-unreadable"})],
)
def test_a_worker_needs_no_openclaw_config_but_a_broken_one_is_reported(
    world: World, content: str | None, expected: set[str]
) -> None:
    world.set_fleet(key_file=None, cert_file=None, mcp_token_file=None)
    openclaw_path = world.root / "openclaw.json"
    if content is not None:
        openclaw_path.write_text(content)
    findings = doctor.run_doctor(
        openclaw_path=openclaw_path,
        env_file=None,
        config=world.config,
        environ={},
        uid=os.getuid(),
    )
    assert {finding.id for finding in findings} == expected


def test_root_expects_the_service_user_to_own_the_private_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Entry:
        pw_uid = 999

    monkeypatch.setattr(os, "getuid", lambda: 0)
    monkeypatch.setattr(pwd, "getpwnam", lambda name: Entry())
    assert doctor.expected_owner_uid() == 999


def test_root_without_a_service_user_expects_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(name: str) -> object:
        raise KeyError(name)

    monkeypatch.setattr(os, "getuid", lambda: 0)
    monkeypatch.setattr(pwd, "getpwnam", missing)
    assert doctor.expected_owner_uid() == 0


def test_a_normal_user_expects_their_own_uid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "getuid", lambda: 1234)
    assert doctor.expected_owner_uid() == 1234
