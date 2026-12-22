# Progress

One row per batch from [IMPLEMENTATION.md](IMPLEMENTATION.md). Updated in each batch's PR.

| Batch | Status | PR | Proof or gate result |
| --- | --- | --- | --- |
| M0.1 Identity guard, agent rules, implementation plan, public plan | Done | pushed to main | Identity scan clean; hook cases checked by Cass |
| M0.2 Python skeleton and CI | Done | [#2](https://github.com/spideog-ai/monty-kit/pull/2) | Cass PASS: `uv run pytest` 1 passed; ruff and pyright strict clean; lockfile checked; CI green on ubuntu-24.04-arm |
| M0.3 Order parts | Maintainer | | |
| M1.1 OpenClaw hub config, pinned version | Built, in PR #3 | | |
| M1.2 monty-hw stub with `ping` over Streamable HTTP | Built, in overnight PR | | |
| M2.1 system tools (no parts needed) | Built, in overnight PR | | |
| M2.2 pin allowlist and maximum on-time | Built, in overnight PR | | |
| M2.3 GPIO tools on gpiozero | Built, in overnight PR | | |
| M2.4 read_env for the BME280 over smbus2 | Built, in overnight PR | | |
| M2.5 take_photo with picamera2, EXIF stripped | Built, in overnight PR | | |
| M2.6 token auth and TLS; contract and security suites in CI | Built, in overnight PR | | |
| M3.1 core: certificate pinning and token generation | Built, in PR #3 | | |
| M3.2 pairing: code, hub /pair, worker join, revoke, CLI | Built, in PR #3 | | |
| M3.3 monty-fleet service: proxy, heartbeats, revoke retry | Built, in overnight PR | | |
| M3.4 watchers and event intake (ADR-0001) | Built, in overnight PR | | |
| M3.5 Installer and uninstaller, systemd units, systemd-creds | Skipped | | No container runtime for the arm64 Trixie dry run |
| M3.6 `monty nodes` and `monty doctor` | Built, in overnight PR | | |
| M4.5 G5 checklist | Built, in PR #3 | [#3](https://github.com/spideog-ai/monty-kit/pull/3) | Documentation only; hardware matrix and prompt-injection check |
| Fleet alerts | Built, in PR #3 | [#3](https://github.com/spideog-ai/monty-kit/pull/3) | Offline, back-online and hot alerts; unplug reported within 2 minutes |
| Fleet photo save | Built, in PR #3 | [#3](https://github.com/spideog-ai/monty-kit/pull/3) | Cass PASS after Sid; `[fleet.photos]` saves JPEGs and returns path, width, height, bytes |
| M4.1 The four recipes | Built, in PR #3 | [#3](https://github.com/spideog-ai/monty-kit/pull/3) | Cass PASS after Sid; fleet-check, camera, sensor-switch, two-pi-relay |
| M4.2 Model evals | Built, in PR #3 | [#3](https://github.com/spideog-ai/monty-kit/pull/3) | Local runner scores both presets. A preset passes at 18 of 20. |

## Gates

| Gate | Date | Result |
| --- | --- | --- |
| G1 Agent answers on the hub | Tue 22 Dec | |
| G2 One Pi senses, switches, photographs | Tue 29 Dec | |
| G3 Two Pis work together | Mon 4 Jan | |
| G4 Go/no-go, rc1 tagged | Tue 5 Jan | |
| G5 Fresh-card hardware matrix | Thu 7 Jan | |
