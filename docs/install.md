# Installing monty-kit

`install/install.sh` installs one role on one machine: `hub` runs `monty-fleet`, `worker` runs `monty-hw`. Run it as root on Raspberry Pi OS Trixie. If `uv` is not on the `PATH`, the script downloads the pinned version, checks its SHA256 and keeps it in `/opt/monty/bin`, where uninstall removes it.

## From the release tarball

Download `monty-kit-<version>.tar.gz`, `install.sh`, `uninstall.sh` and `SHA256SUMS` from the [release](https://github.com/spideog-ai/monty-kit/releases) into one directory. Check them, then install one role:

```sh
sha256sum -c --ignore-missing SHA256SUMS
sudo bash install.sh --role worker --tarball monty-kit-<version>.tar.gz
sudo bash install.sh --role hub --tarball monty-kit-<version>.tar.gz
```

The script checks the tarball against `SHA256SUMS` (beside it, or pass `--sums FILE`) and stops on a mismatch. Add `--dry-run` to print every action and change nothing. Rerunning updates the install and keeps the config, certificate and tokens.

Build the tarball yourself with `scripts/build-installer-tarball.sh`. It writes the tarball, the wheel, both scripts and `SHA256SUMS` to `dist/`.

To also check that a download was built by this repository's release workflow, run `gh attestation verify <file> --repo spideog-ai/monty-kit`.

The cloud-init example in `install/cloud-init/user-data.example` needs the tag (such as `v0.1.0-rc1`) for `TAG`, the version (such as `0.1.0rc1`) for `VERSION`, and the `install.sh` line of `SHA256SUMS` for `REPLACE_WITH_SHA256`.

Remove it with `uninstall.sh`. It keeps `/etc/monty`, `/var/lib/monty` and the `monty` user unless you add `--purge`. Both accept `--dry-run`.

## The `monty` command and why it is a wrapper

`/usr/local/bin/monty` is a small wrapper around `/opt/monty/venv/bin/monty`. The token and key files are mode 0600 and owned by the `monty` service user, so the commands that read or write them must run as that user.

Run as root (use `sudo monty ...`), the wrapper drops to `monty` for the commands that touch service-owned state: `pair`, `join`, `revoke`, `unpair` and `nodes`. Those can read only files that `monty` can read, so a `--config` file must be readable by `monty`. After a successful `monty join`, the wrapper restarts `monty-hw.service` to load the new token. It decides this from the subcommand only, so `monty revoke join` does not restart anything.

`monty doctor` and `monty eval` only read files, so they run as you, with no privilege drop. Under `sudo`, `doctor` looks for the OpenClaw config in the home directory of the user who ran `sudo`. Pass `--openclaw PATH` if OpenClaw lives somewhere else.

## Use sudo for state commands

As a normal user, `monty` runs unchanged and cannot read the token files. It then prints `run with sudo: token files are 0600 monty`. Run `sudo monty nodes`, `sudo monty pair` and so on.

Typical flow:

```sh
sudo monty pair
sudo monty join hub.local <code> --name worker-1
sudo monty nodes
```

The worker's address defaults to `https://<name>.local:8765`. Use `--url` for another address, for example one in `192.0.2.0/24`.

## Regenerating `install/requirements.txt`

The installer installs hash-pinned dependencies from `install/requirements.txt`. It comes from `uv.lock`. Whenever `uv.lock` changes, run:

```sh
scripts/export-install-requirements.sh
```

and commit the result.
