# Security notes

monty-kit is built so the agent can only call typed tools on pins you allow. It does not protect a Pi that someone else holds.

## Secrets on the SD card

The card is not encrypted. Anyone who takes it can read what is on it.

| Where | What | If the card is taken |
| --- | --- | --- |
| Hub, `~/.openclaw/.env` | Model API key, Gateway token, hook token, monty-fleet token | They can spend on your model account |
| Hub, `~/.openclaw/openclaw.json` and state | Chat channel settings and session history | They can read past chats. Treat the chat bot token as exposed. |
| Hub, `/var/lib/monty/fleet/workers.json` | The token for every paired worker | From inside your network they can call every worker's tools |
| Hub, `/var/lib/monty/fleet/mcp-token`, `hooks-token`, `/etc/monty/tls/key.pem` | Loopback tokens and the hub's TLS key | They can pose as your hub |
| Hub, the photo folder, if `[fleet.photos]` is on | Saved photos | They can see them |
| Worker, `/var/lib/monty/hw/token`, `/etc/monty/tls/key.pem` | That worker's token and TLS key | They can pose as that worker |
| Any Pi | Your Wi-Fi password, saved by Raspberry Pi OS | They can join your network. Change the Wi-Fi password. |
| Any Pi, the boot partition | `user-data`, including a pairing code if you used cloud-init | The code is single-use and expires 10 minutes after `monty pair` |

`/etc/monty/creds/monty-fleet-token.cred` is encrypted with `systemd-creds`. Do not count on that against theft: a plaintext copy of the token sits in `/var/lib/monty/fleet/mcp-token`, and without a TPM the key that decrypts the credential is on the same card.

## Set up before you need it

- Give the model API key a spend limit.
- Use a chat bot and an API key made only for this install, so you can delete them without affecting anything else.

## If a Pi is taken

A worker:

1. On the hub, run `sudo monty revoke NAME`. The record stays in `revoking` while the hub cannot reach the worker. Run `sudo monty revoke NAME --force` to drop it.

The hub:

1. Delete the model API key at the provider.
2. Reset the chat bot token.
3. On each worker, run `sudo monty unpair`. It then refuses every request until it is paired again.
4. Build a new hub from a fresh card and pair the workers to it.

## What limits the agent

- Workers expose no shell tool.
- Outputs work only on pins in the worker's allowlist, and turn off after their maximum on-time.
- Hub and workers talk over TLS with pinned certificates and a per-worker token.
- Text from tools, events and photos is data. Prompt injection is still possible, which is why the pin allowlist and on-time limit do not depend on the model. [G5](gates/G5.md) section 7 tests it.

monty-kit sends no telemetry. The model provider receives your chat messages, tool results and any photo the agent looks at.
