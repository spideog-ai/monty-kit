# Setting up OpenClaw on the hub

The monty-kit installer sets up `monty-fleet`. It does not install OpenClaw, its config or the recipes. Do this once, after [installing the hub](install.md), from a checkout of this repo on the hub.

## 1. Install OpenClaw

Node 24.16 or later is required.

```sh
curl -fsSL https://deb.nodesource.com/setup_24.x | sudo -E bash -
sudo apt install -y nodejs
sudo npm install -g "openclaw@$(cat hub/openclaw/VERSION)"
```

## 2. Config and secrets

```sh
install -d -m 0700 ~/.openclaw
install -m 0600 hub/openclaw/openclaw.json ~/.openclaw/openclaw.json
(
  umask 077
  {
    echo "OPENCLAW_GATEWAY_TOKEN=$(openssl rand -hex 32)"
    echo "MONTY_HOOKS_TOKEN=$(openssl rand -hex 32)"
    echo "MONTY_FLEET_TOKEN=$(sudo cat /var/lib/monty/fleet/mcp-token)"
  } > ~/.openclaw/.env
)
```

Add `OPENROUTER_API_KEY=...` to `~/.openclaw/.env` with an editor, so the key stays out of your shell history. Then run `openclaw config validate`.

## 3. Start the Gateway and connect a chat

For Discord, install the plugin first, at the same version as OpenClaw:

```sh
openclaw plugins install "@openclaw/discord@$(cat hub/openclaw/VERSION)"
```

Then start the Gateway:

```sh
openclaw gateway install
sudo loginctl enable-linger "$(whoami)"
openclaw gateway start
```

Add your chat with the [Discord](https://docs.openclaw.ai/channels/discord) or [Telegram](https://docs.openclaw.ai/channels/telegram) guide, send the bot a message, and approve the code it returns with `openclaw pairing approve discord CODE` or `openclaw pairing approve telegram CODE`.

## 4. Add the recipes

```sh
for recipe in camera fleet-check sensor-switch two-pi-relay; do
  install -D -m 0644 "recipes/$recipe/prompt.md" "$HOME/.openclaw/workspace/skills/$recipe/SKILL.md"
done
systemctl --user restart openclaw-gateway.service
```

## 5. Alerts and events

To let motion and offline alerts wake the agent, give `monty-fleet` the same hook token the Gateway has:

```sh
grep '^MONTY_HOOKS_TOKEN=' ~/.openclaw/.env | cut -d= -f2- | sudo install -m 0600 -o monty -g monty /dev/stdin /var/lib/monty/fleet/hooks-token
```

Add this to `/etc/monty/monty.toml`, with `channel` and `to` set for your chat (`channel:ID` for a server channel, `user:ID` for a direct message), then run `sudo systemctl restart monty-fleet`:

```toml
[fleet.hooks]
enabled = true
token_file = "/var/lib/monty/fleet/hooks-token"
channel = "discord"
to = "channel:123"
```

## Check it

- Ask the agent which workers are paired. It calls `fleet_status`.
- `openclaw security audit` reports no critical findings.
- `openclaw plugins list` shows no plugin you did not add.
- `sudo monty doctor --openclaw ~/.openclaw/openclaw.json --env-file ~/.openclaw/.env` prints `no problems found`.
