# CONTRACT.md (v2): Kimoyo Link WebSocket contract

Single source of truth for every agent and every person. If the backend and this file disagree, fix the disagreement the same minute and update this file. Do not invent event names, fields or controls anywhere else.

Endpoint: `ws://localhost:8000/ws`

Every message is a JSON object with `type` (string) and `t_ms` (integer, milliseconds since simulation start).

The server may batch events every 50-100 ms. The frontend must accept either one JSON object per frame or a JSON array of event objects per frame.

---

## Server to client events

| type | fields | meaning |
| --- | --- | --- |
| `hello` | `schema_version` (int), `seed` (int), optional `mode` (`"LIVE"`/`"MOCK"`) | First message after connecting |
| `tick` | `sim_time`, `instability` (0-1), `jammer_mode` (`off`/`sweep`/`camp`/`follow`), `epoch` (int), `seed` (int), optional `bandwidth_pct` (int), optional `direct_link_down` (bool) | Periodic heartbeat with current simulation state |
| `epoch_changed` | `old`, `new`, `cause` (string, e.g. `manual`, `threat_response`, `leak`) | The epoch rotated |
| `droplet_sent` | `id`, `tier` (1 or 2), `channel` (0-4), `epoch` | Sender emitted a droplet |
| `droplet_dropped` | `id`, `channel`, `reason` (`loss`/`jammed`) | Channel destroyed a droplet |
| `droplet_accepted` | `id`, `tier`, optional `via` (string, relay node id) | Receiver authenticated and accepted a droplet (direct or via relay) |
| `droplet_quarantined` | `id`, `reason` (`bad_tag`/`stale_epoch`/`replay`), `claimed_epoch` | Receiver rejected a droplet before decoding |
| `tier1_decoded` | `packets_used`, `pct_of_sent`, `payload`, optional `msg_id`, optional `priority`, optional `order` | Distress message (or queued burst message) fully recovered |
| `tier2_progress` | `decoded`, `total`, `pct`, optional `pixels` | Emblem reconstruction progress |
| `channel_heatmap` | `weights` (5 floats), `blacklisted` (list of channel ints), `beacon_ok` (bool), optional `active_channel` (int) | Bandit state and channel health |
| `baseline_stats` | `retransmits`, `acks_lost`, `delivered_pct`, `stalled` (bool), optional `elapsed_s`, optional `completion_time_s`, `repetition`: `{delivered_pct, stalled, gap_count?, completion_time_s?}`, optional `selective_repeat`: `{retransmits, acks_lost, delivered_pct, stalled, elapsed_s?, completion_time_s?}` | Conventional stop-and-wait ARQ, selective-repeat ARQ, and repetition x3 comparison |
| `stats` | `sent`, `lost`, `quarantined`, `overhead_pct`, `t_first_critical_ms` | Summary strip numbers |
| `threat_classification` | `label`, `confidence` (0-1), `probs` (object), `countermeasure` (string), `window_features` (object), optional `stale` (bool), optional `label_state` (`LIVE`/`STALE`) | Output of the ML classifier ("Shuri's Eye") |
| `node_added` | `node_id`, `relay_path` (list of node ids) | A new node joined and a relay path exists |
| `retrain_done` | `attack` (string), `accuracy` (0-1), `classes` (list of strings) | Classifier retrained for a new attack class |

Notes:

- `countermeasure` examples: `blacklist_channels`, `bump_epoch`, `raise_overhead`, `none`.
- `label` is shown exactly as received. Do not hardcode the class list in the UI, because `retrain_done` can add classes.
- `tier2_progress.pixels` (optional): compact list of decoded pixel indices, so the 64x64 mosaic shows real decoding. If absent, show only the progress bar and percentage. Do not fake the image.
- Quarantine reasons are exactly `bad_tag`, `stale_epoch`, `replay`.
- `hello`, `epoch_changed`, `node_added` and `retrain_done` field lists are proposed in v2: the backend owner must confirm them or edit this file.

---

## Client to server controls

Each control is a JSON object with `type` and its fields.

| type | fields | effect |
| --- | --- | --- |
| `set_instability` | `value` (0-1) | Sets channel instability |
| `jam` | `mode` (`off`/`sweep`/`camp`/`follow`) | Sets jammer mode; `off` stops jamming |
| `inject_forged` | `count` (int) | Sends forged droplets with an invalid tag |
| `leak_key` | none | Marks the current epoch key as leaked |
| `rotate_epoch` | none | Bumps the epoch via the authenticated bump message |
| `kill_beacon` | `on` (bool) | Jams or restores the return beacon |
| `set_bandwidth` | `pct` (int, 10-100) | Caps channel bandwidth |
| `reroll` | `seed` (int, optional) | Restarts the simulation with a new seed |
| `reset` | none | Resets simulation to defaults and the default seed |
| `add_node` | none | Adds a node and a relay path (store-and-forward) |
| `set_direct_link` | `down` (bool) | Simulates direct-link failure (`true`) so only relay nodes can deliver |
| `send_burst` | none (optional `messages` list) | Queues simultaneous Tier-1 messages (MEDICAL > LOGISTICS > STATUS) |
| `set_sensor_blackout` | `on` (bool) | Simulates missing/stale ML features; holds last confident label marked STALE |
| `retrain` | `attack` (string, optional) | Retrains the classifier for a new attack class |
| `restore_baseline` | none | Reloads the saved baseline ML model without overwriting it |
| `start_demo` | none | Starts the scripted auto-demo on the fixed seed |

---

## DOOMSDAY macro (frontend only)

There is no dedicated `doomsday` command. The button runs these existing controls in sequence, awaiting each acknowledgement or a short delay, and shows failure if any step errors:

1. `set_instability` with `value` 0.75
2. `jam` with `mode` `camp`
3. `inject_forged` with `count` 5

The button label must say it is a macro of three operations.

---

## Crypto notes (backend)

- Per-droplet ChaCha20-Poly1305 with a full 16-byte tag.
- The 12-byte nonce is derived from `epoch || droplet_id` and is not sent.
- A nonce must never repeat under the same key. `reroll` and `reset` must generate a new `K_root`, or include a run id in the nonce, so the same epoch and droplet id are never reused with a different plaintext.

## Rules

- Never hardcode delivery statistics in the UI. Every number on screen comes from an event above.
- If the WebSocket is closed, show `DISCONNECTED`, not stale numbers.
- Default RNG seed is fixed so the rehearsed run is repeatable.
- Automated responses to a spoofing classification have a cooldown of at least 10 seconds (backend rule).
- Epoch tolerance: receiver accepts the current epoch plus or minus 1 (backend rule).

## Change log

- 19 Dec 2026, initial version.
- 19 Dec 2026, 12:05 IST, v2: added `hello`, `epoch_changed`, `node_added`, `retrain_done`, controls `add_node`, `retrain`, `start_demo`; crypto notes (16-byte tag, derived nonce).
- 19 Dec 2026, 12:48 IST, v2.1: added optional `bandwidth_pct` on `tick`; added optional timing fields and `selective_repeat` sub-object on `baseline_stats`.
- 19 Dec 2026, 13:02 IST, v2.2: added optional `via` on `droplet_accepted`, optional `direct_link_down` on `tick`, controls `set_direct_link` and `restore_baseline`.
- 19 Dec 2026, 13:26 IST, v2.3: added optional `msg_id`/`priority`/`order` on `tier1_decoded`, optional `stale`/`label_state` on `threat_classification`, controls `send_burst` and `set_sensor_blackout`.
- 19 Dec 2026, 13:41 IST, v2.4: added optional `mode` (`"LIVE"`/`"MOCK"`) on `hello` to distinguish `mock_server.py` from `main.py`.
