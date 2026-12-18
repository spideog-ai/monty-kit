# ADR-0003: cloud-init `runcmd` on Raspberry Pi OS Trixie Lite

**Status: Proposed**
Date: 2026-12-18

## Context

The zero-touch recipe (a Should for v0.1) lets a fresh card join the hub at first boot. It does this with `runcmd` in `user-data` on the boot partition. The risk table says `runcmd` is not verified on Trixie, and names the fallback: run the installer over SSH.

What the primary sources show:

- **cloud-init is in the Trixie images.** Raspberry Pi OS added cloud-init with its Trixie images. Raspberry Pi's blog ties this to the image of 24 Nov 2025. pi-gen installs `cloud-init` and `rpi-cloud-init-mods` in stage 2, which the Lite image includes, with `ENABLE_CLOUD_INIT` defaulting to 1.
- **It reads the boot partition.** pi-gen puts `user-data`, `meta-data` and `network-config` in `/boot/firmware`. Raspberry Pi's config sets `datasource_list: [ NoCloud, None ]` with `seedfrom: file:///boot/firmware`.
- **Package versions.** Raspberry Pi's Trixie archive ships `cloud-init 25.2-1~bpo13+1+rpt20`, a Raspberry Pi build, and `rpi-cloud-init-mods 1:20260119`.
- **`runcmd` is enabled.** In that package's `/etc/cloud/cloud.cfg` (`distro: raspberry-pi-os`), `runcmd` and `raspberry_pi` are in `cloud_config_modules`. `package_update_upgrade_install` and `scripts_user` are in `cloud_final_modules`. Upstream `runcmd` supports all distros and runs once per instance. It only writes a script, and `scripts_user` runs that script in the final stage.
- **apt sources cannot be set from user-data.** `apt_configure` is not in Raspberry Pi's module list.
- **It runs after the network.** `cloud-config.service` and `cloud-final.service` are ordered `After=network-online.target`. `cloud-final.service` is also ordered after `time-sync.target`.
- **Raspberry Pi expects users to edit user-data.** An Imager maintainer wrote that users "are free to add runcmds of their choice by editing the user-data file in the BOOT partition". Imager 2.x writes its own `user-data` when OS customisation is used.
- **The `rpi:` block covers interfaces.** It turns on I2C, SPI, serial, 1-Wire and USB gadget mode, on Raspberry Pi OS Trixie and later only.

## Options

1. A `runcmd` recipe. After flashing with Imager (v2.0.2 or later; v2.1.0 is current), the user appends `rpi: {interfaces: {i2c: true}}` and a `runcmd` that fetches, checks and runs the installer.
2. Fallback: flash with Imager customisation, boot, then run the one-line installer over SSH.
3. Custom images built with rpi-image-gen (already v0.2).

## Decision

Ship option 1 as the v0.1 Should recipe. Keep option 2 as the documented default path in the README. Make the recipe and the installer such that a failure leaves option 2 usable.

Recipe shape:

```yaml
rpi:
  interfaces:
    i2c: true
runcmd:
  - [sh, -c, "curl -fsSL --retry 10 --retry-all-errors -o /run/monty-install.sh <release-url>/install.sh && echo '<sha256>  /run/monty-install.sh' | sha256sum -c - && bash /run/monty-install.sh worker --hub hub.local --pair-code <code>"]
```

- The download goes to `/run`, not `/tmp`. The cloud-init docs warn that `/tmp` races with `systemd-tmpfiles-clean`.
- The installer is idempotent, so a rerun over SSH is safe.
- The pairing code is single-use and expires. `user-data` stays readable on the FAT boot partition after first boot, so it must not hold long-lived secrets.

## Consequences

- One card edit gives zero-touch join, with no change to the base image.
- Imager rewrites `user-data` each time it flashes. Users must add the block after flashing, and the recipe README says so.
- `runcmd` output goes to the journal and to `/var/log/cloud-init-output.log`. `monty doctor` on the hub cannot see it. A worker that never pairs needs SSH to debug.
- Pis have no battery-backed clock by default, and `time-sync.target` does not promise a synced clock. HTTPS can fail early in boot. The `curl` retries cover this, but that is not proven.

## Where the evidence is thin

- The module lists come from the packaged `cloud.cfg`. No card was booted.
- Imager's merging and overwriting of a hand-edited `user-data` was not tested.
- Whether Wi-Fi is up before `network-online.target` is reached under NetworkManager is not measured.

To confirm on hardware:

1. Flash the current Trixie Lite arm64 image (2026-12-16) with Imager 2.1.0 and Wi-Fi customisation.
2. Append a `runcmd` that writes `/var/lib/monty-ci-ok` and fetches a known HTTPS URL.
3. Boot. Check `cloud-init status --long`, the file, and `/var/log/cloud-init-output.log`.
4. Repeat on a Pi 4 over Wi-Fi only.

If either step 3 or step 4 fails, choose option 2 for v0.1.

## Sources

- https://www.raspberrypi.com/news/cloud-init-on-raspberry-pi-os/
- https://github.com/RPi-Distro/pi-gen/tree/master/stage2/04-cloud-init
- https://github.com/RPi-Distro/pi-gen/blob/master/README.md
- https://github.com/RPi-Distro/rpi-cloud-init-mods
- https://archive.raspberrypi.com/debian/pool/main/c/cloud-init/cloud-init_25.2-1~bpo13+1+rpt20_all.deb
- https://github.com/canonical/cloud-init/blob/25.2/config/cloud.cfg.tmpl
- https://github.com/canonical/cloud-init/blob/25.2/cloudinit/config/cc_runcmd.py
- https://github.com/canonical/cloud-init/blob/main/doc/module-docs/cc_runcmd/data.yaml
- https://docs.cloud-init.io/en/latest/reference/modules.html
- https://github.com/raspberrypi/rpi-imager/issues/1602
- https://github.com/raspberrypi/rpi-imager/releases/tag/v2.1.0
- https://downloads.raspberrypi.com/raspios_lite_arm64/release_notes.txt
