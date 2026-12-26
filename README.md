<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/logo-wide-for-dark-bg.svg">
    <img src="assets/brand/logo-wide-for-light-bg.svg" alt="monty-kit" width="420">
  </picture>
</p>

<p align="center"><b>Put your spare Pis to work.</b><br>
One Raspberry Pi runs an AI agent. The others give it a camera, sensors and switches as typed tools.</p>

<p align="center">
  <a href="https://github.com/spideog-ai/monty-kit/actions/workflows/ci.yml"><img src="https://github.com/spideog-ai/monty-kit/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="https://github.com/spideog-ai/monty-kit/releases"><img src="https://img.shields.io/github/v/release/spideog-ai/monty-kit?include_prereleases&color=ff5a1f" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue" alt="Apache-2.0"></a>
  <img src="https://img.shields.io/badge/python-3.13-blue" alt="Python 3.13">
  <img src="https://img.shields.io/badge/Raspberry%20Pi%20OS-Trixie%2064--bit-c51a4a" alt="Raspberry Pi OS Trixie 64-bit">
</p>

<p align="center">
  <a href="#try-it-without-a-pi">Try it</a> ·
  <a href="#install-on-your-pis">Install</a> ·
  <a href="#recipes">Recipes</a> ·
  <a href="#safety">Safety</a> ·
  <a href="docs/README.md">Docs</a>
</p>

> [!WARNING]
> monty-kit is a release candidate. It passes its tests in containers, and it has not been through its [hardware gates](docs/progress.md#gates) on real Pis yet.

![The simulator dashboard: a hub and two simulated Pis, with motion on one switching a lamp on the other](assets/dashboard.png)

## What it does

You ask in Discord or Telegram. The agent on the hub picks a tool, and the Pi that has the hardware runs it.

- "What's at the front door?" sends back a photo.
- "How warm is the shed?" reads a BME280.
- Motion on one Pi switches a lamp on another.
- An unplugged Pi gets reported in the chat.

Workers have no shell tool. The agent can only call named tools with checked inputs, on the pins you allow.

## How it works

```mermaid
flowchart LR
    you([You]) <-->|Discord or Telegram| agent
    subgraph hub [Hub Pi]
        agent[OpenClaw agent] <-->|MCP on loopback| fleet[monty-fleet]
    end
    agent <-->|HTTPS| model([Hosted model])
    fleet <-->|TLS, pinned certificate, token| w1[monty-hw<br>camera, PIR]
    fleet <-->|TLS, pinned certificate, token| w2[monty-hw<br>lamp, sensor]
```

[OpenClaw](https://github.com/openclaw/openclaw) is the agent. monty-kit adds three parts: `monty-hw`, the tool server on each worker; `monty-fleet`, the link between them on the hub; and the installer.

Workers offer `cpu_temperature`, `throttle_state`, `disk_usage`, `uptime`, `memory`, `ping`, `set_output`, `read_input`, `pulse`, and, when the hardware is configured, `read_env` and `take_photo`.

## Recipes

| | Recipe | You can | Extra hardware |
| --- | --- | --- | --- |
| <img src="assets/brand/logo-mark-for-light-bg.svg" width="32" alt=""> | [Fleet check](recipes/fleet-check/README.md) | Ask if every Pi is healthy, and get offline and overheating alerts | None |
| <img src="assets/brand/icon-camera.svg" width="32" alt=""> | [Camera](recipes/camera/README.md) | Ask for a photo, with a one-line description | Camera Module 3 |
| <img src="assets/brand/icon-droplet.svg" width="32" alt=""> | [Sensor and switch](recipes/sensor-switch/README.md) | Read temperature and humidity, and switch a relay | BME280, relay or LED |
| <img src="assets/brand/icon-bulb.svg" width="32" alt=""> | [Two-Pi relay](recipes/two-pi-relay/README.md) | Let motion on one Pi switch a light on another | PIR sensor, relay or LED |

## Try it without a Pi

The [simulator](sim/README.md) runs a hub and two virtual Pis in Docker. The fleet and worker code is real. The hardware is fake and the agent is a fixed script, so you need no API key.

```sh
git clone https://github.com/spideog-ai/monty-kit && cd monty-kit
uv run python -m sim up
uv run python -m sim demo
```

The dashboard is at `http://127.0.0.1:8780`. Stop it with `uv run python -m sim down`.

## Install on your Pis

You need a Pi 5 (4GB or 8GB) as the hub. Workers can be any Pi 5, or a Pi 4 with 2GB or more. A Zero 2 W is experimental. All of them run Raspberry Pi OS Lite, 64-bit, Trixie.

Download the files from the [latest release](https://github.com/spideog-ai/monty-kit/releases) into one directory on the Pi, then:

```sh
sha256sum -c --ignore-missing SHA256SUMS
sudo bash install.sh --role hub --tarball monty-kit-*.tar.gz      # on the hub
sudo bash install.sh --role worker --tarball monty-kit-*.tar.gz   # on each worker
```

Pair each worker. `sudo monty pair` on the hub prints six words, which you type on the worker:

```sh
sudo monty join hub.local <six words> --name worker-1
```

The installer does not set up OpenClaw or the recipes yet. [Gate G1](docs/gates/G1.md) walks through that by hand. More detail is in [docs/install.md](docs/install.md).

## What it costs to run

The model is hosted, so a 4GB hub is enough. With the default `gpt-oss-120b` through OpenRouter, 50 tasks a day comes to about $0.70 a month on the DeepInfra host. That is an estimate from prices checked on 26 December 2026, and [other hosts cost more or less](docs/PLAN.md). Set a spend limit on your API key.

## Safety

- No shell, exec or eval tool on any worker.
- Outputs work only on allowlisted pins, and switch off after their maximum on-time.
- Every call uses TLS with a pinned certificate and a per-worker token.
- Releases ship with `SHA256SUMS` and build attestations.
- monty-kit sends no telemetry. Your model provider sees your messages, tool results and any photo the agent looks at.

Prompt injection is still possible, which is why the pin limits do not depend on the model. The SD card is not encrypted. Read the [security notes](docs/security.md) before you wire up anything that matters.

## Contributing

Bug reports and pull requests are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems [privately](.github/SECURITY.md).

monty-kit is built with AI coding agents, under the rules in [AGENTS.md](AGENTS.md). The maintainer decides what gets merged.

## License

[Apache-2.0](LICENSE). Third-party material is listed in [NOTICE](NOTICE).
