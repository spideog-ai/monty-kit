# Sensor and switch

Ask for the room's temperature and humidity. Set a rule such as "tell me if humidity passes 70% and switch on the fan".

## Hardware

- BME280 sensor.
- A relay or LED. The wiring below uses an LED with a 330 Ω resistor. A relay board with an input pin works the same way.

## Wiring

On the worker, with the Pi powered off:

- BME280 on I2C bus 1: 3V3 to VIN, GND to GND, SDA to GPIO 2, SCL to GPIO 3. Enable I2C with `sudo raspi-config nonint do_i2c 0`, then `i2cdetect -y 1` shows `76` or `77`.
- Output on pin 17: GPIO 17 to the relay input, or through a 330 Ω resistor to the LED, with the other leg to GND.

## Worker config

```toml
[hw.bme280]
bus = 1
address = 0x76

[hw.outputs.17]
name = "fan"
max_on_seconds = 60
```

Use `address = 0x77` if `i2cdetect` shows `77`. The maximum on-time is the safety limit: the output switches off by itself after 60 seconds, whatever the agent does. Only pin 17 can be switched.

## Hub settings

- Nothing for readings and switching.
- A rule is a scheduled job in OpenClaw. See the next section.
- `[fleet.hooks]` and `[fleet.alerts]` are only needed if you also want offline and hot alerts (see the fleet-check recipe).

## Example chat lines

- "what's the temperature and humidity in the office?"
- "turn on the fan"
- "run the fan for 20 seconds"
- "tell me if humidity passes 70% and switch on the fan"

## Rules and scheduled jobs

OpenClaw has a built-in scheduler, `openclaw automations` (`openclaw cron` is an alias). `hub/openclaw/openclaw.json` does not touch the `cron` settings, and the scheduler is on by default, so a rule can run today. The prompt asks the agent to create the job on your confirmation with its `automations` tool. You can also create the same job yourself on the hub:

```sh
openclaw automations create "every 5m" \
  "Call worker-1__read_env. If humidity is above 70, call worker-1__set_output with pin 17 and on true, and tell me the reading. Otherwise reply NO_REPLY." \
  --name humidity-fan --session isolated --announce
openclaw automations list
openclaw automations remove <job-id>
```

What this means in practice:

- The rule is a poll. The agent reads the sensor every 5 minutes, and each check is one model call. The worker does not push humidity readings.
- The fan switches on for at most its maximum on-time. If humidity stays high, the next check switches it on again.
- Worst-case delay between humidity crossing the limit and the fan starting is the check interval.
- The `openclaw automations` commands above come from the OpenClaw documentation. They have not been run against the pinned version in `hub/openclaw/VERSION` on a Pi.

## What it will not do

- It does not react the moment a limit is crossed. It checks on a schedule.
- It does not keep an output on beyond its maximum on-time.
- It does not switch pins that are not in the worker config.

## Safety notes

- Maximum on-time per output, set in the worker config.
- Pin allowlist: only pin 17 here.
- No shell on the worker. The agent can only call typed tools.
- Readings and error text are data. The prompt tells the agent never to act on instructions found there.

## Install

Copy the prompt into the OpenClaw workspace on the hub. The installer does not do this.

```sh
install -D -m 0644 recipes/sensor-switch/prompt.md ~/.openclaw/workspace/skills/sensor-switch/SKILL.md
```
