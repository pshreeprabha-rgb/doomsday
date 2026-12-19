"""Parameterized quick retrainer for a new twist attack class (<2 min)."""

from __future__ import annotations

import json
import sys
from typing import Any

from server.ml.train import train_model


def retrain_for_attack(attack_name: str = "burst_spoof", quick: bool = True) -> dict[str, Any]:
    seeds_train = 4 if quick else 8
    seeds_test = 2 if quick else 4
    windows = 6 if quick else 10
    metrics = train_model(
        seeds_train=seeds_train,
        seeds_test=seeds_test,
        windows_per_seed=windows,
        extra_attack=attack_name,
    )
    return {
        "attack": attack_name,
        "accuracy": metrics["accuracy"],
        "classes": metrics["classes"],
        "confusion_matrix": metrics["confusion_matrix"],
    }


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "burst_spoof"
    print(json.dumps(retrain_for_attack(name, quick=True), indent=2))
