# Installing monty-kit

`install/install.sh` installs one role on one machine: `hub` runs `monty-fleet`, `worker` runs `monty-hw`. Run it as root on Raspberry Pi OS Trixie. `uv` must already be installed.

## From the release tarball

Download `monty-kit-<version>.tar.gz` and `SHA256SUMS` from the release into one directory, then:

```sh
sudo bash install/install.sh --role worker --tarball monty-kit-<version>.tar.gz
sudo bash install/install.sh --role hub --tarball monty-kit-<version>.tar.gz
```

The script checks the tarball against `SHA256SUMS` (beside it, or pass `--sums FILE`) and stops on a mismatch. Add `--dry-run` to print every action and change nothing. Rerunning updates the install and keeps the config, certificate and tokens.

Build the tarball yourself with `scripts/build-installer-tarball.sh`. It writes the tarball, the wheel and `SHA256SUMS` to `dist/`.

Remove it with `install/uninstall.sh`. It keeps `/etc/monty`, `/var/lib/monty` and the `monty` user unless you add `--purge`. Both accept `--dry-run`.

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
