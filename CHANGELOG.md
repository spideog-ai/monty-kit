# Changelog

## 0.1.0rc2, 26 December 2026

- The hub config gives the agent only the tools and plugins monty-kit needs. It no longer has a terminal or file writing.
- Worker events reliably reach their recipe.
- `set_output` and `pulse` results say when the pin switches itself off.
- `gpt-oss-120b` is marked as a reasoning model, which stops errors appearing in the chat.
- Web search is off, so OpenClaw no longer installs an unpinned plugin by itself.

## 0.1.0rc1, 26 December 2026

First release candidate.

- `monty-hw`: typed tools for system health, GPIO, BME280 readings and photos, with a pin allowlist and maximum on-time.
- `monty-fleet`: six-word pairing, certificate pinning, heartbeats, offline and hot alerts, and events that wake the agent.
- `monty` CLI: `pair`, `join`, `revoke`, `unpair`, `nodes`, `doctor` and `eval`.
- Installer and uninstaller with systemd units, four recipes, and a Docker simulator.
