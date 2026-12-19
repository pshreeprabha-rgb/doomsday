"""Print plain-language placeholder values for PITCH.md from tests/measure_results.json.

Run:
    python -m tests.pitch_numbers
"""

from __future__ import annotations

import json
from pathlib import Path

RESULTS_PATH = Path(__file__).resolve().parent / "measure_results.json"


def main() -> None:
    if not RESULTS_PATH.exists():
        raise SystemExit(f"Missing {RESULTS_PATH}. Run `python -m tests.measure` first.")
    r = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    ml = r.get("ml") or {}

    print("=== KIMOYO LINK: PITCH.MD NUMBERS (MEASURED, 50 SEEDS @ INSTABILITY 0.6) ===")
    print(f"- Average simulated channel loss: {r['avg_channel_loss_pct']}%")
    print(f"- Tier 1 distress message decoded: {r['tier1_decoded_seeds']} out of {r['num_seeds']} seeds")
    print(f"- Tier 1 packets to decode: median {r['tier1_packets_median']}, 95th percentile {r['tier1_packets_p95']} packets")
    print(f"- Time to first critical message: median {r['t_first_critical_ms_median']} ms, 95th percentile {r['t_first_critical_ms_p95']} ms")
    print(f"- Tier 2 LT fountain code overhead: median {r['tier2_overhead_pct_median']}% (computed once at completion)")
    print(f"- Stop-and-wait ARQ: {r['arq_stall_rate_pct']}% stalled, median {r['arq_delivered_pct_median']}% delivered")
    print(f"- Selective-repeat ARQ (window=4): {r['selective_repeat_stall_rate_pct']}% stalled, median {r['selective_repeat_delivered_pct_median']}% delivered")
    print(f"- Naive repetition x3: {r['repetition_x3_gap_rate_pct']}% had permanent gaps, median {r['repetition_x3_delivered_pct_median']}% delivered")
    acc = ml.get("accuracy")
    if acc is not None:
        print(f"- Shuri's Eye classifier accuracy (held-out seeds & shifted ranges): {acc * 100:.2f}% on classes {ml.get('classes', [])}")
    print("\n=== STALL DEFINITIONS (45 s HORIZON) ===")
    print("- Stop-and-wait ARQ: stalled when no frame is newly ACKed for >= 4.0 s of simulated time.")
    print("- Selective-repeat ARQ (W=4): stalled when no frame in the window is newly ACKed for >= 4.0 s of simulated time.")
    print("- Naive repetition x3: permanent gap/stall when all 3 copies of at least one frame are lost.")
    print("\n=== DEMO SEED DISCLOSURE ===")
    print("- Live demo default seed is 138, chosen using tests/pick_seed.py from seeds 1-200")
    print("  as a seed where Tier 1 decodes cleanly and stop-and-wait ARQ stalls during the")
    print("  camp-jam phase (22-35 s). Always cite the 50-seed table above for aggregate claims.")


if __name__ == "__main__":
    main()
