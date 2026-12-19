# TWISTS.md: Doom Protocol adaptation plan (2:00-3:00 PM IST)

The twist is revealed at 2:00 PM and we have 60 minutes. Presentations start at 3:00 PM. Rule: the code freeze at 1:50 PM is a safe tag. All twist work happens on a branch, and we only merge if it works by 2:45 PM.

## Before 2:00 PM (done in advance)

- [ ] Git tag `freeze-1350` pushed at 1:50 PM.
- [ ] Backup screen recording of the base demo saved.
- [ ] Every control in CONTRACT.md works from the UI.
- [ ] `retrain.py` runs end to end in under 10 minutes on a laptop.
- [ ] A spare attack class stub exists in `gen_traces.py` (copy an existing mode and change parameters).
- [ ] The base demo has been rehearsed twice on the fixed seed.

## Likely twists and our responses

| If the twist is | Response | Control or file | Prep | Target time |
| --- | --- | --- | --- | --- |
| Compromised node or leaked key | Rotate epoch, show forged packets quarantined, show hop sequence unaffected | `leak_key`, `rotate_epoch` | None | 10 min |
| Bandwidth collapse | Drop to low bandwidth, show Tier 1 still lands first and Tier 2 degrades gracefully | `set_bandwidth` | None | 10 min |
| New isolated reality (an extra node) | Add a relay hop with store-and-forward and show delivery through the surviving path | New relay in `channel.py`, one extra UI lane | Medium: needs code | 40 min |
| New attack type (new jammer or spoof pattern) | Add the pattern to `gen_traces.py`, run `retrain.py`, show the new label with confidence | `ml/` | Stub prepared | 30 min |
| Smarter adaptive jammer | Use follower mode, show the bandit and classifier adapting | `jam` follower | None | 10 min |
| Total return-path loss | `kill_beacon`, show fallback hopping | `kill_beacon` | None | 5 min |
| Message priority conflict (many critical messages at once) | Show the priority scheduler ordering Tier 1 messages first | `codec.py` scheduler | Low | 20 min |
| Sensor or data blackout (classifier loses features) | Classifier falls back to the last confident label and flags low confidence | `ml/` inference | Low | 20 min |
| Something we did not predict | Pick the closest row, say honestly what we adapted and what we did not | n/a | n/a | n/a |

## Minute-by-minute plan

| Time | Who | Action |
| --- | --- | --- |
| 2:00-2:05 | All | Read the twist twice. Write it as one sentence. Pick the closest row above. |
| 2:05-2:10 | All | Decide the response and who owns it. Create branch `twist`. |
| 2:10-2:40 | Build owner(s) | Implement and test the response. Keep changes small. |
| 2:10-2:40 | Pitch owner | Update the last 90 seconds of PITCH.md for the twist. |
| 2:40-2:45 | All | Go or no-go. If the twist works, merge. If not, fall back to a scripted explanation on the base demo. |
| 2:45-3:00 | All | Rehearse the full pitch once. Check the screen share and the Meet link. |

## If time runs out

- Keep the base demo, and show the twist using the nearest existing control, saying honestly what it does and does not cover.
- Never present a half-working feature as finished. Judges reward an honest scoped answer more than a broken one.

## Numbers to capture after the twist

- Delivery before the twist response: [X]%
- Delivery after the twist response: [X]%
- Time to first critical message after the twist: [X] ms
- What we changed in code: [one sentence]
