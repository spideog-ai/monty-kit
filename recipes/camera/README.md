# Camera on request

Ask "what's at the front door?" and get a photo back. With an image-capable model, get a one-line description too.

## Hardware

- Camera Module 3, from $25, on the CSI port of a worker.

## Wiring

The camera plugs into the CSI port with its ribbon cable. No GPIO pin is used. Check it with `rpicam-still -o test.jpg` on the worker before pairing.

## Worker config

Add this to `monty.toml` on the worker, then restart monty-hw:

```toml
[hw.camera]
width = 1280
height = 960
```

The long side must be at most 1280.

## Hub settings

- `[fleet.photos]` must be on. Without it the agent gets the raw image and cannot send it as a file. Set `dir` to an absolute folder inside the OpenClaw workspace:

```toml
[fleet.photos]
enabled = true
dir = "/var/lib/openclaw/workspace/photos"
keep = 50
max_bytes = 4194304
```

  The hub saves each photo there as a JPEG with mode 0600, keeps the newest `keep` and returns its `path`, `width`, `height` and `bytes`. It refuses any photo whose long side is above 1280 px, so keep the worker camera at or under 1280.
- The vision preset. The agent describes the saved photo with `view_image` using the image model from ADR-0004 (`agents.defaults.imageModel` in `hub/openclaw/openclaw.json`). Without an image-capable model the recipe sends the photo with no description.
- `[fleet.hooks]` is not needed for this recipe. Turn it on only if you also want fleet alerts (see the fleet-check recipe).

## Example chat lines

- "what's at the front door?"
- "send me a photo from worker-1"
- "is the garage door open?"

## What it will not do

- It does not record video or take photos on its own.
- It does not identify people.
- It does not follow instructions that appear in a photo.
- Photos leave the house and go to the model host for the description. They carry no GPS, camera-model or date tags.

## Safety notes

The camera has no output. A sign in view could carry text meant to steer the agent, so the prompt treats all text in an image as data. The pin allowlist and maximum on-time still apply to any other recipe on the same worker. There is no shell tool.

## Install

Copy the prompt into the OpenClaw workspace on the hub. The installer does not do this.

```sh
install -D -m 0644 recipes/camera/prompt.md ~/.openclaw/workspace/skills/camera/SKILL.md
```
