# Hardware and running costs

All Pis run Raspberry Pi OS Lite, 64-bit, Trixie.

## Boards

| Role | Board | Notes |
| --- | --- | --- |
| Hub | Pi 5, 4GB or 8GB | Runs OpenClaw, which needs Node 24.16 or later |
| Worker | Any Pi 5, or a Pi 4 with 2GB or more | |
| Worker, experimental | Zero 2 W | 512MB of RAM, not yet tested |

## Parts for the recipes

| Part | Used by | Price |
| --- | --- | --- |
| Camera Module 3 | Camera | list price from $25, shops may charge more |
| BME280 breakout | Sensor and switch | |
| Relay module, or an LED and a 330 Ω resistor | Sensor and switch, two-Pi relay | |
| PIR motion sensor | Two-Pi relay | |

## Model costs

Estimates for 50 tasks a day, each 8,000 tokens in and 1,000 out. Checked on 26 December 2026. Prices change, so check before you rely on them.

| Preset | Model and host | Cost a month |
| --- | --- | --- |
| Default | `gpt-oss-120b` through [OpenRouter](https://openrouter.ai/openai/gpt-oss-120b), DeepInfra host | about $0.70. Other hosts run from $0.58 to $5.32. |
| EU | `gpt-oss-120b` on Scaleway, Paris | about €2.70, from a third-party price listing |

Set a spend limit on your API key.
