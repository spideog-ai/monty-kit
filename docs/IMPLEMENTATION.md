# monty-kit v0.1 implementation

This file turns [PLAN.md](PLAN.md) into work that agents can build in batches. Every batch is small enough to finish in one session and ends in one pull request. If a session is cut off partway through a batch, the checkpoint protocol below says exactly where to pick up.

Status lives in [progress.md](progress.md). This file changes only when the plan does.

## Rules every agent follows

These rules come first because breaking them cannot be undone.

1. **Identity.** Commit only as **spideog**. Never write a personal name, personal email address or personal accounts into a tracked file, commit, commit message, branch name, PR, issue, log or screenshot. Commits are authored as `spideog <370510145+spideog-ai@users.noreply.github.com>`, with `TZ=UTC`. `gh` must be logged in as `spideog-ai`. The deny-list is in `docs/private/redaction-terms.txt`, which is never committed. A private identity guard next to it runs on every commit, and `docs/private/identity-guard.sh full` runs before every ship. [AGENTS.md](../AGENTS.md) holds the full rule.
2. **`docs/private/` never leaves the machine.** It holds the maintainer's working plan, the checkpoint and agent briefs. It is gitignored. Public docs are written from it and redacted.
3. **No hostnames, Wi-Fi names, IP addresses or Tailscale names** in code, tests, fixtures, logs or screenshots. Use `hub.local`, `worker-1.local` and documentation ranges (`192.0.2.0/24`).
4. **Real hardware is the maintainer's job.** Agents write the code, tests and gate checklists. The maintainer flashes cards, wires parts and runs the gates.

## The team

Every agent has a name, so a batch log can say who did what and a session can message an agent again later. Spawn each agent with its name and the batch, for example `bram-m2-3`. Agent names allow only letters, digits, `-` and `_`.

| Name | Role | Agent type and model | Does | Never does |
| --- | --- | --- | --- | --- |
| **Timothy** | Chief of staff, the orchestrator | Main session, Opus | Picks the next batch, writes each brief and its *done when*, routes work, judges results, keeps the checkpoint, ships through `/gstack-ship`, asks the maintainer for decisions | Writes feature code beyond a quick edit |
| **Rosa** | Researcher | `researcher`, Opus | Spikes and investigations: OpenClaw config, MCP SDK behaviour, picamera2 and gpiozero APIs, cloud-init. Returns a conclusion and the sources behind it. | Edits files |
| **Bram** | Builder | `builder`, Sonnet | Carries out one written brief: code, tests, scripts. Returns DONE or BLOCKED with proof. | Plans, chooses between designs, commits |
| **Cass** | Checker | `checker`, Sonnet | Re-runs Bram's proof in a fresh context and checks the brief's *done when*. Returns PASS or FAIL. | Fixes anything |
| **Ezra** | Scout | `Explore` | Read-only sweeps across the repo or an installed package ("where does OpenClaw read MCP config?") | Reviews or edits |
| **Sid** | Simplifier | `code-simplifier` | One cleanup pass on a batch's diff before it ships, for batches over about 300 lines | Changes behaviour |

The maintainer is not an agent. Timothy parks and asks the maintainer whenever a step needs hardware, money, a secret, a public post, or an irreversible git operation such as a force-push or a merge.

### How a batch runs

1. Timothy reads `progress.md` and `docs/private/checkpoint.md`, picks the next batch and writes its brief to `docs/private/briefs/<batch>-<agent>.md`.
2. If the batch has unknowns, Rosa answers them first. Her conclusion goes into the brief.
3. Bram builds from the brief on branch `m<milestone>/<batch>-<slug>`.
4. Cass checks Bram's proof against the brief's *done when*. A FAIL goes back to Bram once. A second FAIL stops the batch: Timothy writes down what happened and asks the maintainer.
5. Sid simplifies large diffs. Cass checks again afterwards.
6. Timothy updates `progress.md` on the branch, runs `docs/private/identity-guard.sh full`, and ships with `/gstack-ship`, which opens one PR per batch.
7. The maintainer reviews and merges. Agents never merge.

## Checkpoints: surviving a cut-off

A rate limit or a crash gives no warning, so the checkpoint is written **before** each step, not after it.

| File | Tracked | Holds | Written by |
| --- | --- | --- | --- |
| `docs/progress.md` | Yes, updated in each batch's PR | One row per batch: status, PR link, gate results | Timothy, at the end of each batch |
| `docs/private/checkpoint.md` | No | The batch in progress, its branch, each step's state, agents in flight with their brief paths, the last proof, the next action | Timothy, before and after every step |
| `docs/private/briefs/*.md` | No | Every brief, word for word, so a lost agent can be spawned again with the same instructions | Timothy, before each spawn |

The checkpoint stays private because notes written mid-batch can contain local details such as hostnames and paths.

`docs/private/checkpoint.md` format:

```markdown
# Checkpoint
updated: 2026-12-29T14:05Z
batch: M2.3 GPIO tools
branch: m2/2.3-gpio-tools
status: building            # planning | researching | building | checking | simplifying | shipping | blocked

## Steps
- [x] brief written: docs/private/briefs/M2.3-bram.md
- [x] rosa-m2-3: gpiozero MockFactory pin numbering (answer in brief)
- [ ] bram-m2-3: in flight since 13:40Z
- [ ] cass-m2-3
- [ ] ship

## Last proof
uv run pytest tests/unit/hw/test_gpio.py: 14 passed

## Next action
Check whether bram-m2-3 finished: git status on the branch, run its done-when command.

## Notes
```

To resume after a cut-off:

1. Read `docs/private/checkpoint.md`, then `docs/progress.md`.
2. Check out the branch it names. Run `git status` and `git log --oneline main..` to see what got written.
3. For an agent that was in flight: if its files changed, run the brief's *done when* command. Passing means hand it to Cass. Failing, or no changes at all, means spawn the agent again from the saved brief. Tell it what already exists.
4. Carry on from **Next action**. Never start a new batch while the checkpoint shows one unfinished.

## Technical decisions

These settle the open implementation questions in the plan. Changing one takes an ADR in `docs/adr/`.

| Area | Decision | Why |
| --- | --- | --- |
| Language | Python 3.13, the system Python on Raspberry Pi OS Trixie | gpiozero, picamera2 and smbus2 are Python, and the Pi ships 3.13 |
| Packaging | One `monty` package built with `uv`, locked by `uv.lock`, licensed Apache-2.0 | One codebase for workers, hub and CLI. Fewest parts. |
| Runtime venv on a Pi | `uv venv --system-site-packages` | picamera2, libcamera and lgpio come from apt (`python3-picamera2`, `python3-lgpio`). Pip cannot build them. |
| MCP | The official `mcp` Python SDK (FastMCP), pinned to one version | Typed tools come from type hints. It supports Streamable HTTP and stdio. |
| Worker server (`monty-hw`) | Stateless MCP over Streamable HTTP on port 8765, served by uvicorn over TLS with a self-signed certificate made at install. A bearer token is required on every call. | As in the plan. The hub pins the certificate, so no CA is needed. |
| Hub link (`monty-fleet`) | A systemd service holding the worker registry, heartbeats every 15 s (offline after 60 s, so an unplugged worker is reported within 2 minutes), the pairing endpoint (port 8767, on the LAN) and event intake. It serves MCP to OpenClaw on `127.0.0.1:8766`. | **Change from the plan, to confirm in M1.3.** Watchers and offline alerts need a process that is always running. A stdio server that OpenClaw starts lives and dies with OpenClaw sessions. |
| Pinning | The hub stores the SHA-256 of each worker's certificate at pairing and checks it on every connection, with `httpx` and a custom verifier | No CA to run |
| Pairing | `monty pair` on the hub shows a 6-word one-time code that expires after 10 minutes. `monty join hub.local <code>` on the worker swaps certificate fingerprints and a per-worker token, authenticated with the code. | Works like a k3s join token. Nothing extra to run. |
| CLI | `monty` with subcommands `nodes`, `doctor`, `pair`, `join`, `revoke`, `uninstall`, built on stdlib `argparse` | No dependencies, important on 512MB boards |
| Config | `/etc/monty/monty.toml`, read with stdlib `tomllib`. Secrets go through `systemd-creds` (`LoadCredentialEncrypted=`). | Built into the OS |
| Hardware tests | gpiozero `MockFactory`, a fake `SMBus`, and a fake camera behind a `Camera` protocol | Runs in CI with no Pi |
| Lint and types | `ruff check`, `ruff format --check`, `pyright` (strict on `src/monty`) | Fast. One tool each. |
| Installer | `install/install.sh` in bash, checked with `shellcheck`. It installs the hub or the worker as systemd units. CI runs it in a `--dry-run` mode inside a `debian:trixie` arm64 container. | Works on stock Pi OS Lite. Docker is not needed. |
| OpenClaw | One pinned version in `hub/openclaw/VERSION`, installed with npm under Node 24 LTS. Auto-update off, exec approvals set to allowlist, no ClawHub skills. | As in the plan |
| Recipes | `recipes/<name>/`, each a prompt file plus a README. The installer copies them into the OpenClaw workspace. | Recipes ship in the repo, never from ClawHub |
| CI | GitHub Actions on `ubuntu-24.04-arm`: lint, types, unit, contract and security tests, shellcheck, installer dry run | Builds natively on arm64 |
| Release | A tag triggers `release.yml`: a wheel and installer tarball, `SHA256SUMS`, and artifact attestations | As in the plan |

### Directory layout

```text
monty-kit/
├── AGENTS.md                  rules for every agent (CLAUDE.md points here)
├── CLAUDE.md
├── LICENSE
├── README.md
├── pyproject.toml
├── uv.lock
├── src/monty/
│   ├── core/                  config, tokens, certificates, pinning, pairing protocol
│   ├── hw/                    monty-hw worker server
│   │   ├── server.py
│   │   ├── allowlist.py       pin allowlist and maximum on-time
│   │   ├── tools/             system.py, gpio.py, env.py (BME280), camera.py
│   │   └── watchers/          motion, threshold and health events sent to the hub
│   ├── fleet/                 monty-fleet hub service
│   │   ├── service.py
│   │   ├── registry.py
│   │   ├── client.py          pinned HTTPS client for workers
│   │   ├── pairing.py
│   │   └── events.py          event intake, then wakes the agent
│   └── cli/                   monty nodes | doctor | pair | join | revoke | uninstall
├── tests/
│   ├── unit/
│   ├── contract/              list tools, call each with good and bad input
│   └── security/              no token, wrong certificate, pin off the allowlist, max on-time, no shell tool
├── evals/                     20 scripted recipe prompts per model preset, plus a runner
├── install/
│   ├── install.sh
│   ├── uninstall.sh
│   ├── systemd/               monty-hw.service, monty-fleet.service
│   └── cloud-init/            user-data.example
├── hub/openclaw/              VERSION, config template, model presets
├── recipes/                   fleet-check, camera, sensor-switch, two-pi-relay
├── scripts/                   developer and release helpers
├── .github/workflows/         ci.yml, release.yml
└── docs/
    ├── PLAN.md                public edition of the plan
    ├── IMPLEMENTATION.md      this file
    ├── progress.md
    ├── adr/
    ├── gates/                 G1 to G5 checklists the maintainer runs on hardware
    └── private/               gitignored: working plan, checkpoint, briefs, identity guard
```

## Milestones

Six milestones lead to v0.1.0. M1 to M4 each end at a gate from the plan (G1 to G5). M0 sets up the repo before G1, and M5 ends at the v0.1.0 tag. Each batch inside it is one PR. Batches marked **(maintainer)** need hardware or a decision, and agents only prepare them.

### M0: Foundation (Fri 18 to Sat 19 Dec)

Done when CI is green on `main` and the identity guard blocks a bad commit.

| Batch | Goal | Owner | Done when |
| --- | --- | --- | --- |
| M0.1 | Identity guard, AGENTS.md, this file, progress.md, public PLAN.md | Timothy, Bram, Cass | `docs/private/identity-guard.sh full` passes. The hooks reject a deny-listed term in a throwaway clone. |
| M0.2 | `pyproject.toml` with uv, the `src/monty` skeleton, ruff, pyright, pytest, LICENSE, `ci.yml` | Bram, Cass | `uv run pytest` passes with one smoke test, and CI is green on the PR |
| M0.3 | Order parts: camera, BME280, PIR, relay | **(maintainer)** | Order placed by Sat 19 Dec |

### M1: Spike and hub (to G1, Tue 22 Dec)

Done when G1 passes. The agent on the Pi 5 hub answers in chat through the default model and calls a test MCP tool, and `openclaw security audit` reports no failures.

| Batch | Goal | Owner | Done when |
| --- | --- | --- | --- |
| M1.1 | Pick the OpenClaw version. Write `hub/openclaw/` config: model presets, MCP server entry, exec allowlist, auto-update off. | Rosa, then Bram | The config passes OpenClaw's own validation on a dev machine |
| M1.2 | A `monty-hw` stub with one `ping` tool over Streamable HTTP | Bram, Cass | `tests/contract` lists and calls `ping` over HTTP |
| M1.3 | Spike: how an outside event wakes the OpenClaw agent, and whether a stdio MCP server stays alive between sessions. Write ADR-0001 (event wake-up) and ADR-0002 (how monty-fleet is hosted). | Rosa | The ADRs cite OpenClaw docs or source, and the maintainer accepts them |
| M1.4 | Spikes: cloud-init `runcmd` on Trixie, and a vision preset | Rosa | ADR-0003 and ADR-0004 written, or the plan's fallbacks chosen |
| M1.5 | Run G1 on the hub, following `docs/gates/G1.md` | **(maintainer)** | G1 recorded in progress.md |

### M2: Hardware tools (to G2, Tue 29 Dec)

Done when G2 passes. On one Pi, the agent reads the BME280, switches an LED and sends a photo to the chat, all through monty-hw.

| Batch | Goal | Owner | Done when |
| --- | --- | --- | --- |
| M2.1 | System tools: temperature and throttling (vcgencmd), disk, uptime, memory. They need no parts, so they come first. | Bram, Cass | Unit tests with faked command output pass |
| M2.2 | Pin allowlist and maximum on-time, in `hw/allowlist.py` and config | Bram, Cass | Security tests: a pin off the list is refused, and an output turns off after its maximum on-time |
| M2.3 | GPIO tools: `set_output`, `read_input`, `pulse`, on gpiozero/lgpio | Bram, Cass | Unit tests on MockFactory. Bad input returns an error and never acts. |
| M2.4 | `read_env` for the BME280 over smbus2 | Bram, Cass | Unit tests against a fake SMBus with recorded readings |
| M2.5 | `take_photo` with picamera2. Strips EXIF and returns a JPEG. | Bram, Cass | Unit tests on the fake camera show no EXIF in the output |
| M2.6 | Token auth and TLS on the server. Contract and security suites run in CI. | Bram, Cass | Calls with no token and with a bad token are refused, and there is no shell-like tool in `list_tools` |
| M2.7 | Run G2 on a Pi, following `docs/gates/G2.md` | **(maintainer)** | G2 recorded |

### M3: Fleet link (to G3, Mon 4 Jan)

Done when G3 passes. Two Pis are paired, motion on one switches a light on the other, and an unplugged worker is reported within 2 minutes. This is the heaviest milestone, and it falls over New Year, so its batches are the smallest.

| Batch | Goal | Owner | Done when |
| --- | --- | --- | --- |
| M3.1 | `core/`: config loader, certificate generation, fingerprint pinning, tokens | Bram, Cass | Unit tests: a pinned client refuses a different certificate |
| M3.2 | Pairing protocol, `monty pair` and `monty join`, `monty revoke` | Rosa reviews the protocol, then Bram and Cass | Two local processes pair. An expired or reused code fails. A revoked token is refused. |
| M3.3 | monty-fleet service: registry, heartbeats, MCP proxy to workers on loopback | Bram, Cass | Integration test with two local monty-hw processes: tools appear under each worker's name, and a stopped worker is marked offline within 2 minutes |
| M3.4 | Watchers and event intake, wired to wake the agent as ADR-0001 decides | Bram, Cass | A simulated PIR edge on worker A becomes a tool call on worker B in the integration test |
| M3.5 | Installer and uninstaller, systemd units, systemd-creds | Bram, Cass | shellcheck is clean. The dry run in the arm64 Trixie container passes. Uninstall leaves nothing behind. |
| M3.6 | `monty nodes` and `monty doctor` | Bram, Cass | `doctor` flags each unsafe setting in a fixture config |
| M3.7 | Run G3 on two Pis | **(maintainer)** | G3 recorded |

### M4: Release candidate (to G4 Tue 5 Jan, then G5 Thu 7 Jan)

G4 is the go/no-go. Every Must task is done except the docs, the video and the launch copy, and `v0.1.0-rc1` is tagged. If not, launch moves to Tue 19 Jan. G5 passes when the fresh-card tests pass on the whole hardware matrix.

| Batch | Goal | Owner | Done when |
| --- | --- | --- | --- |
| M4.1 | The four recipes: fleet check, camera on request, sensor and switch, two-Pi relay | Bram, Cass | Each recipe has a README and a prompt, and its tools exist in `list_tools` |
| M4.2 | Model evals: 20 scripted prompts per preset, and a runner | Bram, Cass | The runner reports a score per preset. A preset passes at 18 out of 20. |
| M4.3 | `release.yml`: wheel, installer tarball, SHA256SUMS, attestations. Tag rc1. | Bram, then **(maintainer)** tags | rc1 assets download and their checksums verify |
| M4.4 | Run G4, the go/no-go | **(maintainer)** | Decision recorded in progress.md |
| M4.5 | Gate checklists for the hardware matrix and the prompt-injection check | Bram | `docs/gates/G5.md` covers every row of the matrix in the plan |
| M4.6 | Run G5 on fresh cards, including the prompt-injection check | **(maintainer)** | G5 recorded |

### M5: Launch (Fri 8 to Tue 12 Jan)

Code freezes on Fri 8 Jan. After that, only launch-blocking fixes are merged, each as its own batch.

| Batch | Goal | Owner | Done when |
| --- | --- | --- | --- |
| M5.1 | README written by hand, plus a security notes page that covers secrets readable from the SD card | **(maintainer)**, Timothy edits | The maintainer approves it |
| M5.2 | Recheck every price and link in PLAN.md and the README | Rosa | Every price carries a date, and broken links are fixed |
| M5.3 | Tag v0.1.0 | **(maintainer)** | Release assets verify from a clean machine |

After launch: v0.1.1 on Fri 15 Jan from the first issues, and v0.2 on Tue 9 Feb. Its backlog is in the plan.

## Pull requests

- One batch per PR, opened by `/gstack-ship` from the batch branch. The title starts with the batch id: `M2.3: GPIO tools`.
- The PR body states the batch's *done when*, the proof Cass re-ran, and anything left unverified.
- Docs-only batches can share a PR when they come from the same milestone.
- The maintainer merges. Timothy never merges, force-pushes or rewrites history without being asked.
