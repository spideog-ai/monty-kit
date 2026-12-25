"""The monty command line: pair, join, revoke, unpair and eval."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

from monty import doctor, nodes
from monty.core import pairing
from monty.core.certs import fingerprint_sha256
from monty.core.config import ConfigError, MontyConfig, load_config
from monty.core.tokens import TokenError, load_token
from monty.evals.score import (
    EvalError,
    PresetScore,
    format_score,
    load_prompts,
    load_transcript,
    preset_ids,
    score_transcript,
)
from monty.fleet.registry import Registry, RegistryError
from monty.fleet.revoke import revoke_worker
from monty.hw.join import JoinError, join
from monty.hw.unpaired import set_unpaired

DEFAULT_CONFIG_PATH = "/etc/monty/monty.toml"
WORKER_SERVICE = "monty-hw"
FLEET_CREDENTIAL = "monty-fleet-token"
RESTART_TIMEOUT_SECONDS = 30
WRAPPER_RESTARTS_ENV = "MONTY_WRAPPER_RESTARTS"


class CliError(Exception):
    pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="monty")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH)
    commands = parser.add_subparsers(dest="command", required=True)
    pair = commands.add_parser("pair", help="print a one-time code on the hub")
    pair.add_argument("--replace", metavar="NAME")
    joining = commands.add_parser("join", help="pair this worker with a hub")
    joining.add_argument("hub")
    joining.add_argument("code", nargs="+")
    joining.add_argument("--name", required=True)
    joining.add_argument("--url")
    joining.add_argument("--replace", action="store_true")
    revoke = commands.add_parser("revoke", help="revoke a worker on the hub")
    revoke.add_argument("name")
    revoke.add_argument(
        "--force",
        action="store_true",
        help="drop revoking records without contacting the worker",
    )
    nodes_command = commands.add_parser("nodes", help="list the fleet's workers")
    nodes_command.add_argument("--json", action="store_true")
    check = commands.add_parser("doctor", help="check this machine's safety settings")
    check.add_argument("--openclaw", default=doctor.DEFAULT_OPENCLAW_PATH)
    check.add_argument(
        "--env-file", help="KEY=VALUE lines that override the process environment"
    )
    commands.add_parser("unpair", help="make this worker refuse every request")
    scoring = commands.add_parser("eval", help="score a captured transcript")
    scoring.add_argument("--transcript", action="append", required=True, metavar="PATH")
    scoring.add_argument("--prompts", default="evals/prompts.json")
    scoring.add_argument("--presets-dir", default="hub/openclaw")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    if arguments.command == "eval":
        return _eval_main(arguments)
    try:
        config = load_config(arguments.config)
        return _run(arguments, config)
    except (
        CliError,
        ConfigError,
        JoinError,
        pairing.CodeError,
        RegistryError,
        TokenError,
        nodes.FleetUnreachable,
    ) as e:
        print(f"monty: {e}", file=sys.stderr)
        return 1


def _run(arguments: argparse.Namespace, config: MontyConfig) -> int:
    match arguments.command:
        case "pair":
            return _pair(config, arguments.replace)
        case "join":
            return _join(config, arguments)
        case "revoke":
            return _revoke(config, arguments.name, arguments.force)
        case "nodes":
            return _nodes(config, arguments.json)
        case "doctor":
            return _doctor(config, arguments)
        case _:
            set_unpaired(Path(config.hw.server.unpaired_file))
            print("unpaired: this worker now refuses every request")
            return 0


def _pair(config: MontyConfig, replace_name: str | None) -> int:
    if replace_name is not None and not pairing.valid_name(replace_name):
        raise CliError("the name must be 1 to 32 characters of a-z, 0-9 and -")
    code = pairing.generate_code()
    store = pairing.ActiveCodeStore(Path(config.fleet.pairing_dir) / "active.json")
    store.issue(code, replace_name, now=time.time())
    minutes = pairing.CODE_TTL_SECONDS // 60
    print(f"Type this on the worker within {minutes} minutes:\n")
    print(code)
    if replace_name is not None:
        print(f"\nThis code can only replace {replace_name}: add --replace to join.")
    return 0


def _join(config: MontyConfig, arguments: argparse.Namespace) -> int:
    server = config.hw.server
    if server.token_file is None:
        raise CliError("set [hw.server] token_file")
    if server.cert_file is None:
        raise CliError("set [hw.server] cert_file")
    pairing.check_code(" ".join(arguments.code))
    try:
        worker_fp = fingerprint_sha256(Path(server.cert_file).read_bytes())
    except OSError as error:
        raise CliError(f"cannot read the worker certificate: {error}") from error
    url = arguments.url or f"https://{arguments.name}.local:{server.port}"
    if urlsplit(url).scheme != "https":
        raise CliError("the worker URL must start with https://")
    hub_fp = asyncio.run(
        join(
            arguments.hub,
            " ".join(arguments.code),
            name=arguments.name,
            url=url,
            worker_fp=worker_fp,
            token_file=Path(server.token_file),
            hub_fp_file=Path(server.hub_fp_file),
            unpaired_file=Path(server.unpaired_file),
            replace=arguments.replace,
            restart=_restart_worker,
        )
    )
    print(f"paired with the hub whose certificate is {hub_fp}")
    return 0


def _restart_worker() -> None:
    if os.environ.get(WRAPPER_RESTARTS_ENV) == "1":
        return
    try:
        subprocess.run(
            ["systemctl", "restart", WORKER_SERVICE],
            check=True,
            timeout=RESTART_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        print(
            f"restart {WORKER_SERVICE} yourself to load the new token", file=sys.stderr
        )


def _revoke(config: MontyConfig, name: str, force: bool) -> int:
    registry = Registry(Path(config.fleet.registry_file))
    if force:
        return _force_revoke(registry, name)
    if asyncio.run(revoke_worker(registry, name)):
        print(f"{name} has forgotten the hub and is removed")
        return 0
    print(
        f"{name} is marked revoking; it could not be reached and will be retried",
        file=sys.stderr,
    )
    return 1


def _nodes(config: MontyConfig, as_json: bool) -> int:
    fleet = config.fleet
    token = load_token(fleet.mcp_token_file, credential=FLEET_CREDENTIAL)
    url = nodes.fleet_url(fleet.mcp_host, fleet.mcp_port)
    workers = asyncio.run(nodes.fetch_workers(url, token))
    if as_json:
        print(json.dumps(workers, indent=2))
    else:
        print(nodes.render_table(workers, time.time()))
    return 0


def _doctor(config: MontyConfig, arguments: argparse.Namespace) -> int:
    findings = doctor.run_doctor(
        Path(arguments.openclaw).expanduser(),
        None if arguments.env_file is None else Path(arguments.env_file),
        config,
        os.environ,
    )
    for finding in findings:
        print(finding.render())
    if not findings:
        print("no problems found")
    return 1 if findings else 0


def _force_revoke(registry: Registry, name: str) -> int:
    dropped = registry.drop_revoking(name)
    if not dropped:
        raise CliError(
            f"no revoking record named {name}; run monty revoke {name} first"
        )
    for record in dropped:
        print(f"dropped {record.name} ({record.url}) without contacting the worker")
    return 0


def _eval_main(arguments: argparse.Namespace) -> int:
    try:
        return _eval(arguments)
    except EvalError as error:
        print(f"monty: {error}", file=sys.stderr)
        return 1


def _eval(arguments: argparse.Namespace) -> int:
    prompts = arguments.prompts
    presets_dir = arguments.presets_dir
    transcripts = arguments.transcript
    if not isinstance(prompts, str) or not isinstance(presets_dir, str):
        raise EvalError("prompts and presets-dir must be paths")
    cases = load_prompts(prompts)
    known = preset_ids(presets_dir)
    seen: set[str] = set()
    scores: list[PresetScore] = []
    for raw in _transcript_paths(transcripts):
        transcript = load_transcript(raw)
        if transcript.preset not in known:
            raise EvalError(f"unknown preset {transcript.preset}")
        if transcript.preset in seen:
            raise EvalError(f"two transcripts for preset {transcript.preset}")
        seen.add(transcript.preset)
        scores.append(score_transcript(cases, transcript))
    scores.sort(key=_by_preset)
    for score in scores:
        print(format_score(score))
    if all(score.passed for score in scores):
        return 0
    return 1


def _by_preset(score: PresetScore) -> str:
    return score.preset


def _transcript_paths(value: object) -> list[str]:
    if not isinstance(value, list) or not value:
        raise EvalError("pass at least one --transcript")
    paths: list[str] = []
    for item in cast("list[object]", value):
        if not isinstance(item, str):
            raise EvalError("transcript path must be a string")
        paths.append(item)
    return paths


if __name__ == "__main__":
    sys.exit(main())
