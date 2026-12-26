# Two-Pi relay

Have one Pi notice something and another Pi act on it. Motion on `worker-a` switches a lamp on `worker-b`. You hear about it when either Pi drops out.

## Hardware

- PIR motion sensor, on `worker-a`.
- LED or relay, on `worker-b`.

## Wiring

With both Pis powered off:

- `worker-a`: PIR sensor power to 5V, ground to GND, signal to GPIO 27.
- `worker-b`: GPIO 17 to the relay input, or through a 330 Ω resistor to the LED, with the other leg to GND.

## Worker config

On `worker-a`:

```toml
[hw.inputs.27]
name = "pir"
pull_up = false
watch = "rising"
debounce_ms = 50
```

On `worker-b`:

```toml
[hw.outputs.17]
name = "lamp"
max_on_seconds = 30
```

The lamp switches off by itself after 30 seconds, whatever the agent does. Only pin 17 can be switched on `worker-b`, and only pin 27 can be read on `worker-a`.

## Hub settings

The hub must send events and alerts to the agent, so `[fleet.hooks]` must be on:

```toml
[fleet.hooks]
enabled = true
token_file = "/etc/monty/hooks.token"
channel = "discord"
to = "channel:123"
event_min_interval_seconds = 5

[fleet.alerts]
hot_celsius = 80
cool_margin_celsius = 5
```

- The Gateway hooks must be on as in `hub/openclaw/openclaw.json`, with the hook token in the file named by `token_file`.
- `event_min_interval_seconds` limits how often one input can wake the agent.
- The offline alert needs no extra setting. It is sent when `[fleet.hooks]` is enabled.

## Example chat lines

Messages you will receive:

- `monty-fleet: worker worker-a is offline; last seen 95 s ago.`
- `monty-fleet: worker worker-a is back online.`

Messages you can send:

- "is there motion at the door right now?"
- "which Pis are online?"

## What it will not do

- It does not react to motion that happens while `worker-a` or the hub is down.
- It does not react to every edge. Events are rate limited.
- It switches only the one lamp pin, for 20 seconds at a time.

## Safety notes

- Maximum on-time per output, set in the worker config.
- Pin allowlist on both workers.
- The event message is a fixed template with typed fields. No free text from a worker reaches the agent.
- No shell on either worker.

## Install

Copy the prompt into the OpenClaw workspace on the hub. The installer does not do this.

```sh
install -D -m 0644 recipes/two-pi-relay/prompt.md ~/.openclaw/workspace/skills/two-pi-relay/SKILL.md
```
