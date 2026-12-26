# OpenClaw hub config

Config files for the hub, for OpenClaw `2026.12.14` (see `VERSION`). The pinned release is not always the newest on npm. Upgrade it on purpose, never automatically: auto-update is off.

- `openclaw.json`: the default preset. Chat model `gpt-oss-120b` and the vision model through OpenRouter.
- `openclaw.scaleway.json`: the same settings against Scaleway's serverless endpoint.

Pick one, copy it to `~/.openclaw/openclaw.json` and run `openclaw config validate`. The monty-kit installer does not install OpenClaw or copy these files.

## What is fixed

- Gateway bound to loopback on port 18789.
- Hooks on, for `POST /hooks/agent` from monty-fleet on loopback (ADR-0001). Only the `main` agent, and callers cannot choose a session key.
- `monty-fleet` MCP server at `http://127.0.0.1:8766/mcp` over streamable HTTP (ADR-0002).
- Exec mode is `allowlist` with no safe binaries. The allowlist itself lives in OpenClaw's separate exec-approvals file and starts empty.
- No bundled skills, no ClawHub templates, no uploaded skill archives, and auto-update off.
- Web and browser tools are denied. Without this, `openclaw security audit` reports a critical finding for the default model.
- OpenClaw's own `nodes` tool is denied. monty-kit does not use OpenClaw nodes, and the model otherwise picks it for camera requests and then asks you to approve.
- The agent gets only monty-fleet's tools plus `message`, `read`, `view_image` and `automations`. With OpenClaw's full set it has a terminal and file writing, and it misses the camera about one time in five.
- Only the plugins monty-kit needs may load. Without a list, `openclaw security audit` reports a critical finding once the Discord plugin is installed. Add any other plugin you install to `plugins.allow`.
- `gpt-oss-120b` is marked as a reasoning model. Its providers require reasoning, and without the flag some runs fail with an error in the chat.
- Web search is off. Without this, OpenClaw installs an unpinned Perplexity plugin by itself when an OpenRouter key is present.
- Vision model for `view_image` (ADR-0004), with a fallback.

## Placeholders

No secret is in these files. Each is an environment reference, read from `~/.openclaw/.env`:

- `OPENROUTER_API_KEY` or `SCALEWAY_API_KEY`: model provider key.
- `OPENCLAW_GATEWAY_TOKEN`: Gateway token.
- `MONTY_HOOKS_TOKEN`: hook token. It must differ from the Gateway token.
- `MONTY_FLEET_TOKEN`: bearer token for the loopback monty-fleet endpoint.

The hub name `hub.local` and the worker names are not used here. Everything is on loopback.
