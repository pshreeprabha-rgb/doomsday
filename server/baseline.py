"""Honest baseline protocols over the same Gilbert-Elliott channel model:
1. Conventional ARQ with exponential backoff (both data and ACKs suffer loss).
2. Naive repetition x3 (fixed-rate redundancy without adaptive fountain coding).
"""

from __future__ import annotations

from server.channel import GilbertElliottChannel


class ARQBaseline:
    """Stop-and-wait ARQ with exponential backoff."""

    def __init__(self, total_frames: int, stall_threshold_s: float = 4.0) -> None:
        self.total_frames = max(1, total_frames)
        self.stall_threshold_s = stall_threshold_s
        self.delivered = 0
        self.retransmits = 0
        self.acks_lost = 0
        self.backoff_s = 0.25
        self.wait_remaining_s = 0.0
        self.time_since_progress_s = 0.0
        self.stalled = False
        self.done = False
        self.completion_time_s: float | None = None

    def step(self, dt: float, elapsed_s: float, channel: GilbertElliottChannel, ch: int) -> None:
        if self.done:
            return
        self.time_since_progress_s += dt
        if self.time_since_progress_s >= self.stall_threshold_s:
            self.stalled = True

        self.wait_remaining_s -= dt
        if self.wait_remaining_s > 0.0:
            return

        # Attempt one frame transmission
        res = channel.transmit(ch, record_for_follower=False)
        if not res.delivered:
            self.retransmits += 1
            self.backoff_s = min(3.0, self.backoff_s * 1.5)
            self.wait_remaining_s = self.backoff_s
            return

        # Frame arrived; now ACK must survive the return path
        ack_ok = channel.transmit_beacon(ch)
        if not ack_ok:
            self.acks_lost += 1
            self.retransmits += 1
            self.backoff_s = min(3.0, self.backoff_s * 1.5)
            self.wait_remaining_s = self.backoff_s
            return

        # Frame acknowledged
        self.delivered += 1
        self.backoff_s = 0.25
        self.wait_remaining_s = 0.1
        self.time_since_progress_s = 0.0
        self.stalled = False
        if self.delivered >= self.total_frames:
            self.done = True
            self.completion_time_s = elapsed_s

    @property
    def delivered_pct(self) -> float:
        return round(100.0 * self.delivered / self.total_frames, 1)


class RepetitionX3Baseline:
    """Naive repetition x3: sends each frame exactly three times, no feedback."""

    def __init__(self, total_frames: int) -> None:
        self.total_frames = max(1, total_frames)
        self.frame_idx = 0
        self.copies_sent = 0
        self.frame_got = False
        self.delivered = 0
        self.done = False
        self.stalled = False

    def step(self, channel: GilbertElliottChannel, ch: int) -> None:
        if self.done:
            return
        res = channel.transmit(ch, record_for_follower=False)
        if res.delivered:
            self.frame_got = True
        self.copies_sent += 1
        if self.copies_sent >= 3:
            if self.frame_got:
                self.delivered += 1
            else:
                # Lost all 3 copies of a frame => permanent gap
                self.stalled = True
            self.frame_idx += 1
            self.copies_sent = 0
            self.frame_got = False
            if self.frame_idx >= self.total_frames:
                self.done = True

    @property
    def delivered_pct(self) -> float:
        return round(100.0 * self.delivered / self.total_frames, 1)
