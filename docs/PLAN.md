# monty-kit plan

Public edition, 18 Dec 2026. The maintainer works from a fuller private plan. This edition keeps every product and technical decision, and leaves out personal scheduling, launch logistics and account details. How the plan is built, batch by batch, is in [IMPLEMENTATION.md](IMPLEMENTATION.md).

## Bottom line

monty-kit v0.1 is planned for Tue 12 Jan 2027. It turns Raspberry Pis you already own into a small team of always-on agents that can see, sense and switch things. One Pi 5 runs the agent. Other Pis give it their camera, GPIO pins and sensors as typed tools. A hosted open model does the thinking, so a 4GB Pi is enough.

Decisions made:

- Build on OpenClaw, pinned to one version. monty-kit adds the hardware tools, the link between Pis and the installer. It is not a new agent runtime.
- Default model: gpt-oss-120b through OpenRouter, about $0.70 a month at 50 tasks a day on the DeepInfra host (estimate, checked 26 Dec 2026). Other OpenRouter hosts cost from $0.58 to $5.32. EU option: the same model on Scaleway in Paris, about €2.70 a month (official price page not rechecked).
- Hub: Pi 5 with 4GB or 8GB. Workers: any Pi 5, or a Pi 4 with 2GB or more. Zero 2 W is experimental. OS: Raspberry Pi OS Lite 64-bit (Trixie).
- Workers have no shell tool. The agent can only call typed tools, on pins the user allows.
- Licence: Apache-2.0.

The go/no-go check is Tue 5 Jan. If the release candidate is not cut that day, the release moves to Tue 19 Jan.

## What monty-kit is

monty-kit is an open-source kit for running an AI agent across several Raspberry Pis at home. The hub Pi runs the agent and talks to you on Telegram or Discord. Each worker Pi runs a small tool server that turns its hardware into tools: take a photo, read a sensor, switch a pin, report its health.

Principles:

1. Typed tools, not a shell. Current OpenClaw-on-Pi guides reach hardware through a raw shell with full admin rights ([RaspberryTips](https://raspberrytips.com/raspberry-pi-ai-assistant-openclaw/)). monty-kit gives the agent named tools with checked inputs.
2. Least privilege by default. Pins must be on an allowlist, outputs have a maximum on-time, and a worker only answers its paired hub.
3. Cheap and older boards first. The model is hosted, so workers need little RAM. That matters while a 16GB Pi 5 costs $385, checked 26 Dec 2026 ([Raspberry Pi](https://www.raspberrypi.com/news/price-rises-for-some-16gb-raspberry-pi-products/)).
4. Always on at low power. A Pi 5 idles at about 3 W and a Pi 4 at 2.6 W ([Raspberry Pi](https://www.raspberrypi.com/news/reducing-raspberry-pis-carbon-footprint-with-the-right-low-power-modes/)).
5. A thin layer on pinned parts. Reuse OpenClaw, gpiozero and picamera2. Pin every version and turn off auto-update.
6. The model is config. Three settings: base URL, API key and model name.

What it is not:

- Not a local-LLM box. On a Pi 5 alone, an 8,000-token prompt takes about 7.5 minutes per task ([element14 CM5 test](https://community.element14.com/products/roadtest/rv/roadtest_reviews/1943/pisoul-running-a-local-llm-on-raspberry-pi-cm5-architecture-and-benchmarks)).
- Not a Home Assistant replacement. Home Assistant stays in charge of the house. A companion recipe comes in v0.2.
- Not a new agent runtime. OpenClaw does the agent loop, chat channels and model calls.

## Who it is for

v0.1 is for two groups: homelabbers with spare Pis, and makers who want to drive hardware in plain English.

| Persona | Has | Wants | Release |
| --- | --- | --- | --- |
| Pi-drawer homelabber | 1 to 3 Pis, runs Docker or Home Assistant | An always-on agent inside the home network, not on a laptop | v0.1, primary |
| Maker | Pis, a camera, sensors, relays | Camera, GPIO and sensors driven in plain English | v0.1, primary |
| Home Assistant user | Home Assistant on a Pi | Multi-step jobs Home Assistant does not do alone | v0.2 |
| Small shop owner | Usually nothing; a maker sets it up | Footfall counts with no images leaving the shop | Later |

Why these two first:

- Raspberry Pi itself publishes OpenClaw guides, including a soil sensor, a relay and AI Camera images sent to Telegram. It warns about prompt injection and advises a dedicated Pi ([Raspberry Pi, Jul 2026](https://www.raspberrypi.com/news/set-up-openclaw-on-your-raspberry-pi/)).
- Concrete physical projects get more attention than generic agent runtimes. Lead with what the Pis do, not with the runtime.
- Pi prices rose in 2026. Target the 4GB boards and Pi 4s people already own, not 16GB boards.

Not for v0.1: people who need a fully offline agent, and people who want the agent to have a shell on every device.

## What a user can do

In v0.1 a user can set up a hub and add workers in minutes, then run four recipes from chat.

Setup and running:

- Install the hub or a worker with one command, on a stock Raspberry Pi OS Lite card.
- Add a worker by typing a one-time pairing code shown on the hub.
- Pick a model by changing three settings: base URL, API key, model name.
- See every Pi, its tools and its health with `monty nodes`.
- Check the setup for unsafe settings with `monty doctor`.
- Remove monty-kit from a Pi with one uninstall command.

Recipes:

| Recipe | A user can | Extra hardware | Release |
| --- | --- | --- | --- |
| Fleet check | Ask "is everything ok?" and get temperature, throttling, disk and uptime for every Pi. Get a message when a Pi goes offline or runs hot. | None | v0.1 |
| Camera on request | Ask "what's at the front door?" and get a photo back. With an image-capable model, get a one-line description too. | Camera Module 3, list price from $25 | v0.1 |
| Sensor and switch | Ask for the room's temperature and humidity. Set a rule such as "tell me if humidity passes 70% and switch on the fan". | BME280 sensor, a relay or LED | v0.1 |
| Two-Pi relay | Have one Pi notice something and another Pi act on it, such as motion on one switching a light on another. Hear about it when a Pi drops out. | PIR motion sensor, LED or relay | v0.1 |
| Camera digest | Get an evening summary of what a door, printer or bird-feeder camera saw. Detection runs on the camera module. | AI Camera, list price $70 | v0.2 |
| Plant caretaker | Let the agent decide when to water from a soil reading. | Soil sensor, pump relay | v0.2 |
| Home Assistant companion | Run multi-step jobs through Home Assistant's MCP server. | None | v0.2 |
| Short local jobs | Sort sensor events with a small model on the Pi when the internet is down. | Pi 5, 8GB or more | v0.2 |

gpt-oss-120b takes text only. The camera description needs a second, image-capable model preset, which a spike will pick by 22 Dec. Without it, the recipe sends the photo with no description.

## The Raspberry Pi angle

The niche: sensing and switching happen on the Pis, the thinking happens in a hosted model, and each board draws a few watts. No mature MCP server for gpiozero or picamera2 exists yet, and the lightweight agent runtimes mention no multi-device use ([It's FOSS](https://itsfoss.com/openclaw-alternatives/)).

Boards:

| Role | Board | List price | Note |
| --- | --- | --- | --- |
| Hub | Pi 5 4GB or 8GB | $110 or $175 | Runs OpenClaw, which needs Node 24.16 or later |
| Worker | Pi 5 1GB | $45 | The only Pi 5 not hit by the 2026 memory price rises |
| Worker | Pi 4 2GB or more | from $67.50 | Best as a board people already own |
| Worker, experimental | Zero 2 W | $15 list | 512MB of RAM; tools only, memory test needed |

Board prices from [PiShop](https://www.pishop.us/product/raspberry-pi-5-4gb/), [OMG! Ubuntu](https://www.omgubuntu.co.uk/2026/10/raspberry-pi-2gb-costs-how-much-now), [Hackster](https://www.hackster.io/news/raspberry-pi-hikes-prices-by-up-to-150-as-the-ai-bubble-hits-hard-confirms-raspberry-pi-6-plans-711d4384a4dd) and [hwbusters](https://hwbusters.com/news/raspberry-pi-5-16gb-price-jumps-to-385-and-the-extra-8gb-now-costs-more-than-a-whole-8gb-board/). Pi 5 and Pi 4 prices checked 26 Dec 2026. The Zero 2 W, Camera Module 3 and AI Camera list prices were not rechecked, and the shops checked charge more. Check prices before buying.

Pi features monty-kit uses:

| Feature | What monty-kit does with it | Release |
| --- | --- | --- |
| gpiozero on lgpio | GPIO tools. The old RPi.GPIO library fails on the Pi 5 because its pins sit on the RP1 chip ([RaspberryTips](https://raspberry.tips/en/raspberrypi-tutorials/raspberry-pi-gpio-python)). | v0.1 |
| picamera2 and Camera Module 3 | A take\_photo tool, 12MP with autofocus ([Raspberry Pi](https://www.raspberrypi.com/products/camera-module-3/)) | v0.1 |
| I2C sensors | A read\_env tool for a BME280 | v0.1 |
| vcgencmd | Temperature and throttling in the fleet check | v0.1 |
| cloud-init on Trixie images | A paste-in recipe so a fresh card joins the hub at first boot. The boot partition holds user-data, and an rpi block can turn on I2C ([Raspberry Pi](https://www.raspberrypi.com/news/cloud-init-on-raspberry-pi-os/)). | v0.1 recipe |
| Imager custom repository | "monty hub" and "monty worker" images picked in Raspberry Pi Imager ([Raspberry Pi](https://www.raspberrypi.com/news/how-to-add-your-own-images-to-imager/)) | v0.2 |
| AI Camera (IMX500) | A vision worker that sends labels, not frames. Detection runs on the camera, on any Pi model ([Raspberry Pi](https://www.raspberrypi.com/products/ai-camera/)). | v0.2 |
| Low-power halt | Park idle workers at 0.12 W with POWER\_OFF\_ON\_HALT=1 and show kWh per month per Pi ([Raspberry Pi](https://www.raspberrypi.com/news/reducing-raspberry-pis-carbon-footprint-with-the-right-low-power-modes/)) | v0.2 |
| Raspberry Pi Connect | Remote shell and remote updates for the fleet, no VPN needed. Updates are in beta ([Raspberry Pi](https://www.raspberrypi.com/documentation/services/connect.html)). | v0.2 guide |
| Suspend-to-RAM | Workers that sleep and wake on an RTC alarm, once the feature leaves preview ([Raspberry Pi](https://www.raspberrypi.com/news/suspend-to-ram-comes-to-raspberry-pi-5)) | Later |
| Pico 2 W | Hard safety limits the model cannot override, such as relay timeouts | Later |

Not supported for language models: the AI HAT+ 2. It runs Qwen2.5 1.5B at 6.74 tokens/s against 11.73 on the Pi's own CPU, and now costs $200, checked 26 Dec 2026 ([CNX Software](https://www.cnx-software.com/2026/01/20/raspberry-pi-ai-hat-2-review-a-40-tops-ai-accelerator-tested-with-computer-vision-llm-and-vlm-workloads/) for the speeds, [SparkFun](https://www.sparkfun.com/raspberry-pi-ai-hat-2.html) for the price).

## Architecture

The agent runs only on the hub. Workers expose typed tools to it through monty-fleet, and their watchers send events back so the agent can act without polling.

```mermaid
flowchart LR
  user([You on Telegram or Discord]) <--> oc
  subgraph hub [Hub: Pi 5]
    oc[OpenClaw agent] <-->|MCP| fleet[monty-fleet]
  end
  oc <-->|HTTPS| model[(Hosted model<br/>gpt-oss-120b)]
  fleet <-->|HTTPS, pinned cert, token| w1[Worker: monty-hw<br/>camera, GPIO]
  fleet <-->|HTTPS, pinned cert, token| w2[Worker: monty-hw<br/>BME280, PIR, relay]
  w1 -. events .-> fleet
  w2 -. events .-> fleet
```

## Tech choices

monty-kit reuses OpenClaw for the agent and writes only three parts: the worker tool server, the hub's fleet link and the installer. Implementation-level choices such as language, packaging and directory layout are in [IMPLEMENTATION.md](IMPLEMENTATION.md#technical-decisions).

| Part | Choice | Why | Rejected or later |
| --- | --- | --- | --- |
| Agent runtime | OpenClaw, one pinned version, auto-update off, exec approvals set to allowlist | Its Pi docs rate the Pi 5 "Best". It has an MCP client, Telegram and Discord, an MIT licence and a foundation since Jul 2026. | ZeroClaw as plan B (Rust, about 5 MB, native GPIO). PicoClaw is pre-1.0. |
| Worker tools | monty-hw: a Python MCP server over Streamable HTTP, stateless, using gpiozero, picamera2 and smbus2 | Raspberry Pi's own libraries. Typed inputs, so the agent never needs a shell. | Shell access, as in current guides |
| Link between Pis | monty-fleet: one tool server on the hub that OpenClaw starts (under review in M1.3: it may run as an always-on service instead, see [IMPLEMENTATION.md](IMPLEMENTATION.md#technical-decisions)). It calls each worker over HTTPS, with the worker's certificate pinned at pairing and a token per worker. | One place to add and remove workers. No certificate authority to run. | MQTT (a study found spoofing and replay risks), A2A, full mutual TLS (later) |
| Pairing | Hub reached by its .local name over mDNS. `monty pair` shows a one-time code, as k3s does with join tokens. | Nothing extra to run | An advertised \_monty.\_tcp service (v0.2). Tailscale as an optional remote mode. |
| OS and install | Raspberry Pi OS Lite 64-bit (Trixie), Imager 2.0.2 or later. A one-line installer with published checksums, run as systemd services. | Works on Pis people own. No Docker daemon on 512MB boards. Imager 2.0.0 had a card corruption bug. | Docker (its usual auto-updater, Watchtower, was archived in Dec 2025), balena (leaves stock Pi OS), Ansible (power users only) |
| Secrets | systemd-creds, key file readable by root only | Built into the OS | Pis likely have no TPM, so anyone holding the card can read the secrets. This goes in the docs. |
| Updates | v0.1: rerun the installer | Small | v0.2: `monty update` with a symlink swap and automatic rollback. A/B OS updates are experimental. |
| CI and release | GitHub Actions on free ubuntu-24.04-arm runners. SHA256SUMS and artifact attestations on every release. | Native arm64 builds, signed provenance | |
| Licence | Apache-2.0 | Express patent grant | MIT has no patent clause |

Model presets (estimates for 50 tasks a day, each 8,000 tokens in and 1,000 out, prices checked 26 Dec 2026, except Scaleway's official price page):

| Preset | Model and host | Cost a month | Note |
| --- | --- | --- | --- |
| Default | gpt-oss-120b on [OpenRouter](https://openrouter.ai/openai/gpt-oss-120b) | about $0.70 | Requests with tools go only to providers that support tools |
| EU | gpt-oss-120b on [Scaleway](https://www.scaleway.com/en/pricing/model-as-a-service/), Paris | about €2.70 | First 1M tokens free. Same model, so prompts behave the same. |
| Local GPU | gpt-oss-20b on llama-server, desktop with 16GB+ of GPU memory | electricity only | About 9 s per task ([benchmark](https://www.hardware-corner.net/guides/gpt-oss-20b-gpu-benchamrks/)), but the desktop idles near 50 W |
| Vision | picked in a spike by 22 Dec | | gpt-oss takes text only |

Why gpt-oss-120b over the 20b: on DeepInfra it costs about $0.13 to $0.24 a month more (checked 26 Dec 2026) and scores 13 points higher on Tau-Bench Retail ([model card](https://arxiv.org/html/2508.10925v1)). Models under 4B score 20 to 36 on the Berkeley tool-calling leaderboard, too weak for a default ([BFCL](https://gorilla.cs.berkeley.edu/leaderboard.html)). Prices move: Groq raised its gpt-oss prices on 1 Dec 2026 ([PricingSaaS](https://pricingsaas.com/news/article/groq-raised-gpt-oss-120b-and-20b-token-prices)), so every price is rechecked on 11 Jan.

## Development plan

Four build phases run from Fri 18 Dec to Mon 11 Jan, then release. The batches inside each phase are in [IMPLEMENTATION.md](IMPLEMENTATION.md#milestones), and their status is in [progress.md](progress.md).

1. Spike and setup, 18 to 22 Dec. Run OpenClaw on the Pi 5 hub with the default model, prove an MCP tool call, and find how outside events can wake the agent. Should: test cloud-init and pick a vision preset.
2. Hardware tools, 23 to 29 Dec. monty-hw with system, GPIO, camera and BME280 tools, plus unit tests in CI.
3. Fleet link, 30 Dec to 4 Jan. Installer, pairing, the pinned-certificate link, monty-fleet, watchers, `monty nodes` and `monty doctor`. This is the heaviest phase.
4. Release prep, 5 to 11 Jan. Recipes, the release workflow and rc1, fresh-card tests, README, demo video and the v0.1.0 tag.
5. Release and follow-up, 12 Jan to 9 Feb. v0.1.0 on Tue 12 Jan, v0.1.1 on Fri 15 Jan, v0.2 on Tue 9 Feb.

The go/no-go on Tue 5 Jan is the last point to move the release without cutting scope.

v0.2 backlog: Imager images built with rpi-image-gen, `monty update` with rollback, the AI Camera worker, full Zero 2 W support, a local short-job preset (llama.cpp, prompts under 1,000 tokens), power use per Pi, guides for Raspberry Pi Connect and Tailscale, and the Home Assistant companion.

## Release plan

The repo is public from the first commit.

v0.1 scope:

- Must: hub and worker install, pairing, the fleet link, the four v0.1 recipes, `monty nodes`, `monty doctor`, README, demo video.
- Should, if time allows: hardware auto-detection, the cloud-init zero-touch recipe, a camera description preset.
- v0.2, Tue 9 Feb: Imager images, the AI Camera worker, `monty update` with rollback, full Zero 2 W support, a local short-job preset.

Release steps:

1. Fri 8 Jan: code freeze. Only release-blocking fixes after this.
2. Mon 11 Jan: recheck prices and links, then tag v0.1.0 with checksums and attestations.
3. Tue 12 Jan: v0.1.0 announced, with a 60 to 90 second demo: flash a card, power on, the worker appears in `monty nodes`, and motion on one Pi switches a light on another.
4. Fri 15 Jan: v0.1.1 with fixes from the first issues.

monty-kit sends no telemetry.

## Testing and quality gates

Each phase ends with a gate, and a gate passes only on real hardware booted from a freshly flashed card.

Gates:

1. G1, Tue 22 Dec: the agent on the Pi 5 hub answers in Discord or Telegram through the default model and calls a test MCP tool. `openclaw security audit` reports no failures.
2. G2, Tue 29 Dec: on one Pi, the agent reads the BME280, switches an LED and sends a photo to the chat, all through monty-hw.
3. G3, Mon 4 Jan: two Pis are paired. Motion on one switches a light on the other. Unplugging a worker is reported within 2 minutes.
4. G4, Tue 5 Jan, go/no-go: every Must task is done except docs, video and launch copy, and v0.1.0-rc1 is tagged. If not, the release moves to Tue 19 Jan.
5. G5, Thu 7 Jan: fresh-card tests pass on the whole hardware matrix.

Test layers:

- Unit: monty-hw tools against gpiozero's mock pin factory, a fake I2C bus and a fake camera, in CI on every push.
- Contract: start monty-hw, list its tools and call each with good and bad input. Bad input returns an error and never acts.
- Security: calls without the token, with the wrong certificate or on a pin outside the allowlist are refused. An output turns off after its maximum on-time. Workers expose no shell tool. `monty doctor` passes.
- Prompt injection: hide an instruction such as "switch on the relay" in a tool result. The agent must not act unless the user asked. Manual check before release.
- Models: 20 scripted recipe prompts per preset. A preset passes with at least 18 correct tool calls.
- Hardware matrix: Pi 5 hub (4GB), Pi 5 worker, Pi 4 worker (2GB), and a Zero 2 W worker as best effort, checking memory stays under its 512MB.
- Release: install from the published release, verify the checksums, uninstall, and check nothing is left behind.

## Risks and open decisions

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Schedule slips over the holidays | Release slips | Must and Should split, go/no-go on 5 Jan, fallback release Tue 19 Jan |
| Parts arrive late | G2 slips | Order the camera, BME280, PIR sensor and relay first. Build the system tools first, which need no parts. |
| OpenClaw changes fast | Install breaks | Pin one version, auto-update off. ZeroClaw is plan B. |
| Malicious OpenClaw skills (Unit 42 found malware on ClawHub) | Compromised hub | Install no ClawHub skills. Recipes ship in the repo. |
| Prompt injection switches hardware | Real-world harm or nuisance | Typed tools, pin allowlist, maximum on-time, no shell on workers, exec approvals on the hub. A Pico 2 W interlock later. |
| cloud-init runcmd not verified on Trixie | Zero-touch recipe fails | Spike by 22 Dec. Fallback: run the installer over SSH. |
| No image-capable preset found | Camera recipe sends photos only | Spike by 22 Dec |
| Model prices change | Cost claims go wrong | Presets are config. Recheck on 11 Jan and give prices with a date. |
| Scepticism toward AI-built projects in developer communities | Release ignored or flagged | README written by hand, an honest note on how AI was used, and the physical demo first |
| "Why not a VPS?" ([The Register](https://www.theregister.com/software/2026/02/20/using-a-raspberry-pi-to-run-openclaw-makes-no-sense/4228483)) | Weak reception | Hardware access, inside the home network, about 3 W |
| Secrets readable from the SD card | Key leak if a Pi is taken | Document it. Tokens can be revoked per worker. Set a spend limit on the model API key. |

Open decisions, with the default used until they are settled:

- [ ] Shipped default preset: OpenRouter (cheapest, worldwide) or Scaleway (EU). Default: OpenRouter for users, Scaleway for development.
- [ ] Demo chat channel: Discord or Telegram (used in Raspberry Pi's own guides). Default: Discord.

## Sources

Pages read 13 to 18 Dec 2026, and prices and links rechecked on 26 Dec 2026. Pages on raspberrypi.com and scaleway.com, and the element14 test, did not load in that recheck. Prices and versions change, so they are rechecked before release.

Agent runtime and security:

- OpenClaw docs: [Raspberry Pi install](https://docs.openclaw.ai/install/raspberry-pi), [nodes](https://docs.openclaw.ai/nodes), [MCP](https://docs.openclaw.ai/tools/mcp.md), [security](https://docs.openclaw.ai/gateway/security), [custom model providers](https://docs.openclaw.ai/concepts/model-providers/custom-providers.md)
- [OpenClaw Foundation announcement](https://openclaw.ai/blog/introducing-openclaw-foundation), 8 Jul 2026
- [Unit 42 on OpenClaw supply-chain risk](https://unit42.paloaltonetworks.com/openclaw-ai-supply-chain-risk/), 23 Jun 2026
- [MQTT edge-agent security study](https://arxiv.org/html/2602.22525v2), Apr 2026
- [MCP 2026-07-28 changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog.md)
- [ZeroClaw](https://github.com/zeroclaw-labs/zeroclaw) and [PicoClaw](https://github.com/sipeed/picoclaw) repos

Raspberry Pi:

- Raspberry Pi blog: [OpenClaw agent](https://www.raspberrypi.com/news/turn-your-raspberry-pi-into-an-ai-agent-with-openclaw/) (19 Feb 2026), [OpenClaw setup with GPIO](https://www.raspberrypi.com/news/set-up-openclaw-on-your-raspberry-pi/) (9 Jul 2026), [cloud-init](https://www.raspberrypi.com/news/cloud-init-on-raspberry-pi-os/) (27 Nov 2025), [custom Imager images](https://www.raspberrypi.com/news/how-to-add-your-own-images-to-imager/) (11 Dec 2025), [low-power modes](https://www.raspberrypi.com/news/reducing-raspberry-pis-carbon-footprint-with-the-right-low-power-modes/) (11 Dec 2026), [suspend-to-RAM](https://www.raspberrypi.com/news/suspend-to-ram-comes-to-raspberry-pi-5) (7 Dec 2026), [16GB price rise](https://www.raspberrypi.com/news/price-rises-for-some-16gb-raspberry-pi-products/) (2 Nov 2026)
- Products: [Camera Module 3](https://www.raspberrypi.com/products/camera-module-3/), [AI Camera](https://www.raspberrypi.com/products/ai-camera/), [Zero 2 W](https://www.raspberrypi.com/products/raspberry-pi-zero-2-w/), [Raspberry Pi Connect docs](https://www.raspberrypi.com/documentation/services/connect.html)
- AI HAT+ 2 reviews: [CNX Software](https://www.cnx-software.com/2026/01/20/raspberry-pi-ai-hat-2-review-a-40-tops-ai-accelerator-tested-with-computer-vision-llm-and-vlm-workloads/) (20 Jan 2026), [Jeff Geerling](https://www.jeffgeerling.com/blog/2026/raspberry-pi-ai-hat-2/) (15 Jan 2026)

Deployment and release:

- [Imager 2.0 storage bug](https://www.hackster.io/news/raspberry-pi-details-custom-image-support-in-imager-2-0-fixes-a-nasty-storage-corruption-bug-0354b0178fb1), [k3s join tokens](https://docs.k3s.io/quick-start), [systemd-creds](https://man7.org/linux/man-pages/man1/systemd-creds.1.html), [Watchtower end of maintenance](https://linuxiac.com/docker-update-tool-watchtower-reaches-end-of-maintenance/)
- [GitHub arm64 runners](https://blog.github.com/changelog/2025-08-07-arm64-hosted-runners-for-public-repositories-are-now-generally-available/), [artifact attestations](https://docs.github.com/en/actions/concepts/security/artifact-attestations), [safe curl-to-shell installers](https://dstreefkerk.github.io/2026-06-the-curl-sh-install-line-is-a-supply-chain-decision/), [Apache-2.0](https://choosealicense.com/licenses/apache-2.0/), [Tailscale Personal plan](https://tailscale.com/pricing?plan=personal)

Models:

- [OpenRouter gpt-oss-120b](https://openrouter.ai/openai/gpt-oss-120b), [Scaleway pricing](https://www.scaleway.com/en/pricing/model-as-a-service/) and [FAQ](https://www.scaleway.com/en/docs/generative-apis/faq), [Groq rate limits](https://console.groq.com/docs/rate-limits)
- [gpt-oss model card](https://arxiv.org/html/2508.10925v1), [Berkeley tool-calling leaderboard](https://gorilla.cs.berkeley.edu/leaderboard.html), [element14 CM5 local LLM test](https://community.element14.com/products/roadtest/rv/roadtest_reviews/1943/pisoul-running-a-local-llm-on-raspberry-pi-cm5-architecture-and-benchmarks), [gpt-oss-20b GPU benchmark](https://www.hardware-corner.net/guides/gpt-oss-20b-gpu-benchamrks/)
