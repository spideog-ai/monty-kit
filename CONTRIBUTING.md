# Contributing

Open an issue before a large change, so we can agree on it first.

## Set up

You need Python 3.13 and [uv](https://docs.astral.sh/uv/). No Pi is needed: the tests fake the hardware.

```sh
uv sync --locked
uv run ruff check
uv run ruff format --check
uv run pyright
uv run pytest
```

To try a change end to end, use the [simulator](sim/README.md).

## Rules

- Workers expose typed tools only. A shell, exec or eval tool will not be merged.
- Pin every dependency version. Nothing updates itself.
- No code comments except license headers, tool directives, public API docstrings and issue links.
- Keep hostnames, Wi-Fi names and IP addresses out of code, fixtures, logs and screenshots. Use `hub.local`, `worker-1.local` and `192.0.2.0/24`. Strip metadata from images.
- A pull request says what was run and what was not tested.
- If you change `uv.lock`, run `scripts/export-install-requirements.sh` and commit the result.

## Hardware reports

The most useful thing you can send right now is a result from a real Pi. Install it, try a [recipe](recipes/README.md), and open an issue with what worked and what did not.
