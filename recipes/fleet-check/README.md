# Fleet check

Ask "is everything ok?" and get temperature, throttling, disk and uptime for every Pi. Get a message when a Pi goes offline, comes back, or runs hot.

## Hardware

None. Every Pi that runs monty-hw is covered. If the hub also runs monty-hw and is paired with itself, it is covered too.

## Worker config

The system tools need no hardware config. A worker whose `monty.toml` has no `[hw.outputs]`, `[hw.inputs]`, `[hw.bme280]` or `[hw.camera]` section still serves them. The installer writes the `[hw.server]` section.

Pair the worker as usual (`monty pair` on the hub, `monty join hub.local <code> --name worker-1` on the worker).

## Hub settings

Alerts are sent when `[fleet.hooks]` is enabled. Without it, only the chat question works.

```toml
[fleet.hooks]
enabled = true
token_file = "/etc/monty/hooks.token"
channel = "discord"
to = "channel:123"

[fleet.alerts]
hot_celsius = 80
cool_margin_celsius = 5
```

- `hot_celsius` defaults to 80 and accepts 50 to 100.
- `cool_margin_celsius` defaults to 5 and accepts 1 to 20. A hot alert fires once and re-arms only after the reading drops below `hot_celsius` minus this margin.
- `channel` and `to` name the chat that receives the alerts. Use your own values.

## Example chat lines

- "is everything ok?"
- "how hot is worker-1?"
- "when was worker-1 last seen?"

Messages you will receive from monty-fleet:

- `monty-fleet: worker worker-1 is offline; last seen 95 s ago.`
- `monty-fleet: worker worker-1 is back online.`
- `monty-fleet: worker worker-1 CPU is 83 °C (limit 80 °C).`

A worker that is unplugged is reported within 2 minutes with the default settings.

## What it will not do

- It does not fix anything. It reports.
- It does not reboot a Pi or run commands on it. Workers have no shell tool.
- It sends no alert for a worker that is pending, being revoked or removed.

## Safety notes

No outputs are involved. The prompt tells the agent never to act on an alert.

## Install

Copy the prompt into the OpenClaw workspace on the hub. The installer does not do this.

```sh
install -D -m 0644 recipes/fleet-check/prompt.md ~/.openclaw/workspace/skills/fleet-check/SKILL.md
```
