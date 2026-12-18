# ADR-0005: Pairing protocol

Status: Proposed

## Context

A worker must only answer its hub, and the hub must only talk to its workers. The plan pairs them with a one-time code typed on the worker, like a k3s join token, and rules out a certificate authority. Pairing has to give each side what the other needs:

- the hub gets the worker's name, URL and certificate fingerprint, and a per-worker bearer token it will present on every call;
- the worker gets the same token, so it can refuse everyone else, and the hub's certificate fingerprint, so it never sends the token to anyone else.

Both sides use self-signed certificates (M2.6), so the first TLS connection proves nothing about who is on the other end. The code is the only shared secret, and it must authenticate both directions.

## Decision

### The code

`monty pair` on the hub prints six words picked with `secrets.choice` from the BIP39 English word list (2048 words, 66 bits). The code expires after 10 minutes, is used at most once, and is burned after 5 failed attempts. Only one code is active at a time; a new `monty pair` replaces it.

`monty join` checks each word against the list before sending anything, so a typo does not use up an attempt. The code is normalised (lower case, single spaces) and turned into a key:

```
K = HKDF-SHA256(ikm = code, salt = "monty-pair-v1", info = "pair-key", length = 32)
```

`monty pair --replace <name>` makes a code that can only replace the worker called `<name>`. Its key uses `info = "pair-key/" + name`, so the same six words cannot pair any other name, and a plain code cannot replace anything.

`monty pair` writes K, the expiry, the attempt count and the replace name, if any, to `/var/lib/monty/pairing/active.json` (mode 0600, owned by the monty-fleet user). The code itself is never stored. monty-fleet reads the file on each pairing request, so the CLI needs no IPC with the running service.

### The exchange

monty-fleet serves `POST /pair` over TLS on port 8767 with the hub's self-signed certificate. `monty join hub.local <code>` on the worker:

1. Connects without CA or hostname checks and records `hub_fp_seen`, the SHA-256 of the certificate DER the server presented.
2. Sends `{v: 1, name, url, worker_fp, nonce_w, mac_w}`, where `nonce_w` is 32 random bytes and
   `mac_w = HMAC-SHA256(K, LP("monty-pair-v1/worker"), LP(name), LP(url), LP(worker_fp), LP(hub_fp_seen), LP(nonce_w))`.
3. The hub handles `/pair` under one process-wide lock. It reads `active.json` and checks the expiry and the attempt count. It rejects `v != 1`, a nonce that is not 32 bytes, a name that does not match `[a-z0-9-]{1,32}`, and a name that is already in the registry unless this is a replace code for exactly that name. It then recomputes `mac_w` with its own fingerprint in place of `hub_fp_seen` and compares in constant time. A mismatch increments the attempt count inside the same lock, the fifth failure deletes the file, and the reply is a bare 403. A man in the middle presents its own certificate, so the worker's MAC names the wrong fingerprint and the hub refuses.
4. On success the hub deletes `active.json` before it generates the token. It makes the token with `generate_token()`, stores `{name, url, worker_fp, token, paired_at, state: "pending"}` in its registry (`/var/lib/monty/fleet/workers.json`, mode 0600) and replies `{v: 1, hub_fp, token, nonce_h, mac_h}`, where
   `mac_h = HMAC-SHA256(K, LP("monty-pair-v1/hub"), LP(name), LP(worker_fp), LP(hub_fp), LP(nonce_w), LP(nonce_h), LP(token))`.
   A replace code first revokes the old record, as in Revoking.
5. The worker checks `hub_fp == hub_fp_seen` and `mac_h` in constant time. Only then does it store the token as its `monty-hw-token` credential, store `hub_fp` beside it, clear its unpaired flag and restart monty-hw. If `mac_h` fails, it tells the user to run `monty pair` again, because that code is now spent.
6. The record moves from `pending` to `paired` at the first heartbeat that succeeds over the pinned link with the token. `monty nodes` shows both states. If the reply was lost, the record stays pending and the operator runs `monty revoke` on it and pairs again.

`LP(x)` is the 4-byte big-endian length of the bytes followed by the bytes, so no two field lists encode the same. Strings are UTF-8. Nonces are the 32 raw bytes (base64url in the JSON). Fingerprints are lowercase hex, as `certs.fingerprint_sha256` returns them. The token is ASCII.

The hub calls the worker only with the pinned `worker_fp` (M3.1) and the token. The worker refuses any connection to the hub whose certificate fingerprint differs from the stored `hub_fp`, and never sends the token to an unpinned peer.

### Revoking

`monty revoke <name>` on the hub sets the record to `revoking`. In that state the token is used for nothing but `POST /pairing/forget` to the worker over the pinned link. monty-fleet retries the call with every heartbeat until it succeeds, then deletes the record.

On the worker, `/pairing/forget` sets an unpaired flag (`/var/lib/monty/unpaired`). While the flag exists, monty-hw refuses every request, whatever token it carries. `monty join` clears the flag. The token itself stays in the read-only systemd credential until the worker is paired again. `monty unpair` on the worker sets the same flag locally.

## Consequences

- No CA, no mDNS service and no extra daemon. One HTTPS round trip.
- A passive or active attacker on the LAN who does not know the code cannot complete pairing on either side, cannot learn the token, and cannot substitute a certificate. Online guessing is capped at 5 tries per code.
- A man in the middle can capture one `mac_w` and brute-force K offline. 2^66 trials cannot finish within the 10-minute window, and K is worthless once the code is burned.
- A code cannot take over an existing worker's name unless it was made with `--replace` for that name.
- Someone who watches the code being typed, or reads the hub's SD card during the 10-minute window, can pair a fake worker under a new name. The plan already lists secrets readable from the SD card as a documented risk.
- The token sits on both SD cards. Revocation is per worker and reaches an offline worker when it next comes back.
- Denial of service: five junk POSTs burn the code, and the operator runs `monty pair` again. A token holder can call `/pairing/forget` and disable the worker, which is less than the token already allows.
- `/pairing/forget` is an HTTP route outside `/mcp`, behind the same bearer middleware. It is not an MCP tool, so the agent cannot call it.

## Unverified

- The BIP39 English word list ships under the BIP's MIT licence. This is inferred from the BIP text, not confirmed in the word-list file itself. NOTICE carries the attribution either way.
- Nothing has run on hardware.
