# Progress

One row per batch from [IMPLEMENTATION.md](IMPLEMENTATION.md). Updated in each batch's PR.

| Batch | Status | PR | Proof or gate result |
| --- | --- | --- | --- |
| M0.1 Identity guard, agent rules, implementation plan, public plan | Done | pushed to main | Identity scan clean; hook cases checked by Cass |
| M0.2 Python skeleton and CI | Done | [#2](https://github.com/spideog-ai/monty-kit/pull/2) | Cass PASS: `uv run pytest` 1 passed; ruff and pyright strict clean; lockfile checked; CI green on ubuntu-24.04-arm |
| M0.3 Order parts | Maintainer | | |
| M1.1 OpenClaw hub config, pinned version | Merged in #3 | | |
| M1.2 monty-hw stub with `ping` over Streamable HTTP | Merged in #3 | | |
| M2.1 system tools (no parts needed) | Merged in #3 | | |
| M2.2 pin allowlist and maximum on-time | Merged in #3 | | |
| M2.3 GPIO tools on gpiozero | Merged in #3 | | |
| M2.4 read_env for the BME280 over smbus2 | Merged in #3 | | |
| M2.5 take_photo with picamera2, EXIF stripped | Merged in #3 | | |
| M2.6 token auth and TLS; contract and security suites in CI | Merged in #3 | | |
| M3.1 core: certificate pinning and token generation | Merged in #3 | | |
| M3.2 pairing: code, hub /pair, worker join, revoke, CLI | Merged in #3 | | |
| M3.3 monty-fleet service: proxy, heartbeats, revoke retry | Merged in #3 | | |
| M3.4 watchers and event intake (ADR-0001) | Merged in #3 | | |
| M3.5 Installer and uninstaller, systemd units, systemd-creds | Merged in #5 | [#5](https://github.com/spideog-ai/monty-kit/pull/5) | Cass PASS: shellcheck clean; real worker and hub installs, a rerun, a hub-worker join and uninstall with and without --purge pass in amd64 Trixie containers; 1054 tests, ruff and pyright clean. The arm64 dry run passed in CI. |
| M3.6 `monty nodes` and `monty doctor` | Merged in #3 | | |
| M4.3 `release.yml`: wheel, installer tarball and scripts, SHA256SUMS, attestations, version 0.1.0rc1 | Merged in #6 | [#6](https://github.com/spideog-ai/monty-kit/pull/6) | 1066 tests, ruff, pyright, actionlint and shellcheck clean; local assets verify and dry-run install in a Trixie container. The workflow first runs when the maintainer pushes `v0.1.0-rc1`. |
| Installer fetches a pinned `uv` on a fresh Pi | Built | [#7](https://github.com/spideog-ai/monty-kit/pull/7) | Clean Trixie amd64 container without `uv`: hub install, rerun, uninstall |
| Gate checklists G1, G3, G4; G2 and G5 updated | Built | [#8](https://github.com/spideog-ai/monty-kit/pull/8) | Documentation only; not yet run on hardware |
| `monty-hw` unit starts where `lgpio` can write | Built | [#9](https://github.com/spideog-ai/monty-kit/pull/9) | Failure reproduced and fixed in a Trixie container |
| `monty doctor` passes on a worker | Built | [#11](https://github.com/spideog-ai/monty-kit/pull/11) | Unit tests and a worker config run |
| Hub config denies web and browser tools so the OpenClaw audit passes | Built | [#12](https://github.com/spideog-ai/monty-kit/pull/12) | 0 critical on the pinned release in a Trixie container |
| `v0.1.0-rc1` published | Done | | Release run: build, publish and verify green; assets verified again after download |
| G1 rehearsal in a container, without chat channel or Pi | Done | [#13](https://github.com/spideog-ai/monty-kit/pull/13) | Hub install from rc1, OpenClaw 2026.12.14, real `gpt-oss-120b` calls, `fleet_status`, audit 0 critical, `doctor` clean. The G1 gate is still open. |
| M5.1 security notes page (README is the maintainer's) | Draft for the maintainer | [#10](https://github.com/spideog-ai/monty-kit/pull/10) | `docs/security.md` |
| M5.2 prices and links | Partly done | [#10](https://github.com/spideog-ai/monty-kit/pull/10) | Rechecked 26 Dec; 15 pages need a browser; the element14 7.5-minute figure is unconfirmed |
| M4.5 G5 checklist | Merged in #3 | [#3](https://github.com/spideog-ai/monty-kit/pull/3) | Documentation only; hardware matrix and prompt-injection check |
| Fleet alerts | Merged in #3 | [#3](https://github.com/spideog-ai/monty-kit/pull/3) | Offline, back-online and hot alerts; unplug reported within 2 minutes |
| Fleet photo save | Merged in #3 | [#3](https://github.com/spideog-ai/monty-kit/pull/3) | Cass PASS after Sid; `[fleet.photos]` saves JPEGs and returns path, width, height, bytes |
| M4.1 The four recipes | Merged in #3 | [#3](https://github.com/spideog-ai/monty-kit/pull/3) | Cass PASS after Sid; fleet-check, camera, sensor-switch, two-pi-relay |
| M4.2 Model evals | Merged in #3 | [#3](https://github.com/spideog-ai/monty-kit/pull/3) | Local runner scores both presets. A preset passes at 18 of 20. |
| Dev simulator: a hub and two virtual Pis in Docker, real fleet and hw code, fake hardware edge | Merged in #4 | [#4](https://github.com/spideog-ai/monty-kit/pull/4) | `python -m sim check` passes all assertions; see sim/README.md |

## Gates

| Gate | Date | Result |
| --- | --- | --- |
| G1 Agent answers on the hub | Tue 22 Dec | |
| G2 One Pi senses, switches, photographs | Tue 29 Dec | |
| G3 Two Pis work together | Mon 4 Jan | |
| G4 Go/no-go, rc1 tagged | Tue 5 Jan | |
| G5 Fresh-card hardware matrix | Thu 7 Jan | |
