"""Scan seeds 1-200 to find deterministic auto-demo seeds where:
- Tier 1 decodes cleanly
- Stop-and-wait ARQ stalls during the camp-jam phase (22s-35s)

Run:
    python -m tests.pick_seed
"""

from __future__ import annotations

from server.baseline import ARQBaseline
from server.channel import GilbertElliottChannel
from server.codec import DEFAULT_DISTRESS_PAYLOAD, Tier1Codec, Tier1Decoder, Tier2LTCodec, Tier2LTDecoder, PriorityScheduler
from server.crypto import KimoyoCrypto
from server.hopping import FrequencyHopper


def evaluate_seed(seed: int) -> tuple[bool, int | None, bool, float]:
    ch = GilbertElliottChannel(seed=seed)
    crypto = KimoyoCrypto(seed=seed)
    hopper = FrequencyHopper(crypto.k_hop, seed=seed)
    t1_enc = Tier1Codec(DEFAULT_DISTRESS_PAYLOAD)
    t1_dec = Tier1Decoder(t1_enc.k, t1_enc.raw_len, t1_enc.parity_groups)
    t2_enc = Tier2LTCodec()
    t2_dec = Tier2LTDecoder(t2_enc.k)
    sched = PriorityScheduler(t1_enc, t2_enc)
    arq = ARQBaseline(total_frames=t1_enc.k + t2_enc.k, stall_threshold_s=4.0)

    did = 1
    beacon_ok = True
    sim_time = 0.0
    dt = 0.1
    t1_ms: int | None = None
    arq_stalled_during_camp = False

    schedule = [
        (0.0, "instab", 0.15),
        (10.0, "instab", 0.60),
        (22.0, "jam", "camp"),
    ]
    step_idx = 0

    for _ in range(350):  # 35 seconds (through camp-jam phase)
        sim_time += dt
        ch.advance_tick()
        while step_idx < len(schedule) and sim_time >= schedule[step_idx][0]:
            _, kind, val = schedule[step_idx]
            if kind == "instab":
                ch.set_instability(float(val))
            elif kind == "jam":
                ch.set_jammer_mode(str(val))
            step_idx += 1

        for _b in range(3):
            if t1_dec.done and t2_dec.done:
                break
            d = sched.next_droplet(did, tier1_done=t1_dec.done)
            did += 1
            lane = hopper.select_channel(beacon_ok=beacon_ok)
            pkt = crypto.seal(d.droplet_id, d.tier, d.kind, d.seq, d.payload)
            res = ch.transmit(lane)
            b_ok = ch.transmit_beacon(lane)
            beacon_ok = b_ok
            if b_ok:
                hopper.update_on_beacon(lane, res.delivered)
            if not res.delivered:
                continue
            vres = crypto.verify_and_open(pkt)
            if not vres.ok:
                continue
            d.payload = vres.plaintext
            if d.tier == 1:
                if t1_dec.receive(d):
                    t1_ms = int(sim_time * 1000)
            else:
                t2_dec.receive(d)

        arq.step(dt, sim_time, ch, hopper.last_channel)
        if 22.0 <= sim_time <= 35.0 and arq.stalled:
            arq_stalled_during_camp = True

    return t1_dec.done, t1_ms, arq_stalled_during_camp, arq.delivered_pct


def main() -> None:
    good: list[tuple[int, int, float]] = []
    for seed in range(1, 201):
        t1_ok, t1_ms, arq_stalled, arq_pct = evaluate_seed(seed)
        if t1_ok and arq_stalled and t1_ms is not None:
            good.append((seed, t1_ms, arq_pct))

    print(f"Found {len(good)} / 200 seeds where Tier 1 decodes AND ARQ stalls during camp-jam (22-35s):")
    for seed, t1_ms, arq_pct in good[:15]:
        print(f"  seed={seed:<4d}  t1_first_ms={t1_ms:<5d}  arq_delivered_at_35s={arq_pct:.1f}%")
    if good:
        # Sort by lowest ARQ delivered pct to highlight the clearest contrast
        best = min(good, key=lambda x: (x[2], x[1]))
        print(f"\nRecommended DEFAULT_SEED: {best[0]} (t1={best[1]} ms, arq={best[2]:.1f}%)")


if __name__ == "__main__":
    main()
