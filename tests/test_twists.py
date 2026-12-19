"""End-to-end test for all twist hooks (CONTRACT.md v2.2).

Tests:
1. set_direct_link(down=True) with NO relay -> Tier 1 does NOT decode
2. add_node -> emits `node_added` with relay_path AND Tier 1 DOES decode via RELAY-1
3. set_bandwidth(20) -> Tier 1 still decodes strictly under bandwidth cap
4. retrain("burst_spoof") -> quick mode, prints elapsed time, emits `retrain_done`
5. leak_key + rotate_epoch -> emits `epoch_changed` and quarantines leaked-key forgery

Run:
    python -m tests.test_twists
"""

from __future__ import annotations

import time

from server.main import KimoyoSession


class _DummyWS:
    pass


def _drain(s: KimoyoSession) -> list[dict]:
    out = list(s.pending_events)
    s.pending_events = []
    return out


def test_all_twist_hooks() -> None:
    # 1. Dead direct link with NO relay -> Tier 1 must NOT decode
    s_dead = KimoyoSession(_DummyWS())
    _drain(s_dead)
    s_dead.handle_control({"type": "set_direct_link", "down": True})
    t1_without_relay = False
    for _ in range(80):  # 8s simulated
        s_dead.step(0.1)
        for ev in _drain(s_dead):
            if ev["type"] == "tier1_decoded":
                t1_without_relay = True
    assert not t1_without_relay, "Tier 1 should NOT decode when direct link is down and no relay exists"
    print("[PASS] direct_link_down (no relay): Tier 1 did not decode")

    # 2. add_node -> Tier 1 DOES decode via RELAY-1 store-and-forward
    s_dead.handle_control({"type": "add_node"})
    evs = _drain(s_dead)
    node_evs = [e for e in evs if e["type"] == "node_added"]
    assert node_evs, "expected node_added event"
    assert len(node_evs[0]["relay_path"]) == 3
    relay_decoded = None
    via_relay_count = 0
    for _ in range(150):  # up to 15s simulated
        s_dead.step(0.1)
        for ev in _drain(s_dead):
            if ev["type"] == "droplet_accepted" and ev.get("via") == "RELAY-1":
                via_relay_count += 1
            if ev["type"] == "tier1_decoded":
                relay_decoded = ev
        if relay_decoded is not None:
            break
    assert relay_decoded is not None, "Tier 1 should decode via RELAY-1 when direct link is down"
    assert via_relay_count > 0, "expected real droplet_accepted events with via='RELAY-1'"
    print(f"[PASS] add_node relay: {node_evs[0]['relay_path']}, via_relay={via_relay_count}, t1_ms={relay_decoded['t_ms']}")

    # 3. set_bandwidth(20) -> Tier 1 still decodes
    s = KimoyoSession(_DummyWS())
    _drain(s)
    s.handle_control({"type": "set_bandwidth", "pct": 20})
    s.handle_control({"type": "set_instability", "value": 0.4})
    assert s.channel.bandwidth_pct == 20
    t1_decoded_ev = None
    for _ in range(150):  # up to 15s simulated
        s.step(0.1)
        for ev in _drain(s):
            if ev["type"] == "tier1_decoded":
                t1_decoded_ev = ev
        if t1_decoded_ev:
            break
    assert t1_decoded_ev is not None, "Tier 1 failed to decode under bandwidth=20%"
    print(f"[PASS] set_bandwidth(20): Tier 1 decoded at t_ms={t1_decoded_ev['t_ms']}, packets_used={t1_decoded_ev['packets_used']}")

    # 4. retrain("burst_spoof") quick mode
    t0 = time.monotonic()
    s.handle_control({"type": "retrain", "attack": "burst_spoof"})
    dt = time.monotonic() - t0
    retrain_evs = [e for e in _drain(s) if e["type"] == "retrain_done"]
    assert retrain_evs, "expected retrain_done event"
    assert "burst_spoof" in retrain_evs[0]["classes"]
    print(f"[PASS] retrain('burst_spoof') completed in {dt:.2f}s: acc={retrain_evs[0]['accuracy']}, classes={[str(c) for c in retrain_evs[0]['classes']]}")

    # 5. leak_key + rotate_epoch
    s.handle_control({"type": "leak_key"})
    leak_evs = _drain(s)
    assert any(e["type"] == "droplet_quarantined" for e in leak_evs), "expected quarantine event on leak_key"
    s.handle_control({"type": "rotate_epoch"})
    rot_evs = _drain(s)
    epoch_evs = [e for e in rot_evs if e["type"] == "epoch_changed"]
    assert epoch_evs, "expected epoch_changed event"
    s.handle_control({"type": "inject_forged", "count": 3})
    inj_evs = _drain(s)
    q_evs = [e for e in inj_evs if e["type"] == "droplet_quarantined"]
    assert len(q_evs) == 3, f"expected 3 quarantined forged packets, got {len(q_evs)}"
    assert any(e["reason"] == "stale_epoch" for e in q_evs), "expected stale_epoch quarantine after leak+rotate"
    print(f"[PASS] leak_key + rotate_epoch: epoch {epoch_evs[0]['old']}->{epoch_evs[0]['new']}, quarantined reasons={[e['reason'] for e in q_evs]}")

    print("\nALL TWIST HOOK TESTS PASSED")


if __name__ == "__main__":
    test_all_twist_hooks()
