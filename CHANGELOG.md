# Changelog

## Unreleased

- The hub config turns web search off, so OpenClaw no longer installs an unpinned plugin by itself.

## 0.1.0rc1, 26 December 2026

First release candidate.

- `monty-hw`: typed tools for system health, GPIO, BME280 readings and photos, with a pin allowlist and maximum on-time.
- `monty-fleet`: six-word pairing, certificate pinning, heartbeats, offline and hot alerts, and events that wake the agent.
- `monty` CLI: `pair`, `join`, `revoke`, `unpair`, `nodes`, `doctor` and `eval`.
- Installer and uninstaller with systemd units, four recipes, and a Docker simulator.
