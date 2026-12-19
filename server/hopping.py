"""Key-derived pseudo-random frequency hopping + Thompson sampling Beta bandit."""

from __future__ import annotations

import hashlib
import hmac
import random
import struct


class FrequencyHopper:
    """Combines:
    1. A pseudo-random hop sequence derived from K_hop (independent of session keys K_e).
    2. A Thompson sampling bandit (Beta(alpha, beta) per channel) updated ONLY
       when a return beacon actually arrives.
    """

    def __init__(self, k_hop: bytes, seed: int, num_channels: int = 5) -> None:
        self.k_hop = k_hop
        self.num_channels = num_channels
        self.rng = random.Random(seed ^ 0x5A5A5A5A)
        self.alpha = [2.0] * num_channels
        self.beta = [2.0] * num_channels
        self.forced_blacklist: set[int] = set()
        self.hop_step = 0
        self.last_channel = 0

    def prf_channel(self, step: int) -> int:
        """Deterministic key-derived hop channel for `step` using K_hop."""
        digest = hmac.new(self.k_hop, struct.pack(">Q", step), hashlib.sha256).digest()
        return digest[0] % self.num_channels

    def posterior_means(self) -> list[float]:
        return [
            round(self.alpha[i] / (self.alpha[i] + self.beta[i]), 3)
            for i in range(self.num_channels)
        ]

    def blacklisted_channels(self) -> list[int]:
        bl = set(self.forced_blacklist)
        for i in range(self.num_channels):
            total = self.alpha[i] + self.beta[i]
            mean = self.alpha[i] / total
            if total >= 10.0 and mean < 0.30:
                bl.add(i)
        # Never blacklist every single channel.
        if len(bl) >= self.num_channels:
            best = max(range(self.num_channels), key=lambda i: self.alpha[i] / (self.alpha[i] + self.beta[i]))
            bl.discard(best)
        return sorted(bl)

    def force_blacklist(self, channels: list[int]) -> None:
        self.forced_blacklist = {c % self.num_channels for c in channels}

    def clear_forced_blacklist(self) -> None:
        self.forced_blacklist.clear()

    def select_channel(self, beacon_ok: bool) -> int:
        """Select next channel.

        If beacon_ok is False (beacons lost/killed), fall back cleanly to the
        K_hop pseudo-random sequence (skipping forced-blacklisted channels).
        """
        step = self.hop_step
        self.hop_step += 1
        bl = set(self.blacklisted_channels())

        if not beacon_ok:
            ch = self.prf_channel(step)
            if ch in bl:
                for off in range(1, self.num_channels):
                    cand = (ch + off) % self.num_channels
                    if cand not in bl:
                        ch = cand
                        break
            self.last_channel = ch
            return ch

        # Thompson sampling across non-blacklisted channels
        candidates = [c for c in range(self.num_channels) if c not in bl] or list(range(self.num_channels))
        best_ch = candidates[0]
        best_sample = -1.0
        for c in candidates:
            s = self.rng.betavariate(self.alpha[c], self.beta[c])
            if s > best_sample:
                best_sample = s
                best_ch = c
        self.last_channel = best_ch
        return best_ch

    def update_on_beacon(self, ch: int, success: bool) -> None:
        """Update bandit posterior ONLY when a beacon actually arrived."""
        ch = ch % self.num_channels
        # Gentle decay to remain responsive when jammers move
        self.alpha[ch] = max(1.0, self.alpha[ch] * 0.94)
        self.beta[ch] = max(1.0, self.beta[ch] * 0.94)
        if success:
            self.alpha[ch] += 1.0
        else:
            self.beta[ch] += 1.0
