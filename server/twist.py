"""Twist adaptation hooks (2:00 PM IST crisis).

Each hook is one small, well-isolated function matching a control in CONTRACT.md.
Keep this file easy to extend in 10 minutes.
"""

from __future__ import annotations

from typing import Any


def handle_add_node(sim: Any) -> dict[str, Any]:
    """Add a relay node and enable store-and-forward retry path."""
    node_id, relay_path = sim.channel.add_relay_node()
    return {"node_id": node_id, "relay_path": relay_path}


def handle_bandwidth_collapse(sim: Any, pct: int) -> None:
    """Cap bandwidth; PriorityScheduler keeps Tier 1 strictly ahead of Tier 2."""
    sim.channel.set_bandwidth(pct)


def handle_compromise_and_rotate(sim: Any) -> tuple[int, tuple[int, int] | None]:
    """Compromised node helper: mark current epoch leaked, then rotate via K_bump."""
    leaked_epoch = sim.crypto.leak_current_epoch()
    rotated = sim.crypto.rotate_epoch()
    return leaked_epoch, rotated


def handle_retrain(sim: Any, attack: str) -> dict[str, Any]:
    """Run quick parameterized ML retraining for a new attack class."""
    from server.ml.retrain import retrain_for_attack

    return retrain_for_attack(attack_name=attack, quick=True)


# ---------------------------------------------------------------------------
# SPARE ATTACK MODE PLACEHOLDER (add a new twist attack in <10 minutes)
# ---------------------------------------------------------------------------
def spare_attack_jam_pattern(channel: Any) -> int | None:
    """Example custom jammer: jams two alternating channels every 4 ticks."""
    return (channel.tick_count // 4 * 2) % channel.num_channels
