# Simulator

A hub and two virtual Raspberry Pis, each a Docker container on one bridge network. They run the real `monty-fleet`, `monty-hw` and `monty` CLI: real pairing codes, TLS, bearer tokens, heartbeats and event long-poll. Only the hardware edge and the agent are faked. It is for development, is not in the wheel, and needs only Docker and `uv`.

```
host
 `-- http://127.0.0.1:8780  dashboard (the only published port)

 monty-sim network 192.0.2.0/24
 +--------------------------------------+
 | hub.local        monty-fleet         |
 |   stand-in agent, dashboard          |
 |        |  https, bearer token        |
 | worker-1.local   monty-hw            |
 |   PIR pin 27, BME280, camera         |
 | worker-2.local   monty-hw            |
 |   lamp pin 17                        |
 +--------------------------------------+
```

## Start

```
uv run python -m sim up
uv run python -m sim check
```

`up` builds the image, starts the containers and pairs both workers with real one-time codes. It is safe to run again. It ends by printing the `monty nodes` table and the dashboard address. It rebuilds the image and pairs again when the code has changed, and `check` refuses to test a simulator that runs older code. Add `--arm64` to build and run `linux/arm64` under emulation. The first build needs network access. The Debian base is pinned by digest, but apt packages are not version-pinned.

## Commands

| Command | What it does |
| --- | --- |
| `up [--arm64]` | Build if the code changed, start and pair. |
| `down` | Remove the `monty-sim` project and nothing else. |
| `nodes` | Show `monty nodes` from the hub. |
| `motion` | Trigger the PIR on worker-1. |
| `temp <c>` | Set the room temperature the BME280 reports. |
| `cpu <c> [--worker W]` | Set a CPU temperature. |
| `photo [path]` | Take a photo through the hub and save it. |
| `unplug <worker>` / `plug <worker>` | Kill or restart a worker. Pairing survives. |
| `demo` | Narrated run: motion, lamp, photo, unplug, plug. |
| `check` | End-to-end assertions, one PASS or FAIL line each. Exit 0 or 1. |

## What is real and what is fake

Real: pairing, certificate pinning, bearer auth, the 401 for unauthenticated calls, the pin allowlist and maximum on-time, heartbeats, offline and hot alerts, event delivery to the hooks URL, the loopback MCP proxy, JPEG metadata stripping, the BME280 driver.

Fake: GPIO (gpiozero `MockFactory`), the I2C bus (a register-level BME280), the camera (a drawn "SIMULATED" image with EXIF that the real code must strip), `vcgencmd` and `systemctl`. The agent is a fixed-rule script that pulses the lamp for 20 seconds when worker-1 reports its PIR rising. It is not a model.

The simulator shortens the fleet timers so it runs fast: heartbeat 2 s, call timeout 5 s, offline after 10 s, and at least 2 s between events from one pin. The product defaults are 15, 30, 60 and 5 s.

## What it cannot prove

Real GPIO electrics, I2C wiring, the camera module, the Pi OS install and systemd units, mDNS, Wi-Fi, power, timing and memory on a 512MB board, and how a real model behaves. It does not replace testing on real Pis. Label any recording made with it as simulated.

## Safety

Containers drop all capabilities, run as a non-root user, have no volumes, no Docker socket and no privileged mode, and workers are limited to 512 MB. The dashboard is published on the host's `127.0.0.1` only. It accepts mutating requests as JSON from a `localhost` or `127.0.0.1` Host only, and the build context is an allowlist.
