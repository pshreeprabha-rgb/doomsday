"""Gilbert-Elliott 5-channel loss model, jammers, bandwidth cap, return beacon, and relay nodes."""

from __future__ import annotations

import random
from dataclasses import dataclass

NUM_CHANNELS = 5
SWEEP_HOLD_TICKS = 8
CAMP_CHANNEL = 2


@dataclass
class ChannelResult:
    delivered: bool
    reason: str  # "ok", "loss", or "jammed"
    channel: int
    via: str = "direct"


class GilbertElliottChannel:
    """Two-state Markov burst-loss channel per frequency lane.

    Calibrated so that steady-state average packet loss tracks `instability`:
    instability=0.6 yields ~60% average packet loss.
    """

    def __init__(self, seed: int, num_channels: int = NUM_CHANNELS) -> None:
        self.num_channels = num_channels
        self.rng = random.Random(seed)
        self.instability = 0.25
        self.jammer_mode = "off"
        self.bandwidth_pct = 100
        self.beacon_killed = False
        self.direct_link_down = False
        self.states: list[str] = ["G"] * num_channels
        self.tick_count = 0
        self.sweep_channel = 0
        self.last_sender_channel: int | None = None
        self.prev_sender_channel: int | None = None
        self.relay_nodes: list[str] = ["SRC-0", "DST-0"]
        # Store-and-forward queue holding packets buffered at relay nodes when direct path fails.
        self.relay_buffer: list[tuple[int, int]] = []
        # Spare hook placeholder for twist adaptation (add a new jammer/attack mode here).
        self.custom_jam_hook = None

    def set_instability(self, value: float) -> None:
        self.instability = max(0.0, min(1.0, float(value)))

    def set_jammer_mode(self, mode: str) -> None:
        if mode in ("off", "sweep", "camp", "follow"):
            self.jammer_mode = mode

    def set_bandwidth(self, pct: int) -> None:
        self.bandwidth_pct = max(10, min(100, int(pct)))

    def set_beacon_killed(self, killed: bool) -> None:
        self.beacon_killed = bool(killed)

    def set_direct_link_down(self, down: bool) -> None:
        self.direct_link_down = bool(down)

    def has_relay(self) -> bool:
        return len(self.relay_nodes) > 2

    def add_relay_node(self) -> tuple[str, list[str]]:
        node_id = f"RELAY-{len(self.relay_nodes) - 1}"
        self.relay_nodes.insert(-1, node_id)
        return node_id, list(self.relay_nodes)

    def _params(self) -> tuple[float, float, float, float]:
        """Return (p_g_to_b, p_b_to_g, loss_g, loss_b) calibrated to self.instability."""
        inst = self.instability
        if inst <= 0.0:
            return 0.0, 1.0, 0.0, 0.0
        loss_g = 0.05 * inst
        loss_b = min(0.98, 0.72 + 0.26 * inst)
        r = 0.25  # P(B -> G), average bad burst length ~4 transitions
        target = min(loss_b - 0.01, max(loss_g, inst))
        pi_b = (target - loss_g) / max(1e-6, (loss_b - loss_g))
        pi_b = max(0.0, min(0.95, pi_b))
        p = r * pi_b / max(1e-6, 1.0 - pi_b)
        p = max(0.0, min(0.95, p))
        return p, r, loss_g, loss_b

    def advance_tick(self) -> None:
        """Advance jammer schedule and lag the sender channel for follower jamming."""
        self.tick_count += 1
        if self.tick_count % SWEEP_HOLD_TICKS == 0:
            self.sweep_channel = (self.sweep_channel + 1) % self.num_channels
        self.prev_sender_channel = self.last_sender_channel

    def active_jam_channel(self) -> int | None:
        if self.jammer_mode == "off":
            return None
        if self.jammer_mode == "camp":
            return CAMP_CHANNEL
        if self.jammer_mode == "sweep":
            return self.sweep_channel
        if self.jammer_mode == "follow":
            return self.prev_sender_channel
        if self.custom_jam_hook is not None:
            return self.custom_jam_hook(self)
        return None

    def _step_state(self, ch: int) -> tuple[bool, str]:
        p, r, loss_g, loss_b = self._params()
        if self.states[ch] == "G":
            if self.rng.random() < p:
                self.states[ch] = "B"
        else:
            if self.rng.random() < r:
                self.states[ch] = "G"
        loss_prob = loss_g if self.states[ch] == "G" else loss_b
        return (self.rng.random() >= loss_prob), "loss"

    def _relay_hop(self, ch: int) -> ChannelResult:
        """Store-and-forward delivery through the first relay node on an alternate lane."""
        relay_id = self.relay_nodes[1]
        alt_ch = (ch + 1) % self.num_channels
        # Two-hop store-and-forward retry: buffer then forward with channel loss model.
        ok, _ = self._step_state(alt_ch)
        if not ok:
            ok, _ = self._step_state((alt_ch + 1) % self.num_channels)
        return ChannelResult(ok, "ok" if ok else "loss", ch, via=relay_id)

    def transmit(self, ch: int, record_for_follower: bool = True) -> ChannelResult:
        """Simulate transmitting one droplet over channel `ch`."""
        ch = ch % self.num_channels
        if record_for_follower:
            self.last_sender_channel = ch

        # Dead direct link: fails unless a relay node provides a store-and-forward path.
        if self.direct_link_down:
            if self.has_relay():
                return self._relay_hop(ch)
            return ChannelResult(False, "loss", ch, via="direct")

        jam_ch = self.active_jam_channel()
        if jam_ch is not None and ch == jam_ch:
            if self.has_relay():
                res = self._relay_hop(ch)
                if res.delivered:
                    return res
            return ChannelResult(False, "jammed", ch, via="direct")

        ok, _ = self._step_state(ch)
        if not ok and self.has_relay():
            return self._relay_hop(ch)
        return ChannelResult(ok, "ok" if ok else "loss", ch, via="direct")

    def transmit_beacon(self, ch: int) -> bool:
        """Return-path beacon uses the same loss model unless forcibly killed."""
        if self.beacon_killed:
            return False
        jam_ch = self.active_jam_channel()
        if jam_ch is not None and ch == jam_ch:
            return False
        ok, _ = self._step_state(ch)
        return ok
