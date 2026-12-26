# Recipes

Four recipes ship with monty-kit v0.1. Each folder holds:

- `README.md`: what it does, hardware, wiring, config, example chat lines and limits.
- `prompt.md`: the instructions the agent follows.
- `recipe.toml`: the tools the recipe uses and an example worker config. `tests/contract/test_recipes.py` starts monty-hw from it.

| Recipe | What it does | Extra hardware |
| --- | --- | --- |
| [fleet-check](fleet-check/README.md) | Health of every Pi, plus offline, back-online and hot alerts | None |
| [camera](camera/README.md) | A photo on request, with a one-line description when an image model is set | Camera Module 3 |
| [sensor-switch](sensor-switch/README.md) | Temperature and humidity, a switch, and a humidity rule | BME280 sensor, a relay or LED |
| [two-pi-relay](two-pi-relay/README.md) | Motion on one Pi switches a light on another | PIR motion sensor, LED or relay |

## How a recipe reaches the agent

`prompt.md` is an OpenClaw workspace skill. Copy each one to `<workspace>/skills/<recipe>/SKILL.md`, because the monty-kit installer does not. Here `<workspace>` is the OpenClaw agent workspace (`~/.openclaw/workspace` by default).

Why a skill and not `AGENTS.md`:

- OpenClaw loads workspace skills from `<workspace>/skills` and gives them the highest precedence. A skill is a folder with a `SKILL.md` that starts with `name` and `description` front matter.
- `skills.allowBundled` limits only bundled skills. `hub/openclaw/openclaw.json` sets it to an empty list, which turns bundled skills off and leaves workspace skills alone. No ClawHub skill is installed.
- `AGENTS.md` belongs to the user. A skill can be added and removed without editing it.
- ADR-0001 sends events into a fresh session, and the message tells the agent to read the skill for worker events. A skill is listed to every session, and its `description` names the message each recipe answers.

Evidence: the OpenClaw documentation shipped with the npm package, pages `concepts/agent-workspace.md`, `tools/skills.md`, `tools/skills-config.md` and `tools/creating-skills.md`. The pinned version (`hub/openclaw/VERSION`) was not installed when this was written. The pages were read from 2026.11.3 and must be rechecked against the pinned release on the hub.

## Tool names

Tools reach the agent as `<worker>__<tool>`, for example `worker-1__read_env`, plus the hub tool `fleet_status`. `worker-1`, `worker-a` and `worker-b` in the prompts are placeholders for the names given at pairing.
