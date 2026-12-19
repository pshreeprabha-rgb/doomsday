"""Shared 1-second rolling-window feature extractor for Shuri's Eye."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

NUM_CHANNELS = 5

FEATURE_NAMES = [
    "loss_ch0",
    "loss_ch1",
    "loss_ch2",
    "loss_ch3",
    "loss_ch4",
    "loss_rate",
    "max_ch_loss_gap",
    "loss_concentration",
    "loss_std",
    "jam_persistence",
    "burstiness",
    "jam_rate",
    "tag_fail_rate",
    "stale_epoch_rate",
    "duplicate_rate",
]


@dataclass
class WindowAccumulator:
    """Collects per-droplet events over a 1-second window and emits a feature vector."""

    ch_sent: list[int] = field(default_factory=lambda: [0] * NUM_CHANNELS)
    ch_lost: list[int] = field(default_factory=lambda: [0] * NUM_CHANNELS)
    ch_jammed: list[int] = field(default_factory=lambda: [0] * NUM_CHANNELS)
    sent: int = 0
    lost: int = 0
    jammed: int = 0
    bad_tag: int = 0
    stale_epoch: int = 0
    replay: int = 0
    _cur_loss_run: int = 0
    _loss_runs: list[int] = field(default_factory=list)

    def reset(self) -> None:
        self.ch_sent = [0] * NUM_CHANNELS
        self.ch_lost = [0] * NUM_CHANNELS
        self.ch_jammed = [0] * NUM_CHANNELS
        self.sent = 0
        self.lost = 0
        self.jammed = 0
        self.bad_tag = 0
        self.stale_epoch = 0
        self.replay = 0
        self._cur_loss_run = 0
        self._loss_runs = []

    def record_sent(self, ch: int) -> None:
        self.sent += 1
        self.ch_sent[ch % NUM_CHANNELS] += 1

    def record_outcome(self, ch: int, delivered: bool, reason: str) -> None:
        idx = ch % NUM_CHANNELS
        if delivered:
            if self._cur_loss_run > 0:
                self._loss_runs.append(self._cur_loss_run)
                self._cur_loss_run = 0
        else:
            self.lost += 1
            self.ch_lost[idx] += 1
            self._cur_loss_run += 1
            if reason == "jammed":
                self.jammed += 1
                self.ch_jammed[idx] += 1

    def record_quarantine(self, reason: str) -> None:
        if reason == "bad_tag":
            self.bad_tag += 1
        elif reason == "stale_epoch":
            self.stale_epoch += 1
        elif reason == "replay":
            self.replay += 1

    def extract_dict(self) -> dict[str, float]:
        denom = max(1, self.sent)
        ch_rates = [
            self.ch_lost[i] / max(1, self.ch_sent[i]) if self.ch_sent[i] > 0 else 0.0
            for i in range(NUM_CHANNELS)
        ]
        loss_rate = self.lost / denom
        max_gap = (max(ch_rates) - min(ch_rates)) if self.sent > 0 else 0.0
        sum_rates = sum(ch_rates)
        loss_concentration = (max(ch_rates) / sum_rates) if sum_rates > 1e-6 else 0.0
        mean_rate = sum_rates / NUM_CHANNELS
        loss_std = math.sqrt(sum((r - mean_rate) ** 2 for r in ch_rates) / NUM_CHANNELS)
        jam_persistence = (max(self.ch_jammed) / self.jammed) if self.jammed > 0 else 0.0

        runs = list(self._loss_runs)
        if self._cur_loss_run > 0:
            runs.append(self._cur_loss_run)
        burstiness = (sum(runs) / len(runs)) if runs else 0.0
        q_denom = max(1, self.sent + self.bad_tag + self.stale_epoch + self.replay)
        return {
            "loss_ch0": round(ch_rates[0], 4),
            "loss_ch1": round(ch_rates[1], 4),
            "loss_ch2": round(ch_rates[2], 4),
            "loss_ch3": round(ch_rates[3], 4),
            "loss_ch4": round(ch_rates[4], 4),
            "loss_rate": round(loss_rate, 4),
            "max_ch_loss_gap": round(max_gap, 4),
            "loss_concentration": round(loss_concentration, 4),
            "loss_std": round(loss_std, 4),
            "jam_persistence": round(jam_persistence, 4),
            "burstiness": round(burstiness, 4),
            "jam_rate": round(self.jammed / denom, 4),
            "tag_fail_rate": round(self.bad_tag / q_denom, 4),
            "stale_epoch_rate": round(self.stale_epoch / q_denom, 4),
            "duplicate_rate": round(self.replay / q_denom, 4),
        }

    def extract_vector(self) -> list[float]:
        d = self.extract_dict()
        return [d[k] for k in FEATURE_NAMES]
