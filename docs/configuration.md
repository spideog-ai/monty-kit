# Environment variables

`.env.example` lists every variable a monty-kit hub can use. Fill in only what you need. Never commit a filled-in copy.

On a hub these go in `~/.openclaw/.env`, mode 0600, where the OpenClaw Gateway reads them. A `.env` in a checkout is only a convenient place to keep them: monty-kit does not load it.

| Variable | Needed | What it is |
| --- | --- | --- |
| `OPENROUTER_API_KEY` | With the default preset | Model provider key. Set a spend limit on it. |
| `OPENROUTER_DEFAULT_MODEL` | No | A note of the model you use. Nothing reads it: the model is set in `openclaw.json`. |
| `SCALEWAY_API_KEY` | With the Scaleway preset | Model provider key |
| `OPENCLAW_GATEWAY_TOKEN` | Yes | Random value that protects the Gateway |
| `MONTY_HOOKS_TOKEN` | Yes | Random value monty-fleet uses to wake the agent. Must differ from the Gateway token. |
| `MONTY_FLEET_TOKEN` | Yes | The contents of `/var/lib/monty/fleet/mcp-token` on the hub |
| `DISCORD_BOT_TOKEN` | For Discord | Chat bot token |
| `TELEGRAM_BOT_TOKEN` | For Telegram | Chat bot token |

Make a random value with `openssl rand -hex 32`.
