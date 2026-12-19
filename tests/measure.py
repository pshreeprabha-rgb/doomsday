"""Measurement script for Kimoyo Link.

REPORTS real measured numbers over 50 seeds at instability=0.6 (~60% loss).
Does not assert desired outcomes — prints a clear table and saves
tests/measure_results.json.

Run:
    python -m tests.measure
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

from server.baseline import ARQBaseline, RepetitionX3Baseline, SelectiveRepeatARQBaseline
from server.channel import GilbertElliottChannel
from server.codec import (
    DEFAULT_DISTRESS_PAYLOAD,
    PriorityScheduler,
    Tier1Codec,
    Tier1Decoder,
    Tier2LTCodec,
    Tier2LTDecoder,
)
from server.crypto import KimoyoCrypto
from server.hopping import FrequencyHopper
from server.ml.train import METRICS_PATH

OUT_PATH = Path(__file__).resolve().parent / "measure_results.json"


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return s[idx]


def run_measurements(num_seeds: int = 50, instability: float = 0.6) -> dict[str, Any]:
    total_sent = 0
    total_lost = 0
    t1_packets: list[float] = []
    t1_times_ms: list[float] = []
    t2_overheads: list[float] = []
    arq_stalled = 0
    arq_delivered_pcts: list[float] = []
    sr_arq_stalled = 0
    sr_arq_delivered_pcts: list[float] = []
    rep_stalled = 0
    rep_delivered_pcts: list[float] = []

    for i in range(num_seeds):
        seed = 5000 + i
        ch = GilbertElliottChannel(seed=seed)
        ch.set_instability(instability)
        # Separate same-seed channels so baselines never perturb Kimoyo Link's RNG draws.
        ch_arq = GilbertElliottChannel(seed=seed)
        ch_arq.set_instability(instability)
        ch_sr = GilbertElliottChannel(seed=seed)
        ch_sr.set_instability(instability)
        ch_rep = GilbertElliottChannel(seed=seed)
        ch_rep.set_instability(instability)
        crypto = KimoyoCrypto(seed=seed)
        hopper = FrequencyHopper(crypto.k_hop, seed=seed)
        t1_enc = Tier1Codec(DEFAULT_DISTRESS_PAYLOAD)
        t1_dec = Tier1Decoder(t1_enc.k, t1_enc.raw_len, t1_enc.parity_groups)
        t2_enc = Tier2LTCodec()
        t2_dec = Tier2LTDecoder(t2_enc.k)
        sched = PriorityScheduler(t1_enc, t2_enc)

        baseline_frames = t1_enc.k + t2_enc.k
        arq = ARQBaseline(total_frames=baseline_frames, stall_threshold_s=4.0)
        sr_arq = SelectiveRepeatARQBaseline(total_frames=baseline_frames, window_size=4, stall_threshold_s=4.0)
        rep = RepetitionX3Baseline(total_frames=baseline_frames)

        did = 1
        beacon_ok = True
        sim_time = 0.0
        dt = 0.1
        max_ticks = 450  # 45s simulated per seed

        for _tick in range(max_ticks):
            sim_time += dt
            ch.advance_tick()
            for _b in range(3):
                if t1_dec.done and t2_dec.done:
                    break
                d = sched.next_droplet(did, tier1_done=t1_dec.done)
                did += 1
                lane = hopper.select_channel(beacon_ok=beacon_ok)
                pkt = crypto.seal(d.droplet_id, d.tier, d.kind, d.seq, d.payload)
                total_sent += 1
                res = ch.transmit(lane)
                b_ok = ch.transmit_beacon(lane)
                beacon_ok = b_ok
                if b_ok:
                    hopper.update_on_beacon(lane, res.delivered)
                if not res.delivered:
                    total_lost += 1
                    continue
                vres = crypto.verify_and_open(pkt)
                if not vres.ok:
                    continue
                d.payload = vres.plaintext
                if d.tier == 1:
                    if t1_dec.receive(d):
                        t1_packets.append(float(t1_dec.packets_received))
                        t1_times_ms.append(round(sim_time * 1000.0, 1))
                else:
                    t2_dec.receive(d)

            base_lane = hopper.last_channel
            ch_arq.advance_tick()
            ch_sr.advance_tick()
            ch_rep.advance_tick()
            arq.step(dt, sim_time, ch_arq, base_lane)
            sr_arq.step(dt, sim_time, ch_sr, base_lane)
            rep.step(ch_rep, base_lane, elapsed_s=sim_time)
            if t1_dec.done and t2_dec.done and _tick >= 120:
                break

        if t2_dec.decoded_count > 0:
            t2_overheads.append(t2_dec.overhead_pct)
        if arq.stalled:
            arq_stalled += 1
        arq_delivered_pcts.append(arq.delivered_pct)
        if sr_arq.stalled:
            sr_arq_stalled += 1
        sr_arq_delivered_pcts.append(sr_arq.delivered_pct)
        if rep.stalled:
            rep_stalled += 1
        rep_delivered_pcts.append(rep.delivered_pct)

    # Security verification checks
    sec_crypto = KimoyoCrypto(seed=777)
    sec_hopper = FrequencyHopper(sec_crypto.k_hop, seed=777)
    hop_before = [sec_hopper.prf_channel(step) for step in range(12)]
    forged_bad = sec_crypto.forge_invalid_tag(9001)
    bad_res = sec_crypto.verify_and_open(forged_bad)
    valid_pkt = sec_crypto.seal(9002, 1, "sys", 0, b"0123456789abcdef")
    ok_res = sec_crypto.verify_and_open(valid_pkt)
    replay_res = sec_crypto.verify_and_open(valid_pkt)
    leaked_ep = sec_crypto.leak_current_epoch()
    sec_crypto.rotate_epoch()
    leaked_pkt = sec_crypto.forge_with_leaked_key(9003, leaked_ep)
    leaked_res = sec_crypto.verify_and_open(leaked_pkt)
    hop_after = [sec_hopper.prf_channel(step) for step in range(12)]

    ml_metrics: dict[str, Any] = {}
    if METRICS_PATH.exists():
        ml_metrics = json.loads(METRICS_PATH.read_text(encoding="utf-8"))

    results: dict[str, Any] = {
        "num_seeds": num_seeds,
        "instability": instability,
        "avg_channel_loss_pct": round(100.0 * total_lost / max(1, total_sent), 2),
        "tier1_decoded_seeds": len(t1_packets),
        "tier1_packets_median": round(statistics.median(t1_packets), 1) if t1_packets else None,
        "tier1_packets_p95": round(_percentile(t1_packets, 95), 1) if t1_packets else None,
        "t_first_critical_ms_median": round(statistics.median(t1_times_ms), 1) if t1_times_ms else None,
        "t_first_critical_ms_p95": round(_percentile(t1_times_ms, 95), 1) if t1_times_ms else None,
        "tier2_overhead_pct_median": round(statistics.median(t2_overheads), 1) if t2_overheads else None,
        "arq_stall_rate_pct": round(100.0 * arq_stalled / num_seeds, 1),
        "arq_delivered_pct_median": round(statistics.median(arq_delivered_pcts), 1),
        "selective_repeat_stall_rate_pct": round(100.0 * sr_arq_stalled / num_seeds, 1),
        "selective_repeat_delivered_pct_median": round(statistics.median(sr_arq_delivered_pcts), 1),
        "repetition_x3_gap_rate_pct": round(100.0 * rep_stalled / num_seeds, 1),
        "repetition_x3_delivered_pct_median": round(statistics.median(rep_delivered_pcts), 1),
        "security": {
            "forged_bad_tag_reason": bad_res.reason,
            "valid_accepted": ok_res.ok,
            "replay_reason": replay_res.reason,
            "leaked_epoch_after_rotate_reason": leaked_res.reason,
            "hop_sequence_unaffected": hop_before == hop_after,
        },
        "ml": ml_metrics,
    }
    OUT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


def print_table(r: dict[str, Any]) -> None:
    print("\n=== KIMOYO LINK MEASUREMENT SUMMARY ===")
    print(f"Seeds: {r['num_seeds']} | Instability: {r['instability']} | Avg Loss: {r['avg_channel_loss_pct']}%")
    print("-" * 62)
    print(f"{'Metric':<38} {'Value':>22}")
    print("-" * 62)
    print(f"{'Tier 1 decoded seeds':<38} {r['tier1_decoded_seeds']}/{r['num_seeds']:>19}")
    print(f"{'Tier 1 packets-to-decode (median)':<38} {str(r['tier1_packets_median']):>22}")
    print(f"{'Tier 1 packets-to-decode (p95)':<38} {str(r['tier1_packets_p95']):>22}")
    print(f"{'t_first_critical_ms (median)':<38} {str(r['t_first_critical_ms_median']):>22}")
    print(f"{'t_first_critical_ms (p95)':<38} {str(r['t_first_critical_ms_p95']):>22}")
    print(f"{'Tier 2 LT overhead % (median)':<38} {str(r['tier2_overhead_pct_median']):>22}")
    print(f"{'Stop-and-wait ARQ stall rate %':<38} {str(r['arq_stall_rate_pct']):>22}")
    print(f"{'Stop-and-wait ARQ delivered % (med)':<38} {str(r['arq_delivered_pct_median']):>22}")
    print(f"{'Selective-repeat ARQ stall rate %':<38} {str(r['selective_repeat_stall_rate_pct']):>22}")
    print(f"{'Selective-repeat ARQ delivered %':<38} {str(r['selective_repeat_delivered_pct_median']):>22}")
    print(f"{'Repetition x3 gap/stall rate %':<38} {str(r['repetition_x3_gap_rate_pct']):>22}")
    print(f"{'Repetition x3 delivered % (median)':<38} {str(r['repetition_x3_delivered_pct_median']):>22}")
    sec = r["security"]
    print("-" * 62)
    print(f"{'Forged bad_tag quarantined':<38} {sec['forged_bad_tag_reason']:>22}")
    print(f"{'Replay quarantined':<38} {sec['replay_reason']:>22}")
    print(f"{'Leaked epoch after rotate':<38} {sec['leaked_epoch_after_rotate_reason']:>22}")
    print(f"{'Hop sequence unaffected by leak':<38} {str(sec['hop_sequence_unaffected']):>22}")
    ml = r.get("ml") or {}
    if ml:
        print("-" * 62)
        print(f"{'ML accuracy (held-out ranges)':<38} {str(ml.get('accuracy')):>22}")
        print(f"{'ML classes':<38} {','.join(ml.get('classes', []))}")
        print("Confusion matrix:", ml.get("confusion_matrix"))
    print("-" * 62)
    print(f"Saved JSON: {OUT_PATH}\n")


if __name__ == "__main__":
    res = run_measurements(num_seeds=50, instability=0.6)
    print_table(res)
