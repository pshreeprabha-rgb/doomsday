"""Authenticated encryption, epoch key derivation, replay window, and quarantine.

IMPORTANT:
- Epoch key derivation is K_e = HMAC-SHA256(K_root, epoch).
- This is NOT forward-secure (do not call it a ratchet). Compromising K_root
  breaks all epochs. Compromising a single K_e exposes only that epoch.
- Separate subkeys: K_hop = HMAC-SHA256(K_root, b"hop"), K_bump = HMAC-SHA256(K_root, b"bump").
- Per-droplet ChaCha20-Poly1305 with a FULL 16-byte tag.
- 12-byte nonce derived from epoch || droplet_id (never transmitted on wire).
- Nonce safety: every session/reroll/reset incorporates a fresh run_id into K_root
  so (key, nonce) never repeats across runs.
"""

from __future__ import annotations

import hashlib
import hmac
import struct
from collections import deque
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

TAG_BYTES = 16
REPLAY_WINDOW = 256
AUTO_BUMP_COOLDOWN_S = 10.0

# Monotonic process-local counter ensuring unique K_root on every reroll/reset.
_RUN_COUNTER = 0


def _next_run_id() -> int:
    global _RUN_COUNTER
    _RUN_COUNTER += 1
    return _RUN_COUNTER


def _derive_key(root: bytes, label: bytes) -> bytes:
    return hmac.new(root, label, hashlib.sha256).digest()


def _derive_nonce(epoch: int, droplet_id: int) -> bytes:
    """12-byte nonce derived from epoch (4 bytes) || droplet_id (8 bytes)."""
    return struct.pack(">IQ", epoch & 0xFFFFFFFF, droplet_id & 0xFFFFFFFFFFFFFFFF)


def _aad(epoch: int, tier: int, kind: str, seq: int) -> bytes:
    """Header bytes authenticated as AAD (includes epoch)."""
    return f"{epoch}|{tier}|{kind}|{seq}".encode("ascii")


@dataclass
class WirePacket:
    droplet_id: int
    epoch: int
    tier: int
    kind: str
    seq: int
    ciphertext_with_tag: bytes  # plaintext len + 16-byte Poly1305 tag


@dataclass
class VerifyResult:
    ok: bool
    reason: str  # "ok", "bad_tag", "stale_epoch", or "replay"
    plaintext: bytes = b""
    claimed_epoch: int = 0


class KimoyoCrypto:
    """Symmetric AEAD + epoch key derivation + sliding-window replay guard."""

    def __init__(self, seed: int, initial_epoch: int = 1) -> None:
        self.run_id = _next_run_id()
        seed_bytes = struct.pack(">Q", seed & 0xFFFFFFFFFFFFFFFF)
        seed_material = struct.pack(">QQ", seed & 0xFFFFFFFFFFFFFFFF, self.run_id)
        self.k_root = hashlib.sha256(b"KIMOYO-ROOT-v2|" + seed_material).digest()
        # K_hop is derived independently from K_e so a leaked session key never reveals
        # the hop sequence, and stays deterministic for a fixed seed.
        self.k_hop = _derive_key(hashlib.sha256(b"KIMOYO-HOP-SEED|" + seed_bytes).digest(), b"hop")
        self.k_bump = _derive_key(self.k_root, b"bump")
        self.epoch = initial_epoch
        self.leaked_epochs: set[int] = set()
        self._seen_ids: deque[int] = deque()
        self._seen_set: set[int] = set()
        self.last_auto_bump_s: float = -AUTO_BUMP_COOLDOWN_S - 1.0

    def epoch_key(self, epoch: int) -> bytes:
        return _derive_key(self.k_root, struct.pack(">I", epoch & 0xFFFFFFFF))

    def seal(self, droplet_id: int, tier: int, kind: str, seq: int, plaintext: bytes) -> WirePacket:
        """Encrypt and authenticate a droplet with ChaCha20-Poly1305 (full 16-byte tag)."""
        aead = ChaCha20Poly1305(self.epoch_key(self.epoch))
        nonce = _derive_nonce(self.epoch, droplet_id)
        aad = _aad(self.epoch, tier, kind, seq)
        ct = aead.encrypt(nonce, plaintext, aad)
        assert len(ct) == len(plaintext) + TAG_BYTES
        return WirePacket(
            droplet_id=droplet_id,
            epoch=self.epoch,
            tier=tier,
            kind=kind,
            seq=seq,
            ciphertext_with_tag=ct,
        )

    def forge_invalid_tag(self, droplet_id: int, claimed_epoch: int | None = None) -> WirePacket:
        """Create a forged packet with an invalid authentication tag."""
        ep = self.epoch if claimed_epoch is None else claimed_epoch
        bad_ct = b"\xde\xad\xbe\xef" * 4 + b"\x00" * TAG_BYTES
        return WirePacket(
            droplet_id=droplet_id,
            epoch=ep,
            tier=1,
            kind="sys",
            seq=0,
            ciphertext_with_tag=bad_ct,
        )

    def forge_with_leaked_key(self, droplet_id: int, leaked_epoch: int) -> WirePacket:
        """Create a packet validly signed under a leaked epoch key."""
        aead = ChaCha20Poly1305(self.epoch_key(leaked_epoch))
        nonce = _derive_nonce(leaked_epoch, droplet_id)
        aad = _aad(leaked_epoch, 1, "sys", 0)
        ct = aead.encrypt(nonce, b"FORGED-BY-ATTACK", aad)
        return WirePacket(
            droplet_id=droplet_id,
            epoch=leaked_epoch,
            tier=1,
            kind="sys",
            seq=0,
            ciphertext_with_tag=ct,
        )

    def make_bump_message(self, new_epoch: int) -> bytes:
        """Authenticated epoch-bump control message signed with K_bump."""
        body = struct.pack(">I", new_epoch & 0xFFFFFFFF)
        mac = hmac.new(self.k_bump, b"BUMP|" + body, hashlib.sha256).digest()
        return body + mac

    def apply_bump_message(self, msg: bytes) -> tuple[int, int] | None:
        """Verify K_bump control message and advance epoch."""
        if len(msg) != 4 + 32:
            return None
        body, mac = msg[:4], msg[4:]
        expected = hmac.new(self.k_bump, b"BUMP|" + body, hashlib.sha256).digest()
        if not hmac.compare_digest(mac, expected):
            return None
        (new_epoch,) = struct.unpack(">I", body)
        old = self.epoch
        if new_epoch > self.epoch:
            self.epoch = new_epoch
            return old, new_epoch
        return None

    def leak_current_epoch(self) -> int:
        self.leaked_epochs.add(self.epoch)
        return self.epoch

    def rotate_epoch(self, now_s: float | None = None, enforce_cooldown: bool = False) -> tuple[int, int] | None:
        """Bump epoch via authenticated K_bump message."""
        if enforce_cooldown and now_s is not None:
            if (now_s - self.last_auto_bump_s) < AUTO_BUMP_COOLDOWN_S:
                return None
        msg = self.make_bump_message(self.epoch + 1)
        changed = self.apply_bump_message(msg)
        if changed and enforce_cooldown and now_s is not None:
            self.last_auto_bump_s = now_s
        return changed

    def _is_replay(self, droplet_id: int) -> bool:
        return droplet_id in self._seen_set

    def _record_seen(self, droplet_id: int) -> None:
        if droplet_id in self._seen_set:
            return
        self._seen_ids.append(droplet_id)
        self._seen_set.add(droplet_id)
        while len(self._seen_ids) > REPLAY_WINDOW:
            evicted = self._seen_ids.popleft()
            self._seen_set.discard(evicted)

    def verify_and_open(self, pkt: WirePacket) -> VerifyResult:
        """Verify epoch window, replay window, and full 16-byte AEAD tag.

        Quarantine reasons are strictly: 'bad_tag', 'stale_epoch', or 'replay'.
        """
        # 1. Epoch acceptance window: current epoch +/- 1
        #    (Except: once a key is explicitly leaked and we rotated past it, reject that leaked epoch.)
        if pkt.epoch in self.leaked_epochs and pkt.epoch < self.epoch:
            return VerifyResult(ok=False, reason="stale_epoch", claimed_epoch=pkt.epoch)
        if abs(pkt.epoch - self.epoch) > 1:
            return VerifyResult(ok=False, reason="stale_epoch", claimed_epoch=pkt.epoch)

        # 2. Sliding-window replay detection
        if self._is_replay(pkt.droplet_id):
            return VerifyResult(ok=False, reason="replay", claimed_epoch=pkt.epoch)

        # 3. Full 16-byte ChaCha20-Poly1305 verification
        aead = ChaCha20Poly1305(self.epoch_key(pkt.epoch))
        nonce = _derive_nonce(pkt.epoch, pkt.droplet_id)
        aad = _aad(pkt.epoch, pkt.tier, pkt.kind, pkt.seq)
        try:
            pt = aead.decrypt(nonce, pkt.ciphertext_with_tag, aad)
        except InvalidTag:
            return VerifyResult(ok=False, reason="bad_tag", claimed_epoch=pkt.epoch)

        self._record_seen(pkt.droplet_id)
        return VerifyResult(ok=True, reason="ok", plaintext=pt, claimed_epoch=pkt.epoch)
