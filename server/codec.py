"""Kimoyo Link codecs:
- Tier 1: Systematic 16-byte chunks + XOR parity groups + one repetition pass.
- Tier 2: LT fountain code (Robust Soliton distribution) with belief-propagation
          peeling decoder for an original 64x64 1-bit geometric glyph (512 bytes, 32 chunks).
- Priority scheduler: Tier 1 always goes first; Tier 2 interleaves afterwards.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass

CHUNK_SIZE = 16
TIER2_DIM = 64
TIER2_BYTES = (TIER2_DIM * TIER2_DIM) // 8  # 512 bytes
TIER2_K = TIER2_BYTES // CHUNK_SIZE  # 32 chunks

DEFAULT_DISTRESS_PAYLOAD = json.dumps(
    {
        "node": "OUTPOST-DELTA-7",
        "coords": "1.2921S, 36.8219E",
        "vitals": "HR:118 SPO2:91",
        "msg": "BREACH IN SECTOR 4. NEED EXTRACTION.",
    }
)


def make_original_glyph_bytes() -> bytes:
    """Create an original Wakanda-style geometric 64x64 1-bit glyph (512 bytes)."""
    bits = bytearray(TIER2_BYTES)
    for y in range(TIER2_DIM):
        for x in range(TIER2_DIM):
            dx = x - 31.5
            dy = y - 31.5
            r = math.hypot(dx, dy)
            ring = 26.0 <= r <= 29.0
            diamond = 14.0 <= (abs(dx) + abs(dy)) <= 18.0
            pillar = abs(dx) <= 2.2 and abs(dy) <= 11.0
            chev = abs(abs(dx) - abs(dy)) <= 1.2 and 19.0 <= r <= 25.0
            if ring or diamond or pillar or chev:
                idx = y * TIER2_DIM + x
                bits[idx >> 3] |= 1 << (idx & 7)
    return bytes(bits)


def _xor_bytes(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


def _chunk_bytes(data: bytes, chunk_size: int = CHUNK_SIZE) -> list[bytes]:
    if not data:
        return [b"\x00" * chunk_size]
    pad = (-len(data)) % chunk_size
    padded = data + (b"\x00" * pad)
    return [padded[i : i + chunk_size] for i in range(0, len(padded), chunk_size)]


def _decoded_pixel_indices(chunks: list[bytes | None]) -> list[int]:
    """Return foreground pixel indices (0..4095) for all decoded Tier 2 chunks."""
    pixels: list[int] = []
    for cidx, chunk in enumerate(chunks):
        if chunk is None:
            continue
        base_bit = cidx * CHUNK_SIZE * 8
        for b_i, byte in enumerate(chunk):
            if byte == 0:
                continue
            for bit in range(8):
                if byte & (1 << bit):
                    pixels.append(base_bit + b_i * 8 + bit)
    return pixels


# ---------------- TIER 1 ----------------


@dataclass
class Droplet:
    tier: int
    droplet_id: int
    kind: str  # "sys", "parity", "lt"
    seq: int  # within tier stream
    payload: bytes  # 16 bytes
    msg_id: str = ""


DEFAULT_BURST_MESSAGES: list[tuple[str, int, str]] = [
    (
        "STATUS",
        1,
        json.dumps({"priority": "STATUS", "msg": "PERIMETER SENSORS NOMINAL. BATTERY 78%."}),
    ),
    (
        "LOGISTICS",
        2,
        json.dumps({"priority": "LOGISTICS", "msg": "MED-KIT DROP NEEDED AT GRID 4B."}),
    ),
    (
        "MEDICAL",
        3,
        json.dumps({"priority": "MEDICAL", "msg": "CRITICAL CASUALTY. TRAUMA TEAM NOW."}),
    ),
]


@dataclass
class Tier1QueueItem:
    msg_id: str
    priority: str
    rank: int
    encoder: Tier1Codec
    decoder: Tier1Decoder
    decoded_at_ms: int | None = None


class Tier1Codec:
    """Systematic + XOR parity over small groups + one repetition pass."""

    def __init__(self, payload_text: str = DEFAULT_DISTRESS_PAYLOAD) -> None:
        raw = payload_text.encode("utf-8")
        self.raw_len = len(raw)
        self.chunks = _chunk_bytes(raw, CHUNK_SIZE)
        self.k = len(self.chunks)
        # Prebuild parity groups (pairs + triples + global)
        self.parity_groups: list[list[int]] = []
        for i in range(0, self.k, 2):
            if i + 1 < self.k:
                self.parity_groups.append([i, i + 1])
        for i in range(0, self.k, 3):
            grp = [j for j in range(i, min(i + 3, self.k))]
            if len(grp) >= 2:
                self.parity_groups.append(grp)
        if self.k >= 2:
            self.parity_groups.append(list(range(self.k)))

        self._tx_cursor = 0
        self._cycle = self._build_cycle()

    def _build_cycle(self) -> list[tuple[str, int, bytes]]:
        items: list[tuple[str, int, bytes]] = []
        # 1. Systematic raw chunks first
        for i, ch in enumerate(self.chunks):
            items.append(("sys", i, ch))
        # 2. XOR parity chunks over small groups
        for gi, grp in enumerate(self.parity_groups):
            acc = b"\x00" * CHUNK_SIZE
            for idx in grp:
                acc = _xor_bytes(acc, self.chunks[idx])
            items.append(("parity", gi, acc))
        # 3. One repetition pass of systematic chunks
        for i, ch in enumerate(self.chunks):
            items.append(("sys", i, ch))
        return items

    def next_droplet(self, droplet_id: int) -> Droplet:
        kind, seq, data = self._cycle[self._tx_cursor % len(self._cycle)]
        self._tx_cursor += 1
        return Droplet(tier=1, droplet_id=droplet_id, kind=kind, seq=seq, payload=data)


class Tier1Decoder:
    def __init__(self, k: int, raw_len: int, parity_groups: list[list[int]]) -> None:
        self.k = k
        self.raw_len = raw_len
        self.parity_groups = parity_groups
        self.decoded: list[bytes | None] = [None] * k
        self.equations: list[tuple[set[int], bytes]] = []
        self.packets_received = 0
        self.done = False

    def receive(self, droplet: Droplet) -> bool:
        """Feed an authenticated Tier 1 droplet. Returns True when newly complete."""
        if self.done:
            return False
        self.packets_received += 1
        if droplet.kind == "sys":
            idx = droplet.seq
            if 0 <= idx < self.k and self.decoded[idx] is None:
                self.decoded[idx] = droplet.payload
        elif droplet.kind == "parity":
            gi = droplet.seq
            if 0 <= gi < len(self.parity_groups):
                self.equations.append((set(self.parity_groups[gi]), droplet.payload))
        self._peel()
        if all(c is not None for c in self.decoded):
            self.done = True
            return True
        return False

    def _peel(self) -> None:
        changed = True
        while changed:
            changed = False
            next_eqs: list[tuple[set[int], bytes]] = []
            for indices, val in self.equations:
                rem = set()
                cur = val
                for idx in indices:
                    if self.decoded[idx] is not None:
                        cur = _xor_bytes(cur, self.decoded[idx])  # type: ignore[arg-type]
                    else:
                        rem.add(idx)
                if len(rem) == 1:
                    only = next(iter(rem))
                    self.decoded[only] = cur
                    changed = True
                elif len(rem) > 1:
                    next_eqs.append((rem, cur))
            self.equations = next_eqs

    def payload_text(self) -> str:
        raw = b"".join(c if c is not None else b"\x00" * CHUNK_SIZE for c in self.decoded)
        return raw[: self.raw_len].decode("utf-8", errors="replace")


# ---------------- TIER 2 (LT FOUNTAIN CODE) ----------------


def _robust_soliton_cdf(k: int, c: float = 0.25, delta: float = 0.5) -> list[float]:
    """Robust Soliton distribution CDF over degrees 1..k."""
    rho = [0.0] * (k + 1)
    rho[1] = 1.0 / k
    for d in range(2, k + 1):
        rho[d] = 1.0 / (d * (d - 1))

    R = c * math.log(k / delta) * math.sqrt(k)
    pivot = max(1, min(k, int(round(k / max(1e-6, R)))))
    tau = [0.0] * (k + 1)
    for d in range(1, pivot):
        tau[d] = R / (d * k)
    tau[pivot] = R * math.log(max(1.0, R / delta)) / k

    mu = [rho[d] + tau[d] for d in range(1, k + 1)]
    Z = sum(mu)
    cdf: list[float] = []
    acc = 0.0
    for val in mu:
        acc += val / Z
        cdf.append(acc)
    cdf[-1] = 1.0
    return cdf


def lt_neighbors(droplet_id: int, k: int, cdf: list[float], extra_overhead: bool = False) -> list[int]:
    """Derive a droplet's neighbour set deterministically from its id (never transmitted)."""
    rng = random.Random((droplet_id * 2654435761) ^ 0xA5A5A5A5)
    if extra_overhead and droplet_id % 3 == 0:
        degree = 1
    else:
        u = rng.random()
        degree = 1
        for i, threshold in enumerate(cdf):
            if u <= threshold:
                degree = i + 1
                break
    return sorted(rng.sample(range(k), min(degree, k)))


class Tier2LTCodec:
    """LT fountain encoder for the 64x64 1-bit emblem (32 chunks of 16 bytes)."""

    def __init__(self, glyph_bytes: bytes | None = None) -> None:
        self.data = glyph_bytes if glyph_bytes is not None else make_original_glyph_bytes()
        assert len(self.data) == TIER2_BYTES
        self.chunks = _chunk_bytes(self.data, CHUNK_SIZE)
        self.k = len(self.chunks)
        self.cdf = _robust_soliton_cdf(self.k)
        self.boost_low_degree = False

    def next_droplet(self, droplet_id: int) -> Droplet:
        nbrs = lt_neighbors(droplet_id, self.k, self.cdf, extra_overhead=self.boost_low_degree)
        acc = b"\x00" * CHUNK_SIZE
        for idx in nbrs:
            acc = _xor_bytes(acc, self.chunks[idx])
        return Droplet(tier=2, droplet_id=droplet_id, kind="lt", seq=droplet_id, payload=acc)


class Tier2LTDecoder:
    """Belief-propagation peeling decoder for LT fountain droplets."""

    def __init__(self, k: int = TIER2_K) -> None:
        self.k = k
        self.cdf = _robust_soliton_cdf(k)
        self.decoded: list[bytes | None] = [None] * k
        self.ripple: list[tuple[set[int], bytes]] = []
        self.packets_received = 0
        self.decoded_count = 0
        self.boost_low_degree = False
        self._frozen_overhead_pct: float | None = None

    def receive(self, droplet: Droplet) -> bool:
        """Feed an authenticated Tier 2 droplet. Returns True if newly decoded count increased."""
        if self.done:
            return False
        before = self.decoded_count
        self.packets_received += 1
        nbrs = set(
            lt_neighbors(
                droplet.droplet_id,
                self.k,
                self.cdf,
                extra_overhead=self.boost_low_degree,
            )
        )
        self.ripple.append((nbrs, droplet.payload))
        self._peel()
        if self.done and self._frozen_overhead_pct is None:
            self._frozen_overhead_pct = round(
                max(0.0, (self.packets_received / float(self.k) - 1.0) * 100.0),
                1,
            )
        return self.decoded_count > before

    def _peel(self) -> None:
        changed = True
        while changed:
            changed = False
            next_ripple: list[tuple[set[int], bytes]] = []
            for nbrs, val in self.ripple:
                rem = set()
                cur = val
                for idx in nbrs:
                    if self.decoded[idx] is not None:
                        cur = _xor_bytes(cur, self.decoded[idx])  # type: ignore[arg-type]
                    else:
                        rem.add(idx)
                if len(rem) == 1:
                    only = next(iter(rem))
                    if self.decoded[only] is None:
                        self.decoded[only] = cur
                        self.decoded_count += 1
                        changed = True
                elif len(rem) > 1:
                    next_ripple.append((rem, cur))
            self.ripple = next_ripple

    @property
    def done(self) -> bool:
        return self.decoded_count >= self.k

    @property
    def pct(self) -> float:
        return round(100.0 * self.decoded_count / max(1, self.k), 1)

    @property
    def overhead_pct(self) -> float:
        if self._frozen_overhead_pct is not None:
            return self._frozen_overhead_pct
        if self.decoded_count == 0:
            return 0.0
        return round(
            max(0.0, (self.packets_received / float(self.k) - 1.0) * 100.0),
            1,
        )

    def pixels(self) -> list[int]:
        return _decoded_pixel_indices(self.decoded)


class PriorityScheduler:
    """Schedules Tier 1 droplets strictly ahead of Tier 2.

    Supports both a single default Tier 1 message and a multi-message priority
    queue (e.g. MEDICAL=3 > LOGISTICS=2 > STATUS=1). Higher-rank undecoded
    messages always preempt lower-rank messages and Tier 2.
    """

    def __init__(self, t1: Tier1Codec, t2: Tier2LTCodec) -> None:
        self.t1 = t1
        self.t2 = t2
        self.queue: list[Tier1QueueItem] = []
        self.decoded_order: list[Tier1QueueItem] = []

    def enqueue_burst(self, messages: list[tuple[str, int, str]] | None = None) -> list[Tier1QueueItem]:
        """Queue multiple Tier 1 messages; sorts strictly by descending priority rank."""
        specs = messages if messages is not None else DEFAULT_BURST_MESSAGES
        new_items: list[Tier1QueueItem] = []
        for idx, (prio, rank, text) in enumerate(specs, start=1):
            enc = Tier1Codec(text)
            dec = Tier1Decoder(enc.k, enc.raw_len, enc.parity_groups)
            item = Tier1QueueItem(
                msg_id=f"{prio}-{len(self.queue) + idx}",
                priority=prio,
                rank=int(rank),
                encoder=enc,
                decoder=dec,
            )
            new_items.append(item)
        self.queue.extend(new_items)
        # Highest priority rank first
        self.queue.sort(key=lambda it: -it.rank)
        return new_items

    def active_queue_item(self) -> Tier1QueueItem | None:
        for item in self.queue:
            if not item.decoder.done:
                return item
        return None

    def get_queue_item(self, msg_id: str) -> Tier1QueueItem | None:
        for item in self.queue:
            if item.msg_id == msg_id:
                return item
        return None

    def has_pending_burst(self) -> bool:
        return self.active_queue_item() is not None

    def next_droplet(self, droplet_id: int, tier1_done: bool) -> Droplet:
        if not tier1_done:
            return self.t1.next_droplet(droplet_id)
        item = self.active_queue_item()
        if item is not None:
            dr = item.encoder.next_droplet(droplet_id)
            dr.msg_id = item.msg_id
            return dr
        return self.t2.next_droplet(droplet_id)
