"""Generate labelled 1-second rolling-window traces from the real simulator.

Separates training ranges from held-out test seeds AND parameter ranges
to evaluate generalization honestly.
"""

from __future__ import annotations

import random

from server.channel import GilbertElliottChannel
from server.crypto import KimoyoCrypto
from server.hopping import FrequencyHopper
from server.ml.features import WindowAccumulator

BASE_CLASSES = [
    "normal_instability",
    "jamming",
    "follower_jamming",
    "spoofing_replay",
]


def _simulate_windows(
    label: str,
    seed: int,
    n_windows: int,
    instability_range: tuple[float, float],
    forged_rate_range: tuple[float, float],
    ticks_per_window: int = 10,
    droplets_per_tick: int = 3,
    extra_attack: str | None = None,
) -> list[list[float]]:
    rng = random.Random(seed)
    ch_model = GilbertElliottChannel(seed=seed)
    crypto = KimoyoCrypto(seed=seed)
    hopper = FrequencyHopper(crypto.k_hop, seed=seed)
    ch_model.set_instability(rng.uniform(*instability_range))

    if label == "jamming":
        ch_model.set_jammer_mode(rng.choice(["camp", "sweep"]))
    elif label == "follower_jamming":
        ch_model.set_jammer_mode("follow")
    else:
        ch_model.set_jammer_mode("off")

    forged_prob = rng.uniform(*forged_rate_range) if label in ("spoofing_replay", extra_attack) else 0.0
    rows: list[list[float]] = []
    did = 1
    for _ in range(n_windows):
        acc = WindowAccumulator()
        for _t in range(ticks_per_window):
            ch_model.advance_tick()
            for _d in range(droplets_per_tick):
                ch = hopper.select_channel(beacon_ok=not ch_model.beacon_killed)
                acc.record_sent(ch)
                res = ch_model.transmit(ch)
                acc.record_outcome(ch, res.delivered, res.reason)
                if ch_model.transmit_beacon(ch):
                    hopper.update_on_beacon(ch, res.delivered)
                did += 1

                # Inject realistic spoofing / replay events for spoofing class
                if forged_prob > 0.0 and rng.random() < forged_prob:
                    if label == extra_attack:
                        # Spare twist attack stub: heavier burst of stale/bad_tag frames
                        kind = rng.choice(["bad_tag", "stale_epoch", "bad_tag"])
                    else:
                        kind = rng.choice(["bad_tag", "stale_epoch", "replay"])
                    acc.record_quarantine(kind)
        rows.append(acc.extract_vector())
    return rows


def generate_dataset(
    seeds_per_class_train: int = 8,
    seeds_per_class_test: int = 4,
    windows_per_seed: int = 10,
    extra_attack: str | None = None,
) -> tuple[list[list[float]], list[str], list[list[float]], list[str]]:
    """Return (X_train, y_train, X_test, y_test) with held-out seeds AND param ranges."""
    classes = list(BASE_CLASSES)
    if extra_attack and extra_attack not in classes:
        classes.append(extra_attack)

    X_train: list[list[float]] = []
    y_train: list[str] = []
    X_test: list[list[float]] = []
    y_test: list[str] = []

    for ci, label in enumerate(classes):
        for s in range(seeds_per_class_train):
            seed = 1000 * (ci + 1) + s
            rows = _simulate_windows(
                label=label,
                seed=seed,
                n_windows=windows_per_seed,
                instability_range=(0.15, 0.55) if label != "normal_instability" else (0.05, 0.65),
                forged_rate_range=(0.15, 0.45) if label != extra_attack else (0.45, 0.80),
                extra_attack=extra_attack,
            )
            X_train.extend(rows)
            y_train.extend([label] * len(rows))

        # Held-out seeds AND shifted parameter ranges
        for s in range(seeds_per_class_test):
            seed = 9000 + 1000 * (ci + 1) + s
            rows = _simulate_windows(
                label=label,
                seed=seed,
                n_windows=windows_per_seed,
                instability_range=(0.45, 0.80) if label != "normal_instability" else (0.20, 0.78),
                forged_rate_range=(0.10, 0.35) if label != extra_attack else (0.35, 0.70),
                extra_attack=extra_attack,
            )
            X_test.extend(rows)
            y_test.extend([label] * len(rows))

    return X_train, y_train, X_test, y_test
