# PITCH.md: Kimoyo Link, 5-minute pitch and Q&A

Fill the numbers marked [X] from the real run before 1:50 PM. Never say a number you did not measure.

## Setup before we are called

- Fixed seed loaded, simulation reset, screen share shows the full window at 100% zoom.
- Backup recording open in another tab, in case the live demo fails.
- Speaker 1 talks, Speaker 2 drives the controls, Speaker 3 watches the clock and the chat.

## Script (5:00)

### 0:00-0:30 The hook (Speaker 1)

"When realities collide, the network between them does not fail politely. It drops most of what we send, someone is jamming it, and someone else is forging messages. Shuri's answer is a network that assumes all of that. So did we. This is Kimoyo Link."

Real-world line: "This is not science fiction. Fountain codes are used in broadcast and mobile standards, and NASA runs delay-tolerant networking for links that keep dropping."

### 0:30-1:30 The split screen (Speaker 2 drives)

- Point to the left: "Conventional ARQ with exponential backoff. It needs a working return path."
- Set instability to about 60% on the slider.
- Show the left side stalling: "[X] retransmits, [X] acknowledgements lost. It is not slow, it is starved."
- Show the right side: "Same channel, same message. Our distress message arrives in [X] ms, using [X] packets."
- "The emblem fills in afterwards. The critical data comes first by design."

### 1:30-3:00 Judges attack it (Speaker 2 drives, Speaker 1 narrates)

1. Jam, camp mode: "A jammer is sitting on one channel. Shuri's Eye classifies it as [label] at [X]% confidence, and the bandit blacklists that channel."
2. Inject forged packets: "Forged droplets are quarantined before they reach the decoder. Every one is on the ticker."
3. Leak key then rotate epoch: "If a session key leaks, the attacker can forge for that epoch only. We rotate, and their forgeries fail. The hop pattern uses a separate key, so they cannot predict channels either."
4. Kill beacon: "No return path. The system does not break, it falls back to pseudo-random hopping and keeps delivering."

### 3:00-3:30 Why it is built this way (Speaker 1)

- "Tier 1 is systematic, so the distress message lands early. We measured a median of [X] and a 95th percentile of [X] packets over 50 seeds at 60% loss."
- "Overhead is [X]%. That is the price of needing no return path, and we show it openly."
- "Our classifier is trained on simulated traces and tested on held-out seeds and parameter ranges. Accuracy is [X]%. A real deployment would retrain on real link data."

### 3:30-5:00 The twist (prepared after 2:00 PM)

- State the twist in one sentence.
- Show the control or retrained model that handles it.
- Show the number that proves it worked.
- Close: "We did not build a network that works when things are fine. We built one that assumes they will not be."

## Judge Q&A (short answers)

| Question | Answer |
| --- | --- |
| Why not just use ARQ? | ARQ needs a working return path. Ours does not, and the bandit uses beacons only when they arrive. |
| Why not plain FEC or repetition? | We compare against repetition x3. Fountain coding adapts to unknown loss without picking a fixed code rate. |
| What if the beacon is jammed? | Hopping falls back to the key-derived pseudo-random sequence. Delivery continues, adaptation slows. |
| Is the message secret? | Yes. Each droplet is authenticated and encrypted with ChaCha20-Poly1305. |
| Can packets be replayed? | A sliding window of seen IDs quarantines duplicates as replay. |
| Is the key scheme forward-secure? | No. It is epoch key derivation. It limits a session-key leak to one epoch. A root-key leak breaks everything. |
| What if a session key leaks? | The attacker can forge for that epoch only. The hop sequence uses a separate subkey, so channels stay unpredictable. |
| Can the classifier be tricked into causing harm? | Automated responses have a cooldown of at least 10 seconds. |
| Is the ML data real? | No, it is simulated. We test on held-out seeds and parameter ranges and show the confusion matrix, failures included. |
| Is the baseline rigged? | It is labelled ARQ with exponential backoff, and the ACK-loss counter shows exactly why it stalls. |
| Is the encryption your own design? | No. We use a standard AEAD from a vetted library. The custom part is the coding and recovery logic. |
| What is DOOMSDAY? | A macro of three real operations: instability to 0.75, camp jammer, and 5 forged packets. No hidden shortcuts. |

## Do not say

- "100% reliable" or "unbreakable".
- Any number that is not on screen or in your notes.
- "Ratchet" or "forward secrecy" for the epoch scheme.
