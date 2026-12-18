# ADR-0001: How an outside event wakes the OpenClaw agent

**Status: Proposed**
Date: 2026-12-18

## Context

Workers send events to monty-fleet on the hub, such as a PIR edge, a hot CPU or a worker going offline. The agent must act on an event without polling. One example is the two-Pi relay, where motion on one Pi switches a light on another. monty-fleet and the OpenClaw Gateway run on the same hub.

OpenClaw has two ways for an outside process to start agent work. These were checked against OpenClaw 2026.12.14, the latest stable release, published 17 Dec 2026.

1. **Gateway HTTP hooks.** They are off by default and are turned on with `hooks.enabled`. They take `POST` with a JSON body only. The caller sends a dedicated `hooks.token` as `Authorization: Bearer <token>`. Tokens in the query string are rejected.
   - `POST /hooks/wake` queues a short system event for an agent's main session. With `mode: "now"` it runs as an ordinary turn behind any work already queued. The docs warn that wake text is not safety-wrapped, and say it should carry only short notifications the caller controls.
   - `POST /hooks/agent` submits a full agent turn with a required `message`. By default the turn runs in an isolated session (`hook:<uuid>`) and its content is safety-wrapped. It accepts an `Idempotency-Key` header, so a retried request does not run the agent twice. It can deliver the reply to a chat with `channel` and `to`. HTTP 200 means the run was admitted. It does not mean the model finished or that a message was delivered.
2. **`openclaw system event --text ... --mode now`.** This CLI talks to the Gateway over its WebSocket RPC and needs the Gateway token. Its default mode, `next-heartbeat`, fails when no scheduled automation is eligible.

The Gateway's default port is 18789. OpenClaw's Pi guide says to keep the Gateway bound to loopback.

## Options

1. monty-fleet calls `POST /hooks/agent` on `http://127.0.0.1:18789`.
2. monty-fleet calls `POST /hooks/wake` with `mode: "now"`, targeting the main session.
3. monty-fleet runs `openclaw system event` as a subprocess.
4. The agent polls monty-fleet for events on a cron schedule.

## Decision

Use option 1, `POST /hooks/agent`, sent over loopback.

- Hub config: `hooks.enabled: true`, a random `hooks.token` used only for hooks and stored with systemd-creds, `path: "/hooks"`, `allowedAgentIds: ["main"]` and `allowRequestSessionKey: false`.
- monty-fleet builds `message` from a fixed template filled with typed event fields: worker name, event kind, pin name and time. It never forwards free text from a worker.
- Each event has an ID, sent as `Idempotency-Key`.
- monty-fleet sends `channel` and `to` from the install config so that alerts reach the user's chat.
- monty-fleet retries 502 and 503 with backoff, honours `Retry-After` on 429, and drops the event with a log line on 400 or 401.
- Standing rules such as "if motion on worker-1, switch the lamp on worker-2" live in a recipe file in the OpenClaw workspace. They do not live in chat history, because each hook turn runs in a fresh isolated session.

Fallback: option 2 with `mode: "now"`, if isolated turns prove too slow or cannot see the rules.

Rejected:
- Option 3 needs the Gateway's admin token and a Node process for every event.
- Option 4 adds delay and model cost for every poll.

### Event transport

The hub long-polls each paired worker. It adds no credential on the worker and no port on the hub, because it reuses the hub-to-worker direction: the pinned certificate plus the worker's token.

- The worker serves `GET /events?after=<seq>&wait=<s>` as a plain HTTP route behind the existing auth middleware. It is not an MCP tool, so the proxy can never expose it to the agent.
- Events sit in a ring buffer of the last 64. Each has `seq`, `id` (uuid4 hex), `kind` (`input_edge`), `pin` (the configured input name), `edge` (`rising` or `falling`, the electrical edge) and `at` (UTC ISO-8601).
- Without `after`, the worker returns the current `seq` and no events, so a hub restart never replays old edges. With `after`, it returns newer events and waits up to `wait` (at most 25 s) when there are none. When `after` is older than the buffer it adds `dropped`.
- The hub runs one task per paired worker and reconciles the set with the registry on each heartbeat. Each task backs off from 1 s, doubling to 30 s, on error and never touches worker health, which stays the heartbeat's job. Its cursor lives in memory.
- The hub validates `kind`, `pin` (`^[a-z0-9_-]{1,32}$`), `edge`, `id` (32 lowercase hex characters) and `at` before use, and drops anything else with a log line. It sends at most one hook per worker and pin every `event_min_interval_seconds` (default 5).
- Every reply carries `boot`, 32 random hex characters made when the worker process starts. The hub keeps `(boot, cursor)` per worker. The first poll replays nothing. When `boot` changes, the worker restarted and its sequence numbers began again, so the hub discards that page, sets the cursor to 0 and polls again with `after=0` and no wait. Edges that arrived before the hub noticed are delivered, and a reply without a valid `boot` counts as a failed poll.
- The hub bounds what a worker can send. A reply body is capped at 64 KiB, and each poll has an overall deadline of `wait` plus 10 s, so a body dripped slowly cannot hold the task. A reply with more than 64 events counts as one dropped poll: the hub logs one line, sends no hooks and moves the cursor to `seq`.
- A long poll ends when the client disconnects, and the worker sets a graceful shutdown timeout of 3 s, so an open connection delays a stop by at most 3 s.
- Hook delivery retries 502, 503 and connection errors with the same backoff, up to three tries. A 429 honours a decimal `Retry-After` (capped at 60 s) and uses the backoff when the header is absent. Other statuses are dropped with a log line.
- Hook delivery is configured in `[fleet.hooks]`: `url` (loopback `http` only), `token_file`, `channel`, `to`, `event_min_interval_seconds` and `enabled` (default false). With hooks disabled, no event tasks start.

## Consequences

- The hooks endpoint and the Gateway stay on loopback. Nothing new is opened on the LAN.
- A stolen hook token lets its holder start agent turns. Keep it in systemd-creds, and have `monty doctor` check that it differs from the Gateway token.
- Each event costs one model turn. A chattering sensor needs debouncing in monty-fleet before it posts.
- Event text is data. Typed fields, safety wrapping and the pin allowlist together limit prompt injection through events.
- M3.4 implements this. Its integration test can fake the Gateway with a local HTTP server that checks the headers and the body.

## Where the evidence is thin

- This design comes from the docs and the source tree at v2026.12.14. It has not been run.
- It is not confirmed that an isolated hook session sees the MCP tools served by monty-fleet, or that it can read the workspace rule file, without extra config.
- End-to-end latency, from a PIR edge to the switch on the other Pi, is not measured.

To confirm on hardware: on the Pi 5 hub, with OpenClaw 2026.12.14, enable hooks and run `curl` against `http://127.0.0.1:18789/hooks/agent` with `waitForCompletion: true`. Check that the turn calls a monty-fleet tool and posts to the chat. Then time the PIR-to-relay path at G3.

## Sources

- https://docs.openclaw.ai/automation/cron-jobs/webhooks
- https://github.com/openclaw/openclaw/blob/v2026.12.14/docs/automation/cron-jobs/webhooks.md
- https://github.com/openclaw/openclaw/blob/v2026.12.14/docs/gateway/config-hooks.md
- https://github.com/openclaw/openclaw/blob/v2026.12.14/docs/cli/system.md
- https://github.com/openclaw/openclaw/blob/v2026.12.14/src/config/paths.ts
- https://docs.openclaw.ai/install/raspberry-pi
- https://github.com/openclaw/openclaw/releases/tag/v2026.12.14
