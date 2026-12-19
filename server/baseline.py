"""Honest baseline protocols over the same Gilbert-Elliott channel model:
1. Stop-and-wait ARQ with exponential backoff (both data and ACKs suffer loss).
2. Selective-repeat ARQ with sliding window (window=4, data and ACKs suffer loss).
3. Naive repetition x3 (fixed-rate redundancy without adaptive fountain coding).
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
        self.elapsed_s = 0.0
        self.completion_time_s: float | None = None

    def step(self, dt: float, elapsed_s: float, channel: GilbertElliottChannel, ch: int) -> None:
        self.elapsed_s = elapsed_s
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
            self.completion_time_s = round(elapsed_s, 1)

    @property
    def delivered_pct(self) -> float:
        return round(100.0 * self.delivered / self.total_frames, 1)


class SelectiveRepeatARQBaseline:
    """Selective-repeat ARQ with sliding window (both data and ACKs suffer loss)."""

    def __init__(
        self,
        total_frames: int,
        window_size: int = 4,
        stall_threshold_s: float = 4.0,
    ) -> None:
        self.total_frames = max(1, total_frames)
        self.window_size = max(1, window_size)
        self.stall_threshold_s = stall_threshold_s
        self.acked: set[int] = set()
        self.next_base = 0
        self.retransmits = 0
        self.acks_lost = 0
        self.wait_remaining: dict[int, float] = {}
        self.backoff: dict[int, float] = {}
        self.attempted: set[int] = set()
        self.time_since_progress_s = 0.0
        self.stalled = False
        self.done = False
        self.elapsed_s = 0.0
        self.completion_time_s: float | None = None

    def step(self, dt: float, elapsed_s: float, channel: GilbertElliottChannel, ch: int) -> None:
        self.elapsed_s = elapsed_s
        if self.done:
            return
        self.time_since_progress_s += dt
        if self.time_since_progress_s >= self.stall_threshold_s:
            self.stalled = True

        # Decrement per-slot timers
        for fid in list(self.wait_remaining.keys()):
            self.wait_remaining[fid] -= dt

        # Send any ready frames within the sliding window (up to window_size per step)
        upper = min(self.total_frames, self.next_base + self.window_size)
        made_progress = False
        for fid in range(self.next_base, upper):
            if fid in self.acked:
                continue
            if self.wait_remaining.get(fid, 0.0) > 0.0:
                continue

            if fid in self.attempted:
                self.retransmits += 1
            else:
                self.attempted.add(fid)

            res = channel.transmit(ch, record_for_follower=False)
            if not res.delivered:
                b = min(3.0, self.backoff.get(fid, 0.25) * 1.5)
                self.backoff[fid] = b
                self.wait_remaining[fid] = b
                continue

            ack_ok = channel.transmit_beacon(ch)
            if not ack_ok:
                self.acks_lost += 1
                b = min(3.0, self.backoff.get(fid, 0.25) * 1.5)
                self.backoff[fid] = b
                self.wait_remaining[fid] = b
                continue

            self.acked.add(fid)
            self.wait_remaining.pop(fid, None)
            self.backoff.pop(fid, None)
            made_progress = True

        while self.next_base in self.acked and self.next_base < self.total_frames:
            self.next_base += 1

        if made_progress:
            self.time_since_progress_s = 0.0
            self.stalled = False

        if len(self.acked) >= self.total_frames:
            self.done = True
            self.completion_time_s = round(elapsed_s, 1)

    @property
    def delivered_pct(self) -> float:
        return round(100.0 * len(self.acked) / self.total_frames, 1)


class RepetitionX3Baseline:
    """Naive repetition x3: sends each frame exactly three times, no feedback.

    Same logic used in both the live simulation and tests/measure.py:
    if all 3 copies of any frame are lost, that frame is permanently missing
    (gap_count increments and stalled=True).
    """

    def __init__(self, total_frames: int) -> None:
        self.total_frames = max(1, total_frames)
        self.frame_idx = 0
        self.copies_sent = 0
        self.frame_got = False
        self.delivered = 0
        self.gap_count = 0
        self.done = False
        self.stalled = False
        self.elapsed_s = 0.0
        self.completion_time_s: float | None = None

    def step(self, channel: GilbertElliottChannel, ch: int, elapsed_s: float | None = None) -> None:
        if elapsed_s is not None:
            self.elapsed_s = elapsed_s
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
                self.gap_count += 1
                self.stalled = True
            self.frame_idx += 1
            self.copies_sent = 0
            self.frame_got = False
            if self.frame_idx >= self.total_frames:
                self.done = True
                if elapsed_s is not None:
                    self.completion_time_s = round(elapsed_s, 1)

    @property
    def delivered_pct(self) -> float:
        return round(100.0 * self.delivered / self.total_frames, 1)
