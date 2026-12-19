"""Tests for Tier-1 multi-message priority burst and ML feature blackout fallback.

Run:
    python -m tests.test_priority_and_blackout
"""

from __future__ import annotations

from server.main import DEFAULT_SEED, KimoyoSession


class _DummyWS:
    pass


def _drain(s: KimoyoSession) -> list[dict]:
    out = list(s.pending_events)
    s.pending_events = []
    return out


def test_priority_burst_order_seed_138() -> None:
    s = KimoyoSession(_DummyWS())
    assert s.seed == 138 == DEFAULT_SEED
    _drain(s)
    # Complete initial default Tier-1 message first, then raise loss to 60%
    s.handle_control({"type": "set_instability", "value": 0.60})
    for _ in range(80):
        s.step(0.1)
        _drain(s)
        if s.t1_dec.done:
            break
    assert s.t1_dec.done, "default Tier-1 message should decode before burst"

    # Enqueue simultaneous STATUS (1), LOGISTICS (2), MEDICAL (3)
    s.handle_control({"type": "send_burst"})
    decoded_burst: list[dict] = []
    for _ in range(250):  # up to 25s simulated under 60% loss
        s.step(0.1)
        for ev in _drain(s):
            if ev["type"] == "tier1_decoded" and ev.get("msg_id"):
                decoded_burst.append(ev)
        if len(decoded_burst) == 3:
            break

    assert len(decoded_burst) == 3, f"expected 3 burst messages decoded, got {len(decoded_burst)}"
    priorities = [ev["priority"] for ev in decoded_burst]
    times = [ev["t_ms"] for ev in decoded_burst]
    assert priorities == ["MEDICAL", "LOGISTICS", "STATUS"], f"wrong order: {priorities}"
    assert times[0] <= times[1] <= times[2], f"non-monotonic times: {times}"
    print(f"[PASS] send_burst on seed 138 @ 60% loss: {[(e['order'], e['priority'], e['t_ms']) for e in decoded_burst]}")


def test_ml_feature_blackout_stale_fallback() -> None:
    s = KimoyoSession(_DummyWS())
    _drain(s)
    # Collect a live confident classification first
    live_ev = None
    for _ in range(30):
        s.step(0.1)
        for ev in _drain(s):
            if ev["type"] == "threat_classification" and ev.get("label_state") == "LIVE":
                live_ev = ev
        if live_ev is not None:
            break
    assert live_ev is not None, "expected a LIVE threat_classification event"

    # Enable sensor blackout
    s.handle_control({"type": "set_sensor_blackout", "on": True})
    stale_ev = None
    for _ in range(20):
        s.step(0.1)
        for ev in _drain(s):
            if ev["type"] == "threat_classification":
                stale_ev = ev
        if stale_ev is not None:
            break
    assert stale_ev is not None, "expected STALE threat_classification event during blackout"
    assert stale_ev["stale"] is True
    assert stale_ev["label_state"] == "STALE"
    assert stale_ev["label"] == live_ev["label"], "should hold last confident label"
    assert stale_ev["confidence"] < live_ev["confidence"], "STALE confidence must be reduced"
    print(
        f"[PASS] sensor_blackout: LIVE=({live_ev['label']}, {live_ev['confidence']}) "
        f"-> STALE=({stale_ev['label']}, {stale_ev['confidence']}, state={stale_ev['label_state']})"
    )

    # Restore sensors and verify LIVE resumes
    s.handle_control({"type": "set_sensor_blackout", "on": False})
    resumed = None
    for _ in range(20):
        s.step(0.1)
        for ev in _drain(s):
            if ev["type"] == "threat_classification":
                resumed = ev
        if resumed is not None:
            break
    assert resumed is not None and resumed["label_state"] == "LIVE" and resumed["stale"] is False
    print(f"[PASS] sensor_blackout restored: LIVE=({resumed['label']}, {resumed['confidence']})")


if __name__ == "__main__":
    test_priority_burst_order_seed_138()
    test_ml_feature_blackout_stale_fallback()
    print("\nALL PRIORITY BURST & BLACKOUT TESTS PASSED")
