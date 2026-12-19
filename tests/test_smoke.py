"""Fast smoke tests for Kimoyo Link core modules and CONTRACT.md rules."""

from __future__ import annotations

from server.baseline import ARQBaseline, RepetitionX3Baseline
from server.channel import GilbertElliottChannel
from server.codec import (
    DEFAULT_DISTRESS_PAYLOAD,
    Tier1Codec,
    Tier1Decoder,
    Tier2LTCodec,
    Tier2LTDecoder,
)
from server.crypto import KimoyoCrypto
from server.hopping import FrequencyHopper


def test_crypto_quarantine_and_nonce_safety() -> None:
    c1 = KimoyoCrypto(seed=101)
    c2 = KimoyoCrypto(seed=101)
    assert c1.k_root != c2.k_root, "reroll/reset must generate fresh K_root for nonce safety"

    pkt = c1.seal(1, 1, "sys", 0, b"0123456789abcdef")
    assert len(pkt.ciphertext_with_tag) == 32  # 16 plaintext + 16 full Poly1305 tag

    assert c1.verify_and_open(pkt).ok is True
    assert c1.verify_and_open(pkt).reason == "replay"
    assert c1.verify_and_open(c1.forge_invalid_tag(2)).reason == "bad_tag"

    leaked = c1.leak_current_epoch()
    old_k_hop = c1.k_hop
    assert c1.rotate_epoch() == (1, 2)
    assert c1.k_hop == old_k_hop
    assert c1.verify_and_open(c1.forge_with_leaked_key(3, leaked)).reason == "stale_epoch"


def test_tier1_and_tier2_codecs() -> None:
    t1 = Tier1Codec(DEFAULT_DISTRESS_PAYLOAD)
    d1 = Tier1Decoder(t1.k, t1.raw_len, t1.parity_groups)
    for i in range(1, 60):
        dr = t1.next_droplet(i)
        if i % 3 == 0:
            continue  # simulate loss
        if d1.receive(dr):
            break
    assert d1.done
    assert d1.payload_text() == DEFAULT_DISTRESS_PAYLOAD

    t2 = Tier2LTCodec()
    d2 = Tier2LTDecoder(t2.k)
    for i in range(1, 120):
        dr = t2.next_droplet(i)
        d2.receive(dr)
        if d2.done:
            break
    assert d2.done
    assert len(d2.pixels()) > 0


def test_hopper_beacon_fallback() -> None:
    c = KimoyoCrypto(seed=42)
    h = FrequencyHopper(c.k_hop, seed=42)
    ch = h.select_channel(beacon_ok=False)
    assert 0 <= ch < 5
    h.force_blacklist([2])
    for _ in range(10):
        assert h.select_channel(beacon_ok=True) != 2


def test_channel_and_baselines() -> None:
    ch = GilbertElliottChannel(seed=99)
    ch.set_instability(0.6)
    arq = ARQBaseline(total_frames=20, stall_threshold_s=1.0)
    rep = RepetitionX3Baseline(total_frames=20)
    for t in range(30):
        ch.advance_tick()
        arq.step(0.1, t * 0.1, ch, 0)
        rep.step(ch, 0)
    assert 0.0 <= arq.delivered_pct <= 100.0
    assert 0.0 <= rep.delivered_pct <= 100.0


if __name__ == "__main__":
    test_crypto_quarantine_and_nonce_safety()
    test_tier1_and_tier2_codecs()
    test_hopper_beacon_fallback()
    test_channel_and_baselines()
    print("ALL SMOKE TESTS PASSED")
