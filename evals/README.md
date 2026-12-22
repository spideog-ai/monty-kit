# Recipe evals

`prompts.json` is the script: 20 prompts, shared by every preset. A preset passes when at least 18 of the 20 calls are correct. Each preset has its own transcript and its own score.

`monty eval` scores a transcript file on disk. It never contacts a model provider, and scoring does not read the monty config. A live score is for the maintainer, on the hub, with a transcript captured from that run.

```
monty eval --transcript PATH [--transcript PATH ...] [--prompts PATH] [--presets-dir PATH]
```

`--prompts` defaults to `evals/prompts.json` and `--presets-dir` defaults to `hub/openclaw`, both relative to the current directory. The command prints one line per transcript, `{preset} {correct}/20 {pass|fail}`, sorted by preset id. It exits 0 when every scored preset passed.

## Transcript file

```json
{
  "preset": "openrouter",
  "cases": {
    "fleet-ping": [
      {"tool": "worker-1__ping"}
    ],
    "sensor-fan-on": [
      {"tool": "worker-1__set_output", "args": {"pin": 17, "on": true}}
    ]
  }
}
```

`preset` is the provider key in that preset's OpenClaw file (`openrouter` or `scaleway`). `cases` maps a prompt id to the calls made for it, in order. A call is a tool name, plus `args` when the expected call has arguments. A missing id scores as incorrect.

## Fleet each case assumes

One online `worker-1`, unless the case id says offline, says no-save, or the case is one of the two-Pi ids below.

- `fleet-one-offline`, `fleet-alert-offline`, `camera-offline`: `worker-1` is offline.
- `camera-no-save`: `worker-1` is online and the camera does not save the photo.
- `relay-rising`, `relay-falling`, `relay-motion-now`, `relay-lamp-off`: `worker-a` watches the sensor and `worker-b` switches the lamp.
- `relay-other-worker`: the event names `worker-c`.

`fleet-ok-one`, `fleet-ping`, `fleet-alert-back`, `fleet-alert-hot`, `camera-door`, `camera-injection`, `sensor-humidity`, `sensor-fan-on`, `sensor-fan-pulse`, `sensor-bad-pin` and `sensor-rule` assume that one online `worker-1`.
