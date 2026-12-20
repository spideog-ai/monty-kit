# ADR-0002: How monty-fleet is hosted

**Status: Proposed**
Date: 2026-12-18

## Context

monty-fleet holds the worker registry. It sends heartbeats every 15 s by default (offline after 60 s), serves the pairing endpoint, takes in events and wakes the agent (ADR-0001). Gate G3 needs an offline worker reported within 2 minutes. That needs a process that is always running, whether or not anyone is chatting.

The plan said OpenClaw would start monty-fleet as a stdio MCP server. IMPLEMENTATION.md proposed a systemd service instead. The open question was whether a stdio MCP server stays alive between OpenClaw sessions.

OpenClaw 2026.12.14 does the following with stdio MCP servers:

- **One process per session, started lazily.** Each session starts its own process on its first call to that server. Sessions that never call it hold no process.
- **The process lives as long as its session.** Since 2026.9.3, session-scoped MCP runtimes survive between turns and quiet periods. They stop on session reset or deletion, on compaction rollover, on an explicit Stop and on Gateway shutdown. Those events also terminate the stdio child.
- **One-shot runs.** A detached one-shot run retires its MCP runtimes when the run ends. A hook turn in an isolated session (ADR-0001) is an example.
- **Optional idle eviction.** `mcp.sessionIdleTtlMs` is unset by default. Each Gateway holds at most 256 MCP runtimes, and evicts the least recently used idle runtime when full.
- **Remote servers.** Streamable HTTP and SSE servers are supported. They keep connecting at discovery.

So a stdio monty-fleet would run as several copies, one for each session. No copy would run before the first tool call. Each copy would die on reset, on compaction or at the end of a hook run. Heartbeats, watchers and offline alerts cannot live in such a process.

## Options

1. monty-fleet is a stdio MCP server started by OpenClaw.
2. monty-fleet is a systemd service. It serves MCP over Streamable HTTP on `127.0.0.1:8766`, and OpenClaw connects to it by URL.
3. A systemd service does the background work, plus a thin stdio MCP shim that OpenClaw starts and that forwards calls to the service.

## Decision

Use option 2, as IMPLEMENTATION.md proposed.

- `monty-fleet.service` runs at boot. It serves MCP on `127.0.0.1:8766` and pairing on port 8767 on the LAN.
- The OpenClaw config has `mcp.servers.monty-fleet` with `url: "http://127.0.0.1:8766/mcp"` and `transport: "streamable-http"`. A bearer token goes in `headers` as `Bearer ${MONTY_FLEET_TOKEN}`. Header values are plain strings that take `${VAR}` environment substitution; OpenClaw's SecretRef objects are not accepted there.
- Leave `mcp.sessionIdleTtlMs` unset. Nothing in monty-fleet depends on it.

Option 3 adds a second moving part and gains nothing over option 2.

## Consequences

- One monty-fleet process serves every session and every hook turn. Its state (registry, heartbeats, event queue) does not depend on chat activity.
- The service can restart on its own, under systemd `Restart=on-failure`. While it is down, OpenClaw keeps the last tools it listed, and recovers in the background with backoff from 30 s to 10 min.
- Loopback MCP needs its own token, because other local users could reach the port. `monty doctor` checks that the token is set.
- This updates the plan's "Link between Pis" row: monty-fleet runs as an always-on service, not under OpenClaw.

## Where the evidence is thin

- The lifecycle comes from OpenClaw's docs, config help text and changelog at v2026.12.14. The runtime code was not traced line by line.
- The `mcp.servers` field names `url`, `transport` and `headers` pass `openclaw config validate` on 2026.12.14 (M1.1). A live connection to monty-fleet has not been tested.

To confirm on hardware, on the Pi 5 hub with 2026.12.14:

1. Configure a stdio test server that logs its PID.
2. Call it from two chats and from one hook turn. Expect three PIDs, with the hook PID gone after its run.
3. Reset a chat and check that its PID exits.
4. Then point the config at monty-fleet over HTTP, and check that `openclaw mcp` lists its tools before any chat call.

## Sources

- https://docs.openclaw.ai/tools/mcp
- https://github.com/openclaw/openclaw/blob/v2026.12.14/docs/gateway/config-extensions.md
- https://github.com/openclaw/openclaw/blob/v2026.12.14/src/config/schema.help.agents.ts
- https://github.com/openclaw/openclaw/blob/v2026.12.14/CHANGELOG/2026.9.3.md
- https://github.com/openclaw/openclaw/blob/v2026.12.14/CHANGELOG/2026.4.24.md
- https://github.com/openclaw/openclaw/blob/v2026.12.14/src/agents/agent-bundle-mcp-idle-policy.test.ts
- https://github.com/openclaw/openclaw/releases/tag/v2026.12.14
