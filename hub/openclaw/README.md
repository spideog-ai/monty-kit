# OpenClaw hub config

Files the installer copies to the hub for OpenClaw `2026.12.14` (see `VERSION`). The pinned release is not always the newest on npm. Upgrade it on purpose, never automatically: auto-update is off.

- `openclaw.json`: the default preset. Chat model `gpt-oss-120b` and the vision model through OpenRouter.
- `openclaw.scaleway.json`: the same settings against Scaleway's serverless endpoint.

The installer picks one, writes it as the OpenClaw config file and runs `openclaw config validate`.

## What is fixed

- Gateway bound to loopback on port 18789.
- Hooks on, for `POST /hooks/agent` from monty-fleet on loopback (ADR-0001). Only the `main` agent, and callers cannot choose a session key.
- `monty-fleet` MCP server at `http://127.0.0.1:8766/mcp` over streamable HTTP (ADR-0002).
- Exec mode is `allowlist` with no safe binaries. The allowlist itself lives in OpenClaw's separate exec-approvals file and starts empty.
- No bundled skills, no ClawHub templates, no uploaded skill archives, and auto-update off.
- Vision model for `view_image` (ADR-0004), with a fallback.

## Placeholders

No secret is in these files. Each is an environment reference that the installer fills from systemd-creds:

- `OPENROUTER_API_KEY` or `SCALEWAY_API_KEY`: model provider key.
- `OPENCLAW_GATEWAY_TOKEN`: Gateway token.
- `MONTY_HOOKS_TOKEN`: hook token. It must differ from the Gateway token.
- `MONTY_FLEET_TOKEN`: bearer token for the loopback monty-fleet endpoint.

The hub name `hub.local` and the worker names are not used here. Everything is on loopback.
