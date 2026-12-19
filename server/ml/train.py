"""Train Shuri's Eye RandomForest classifier and save metrics honestly.

Baseline model files (`model.baseline.joblib`, `metrics.baseline.json`) are NEVER
overwritten by a live `retrain(extra_attack=...)`.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import joblib
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, confusion_matrix

from server.ml.features import FEATURE_NAMES
from server.ml.gen_traces import generate_dataset

ML_DIR = Path(__file__).resolve().parent
MODEL_PATH = ML_DIR / "model.joblib"
METRICS_PATH = ML_DIR / "metrics.json"
BASELINE_MODEL_PATH = ML_DIR / "model.baseline.joblib"
BASELINE_METRICS_PATH = ML_DIR / "metrics.baseline.json"


def restore_baseline_files() -> dict[str, Any]:
    """Restore model.joblib and metrics.json from the protected baseline backup."""
    if not BASELINE_MODEL_PATH.exists():
        raise FileNotFoundError(f"Missing baseline backup: {BASELINE_MODEL_PATH}")
    shutil.copy2(BASELINE_MODEL_PATH, MODEL_PATH)
    if BASELINE_METRICS_PATH.exists():
        shutil.copy2(BASELINE_METRICS_PATH, METRICS_PATH)
        return json.loads(BASELINE_METRICS_PATH.read_text(encoding="utf-8"))
    bundle = joblib.load(MODEL_PATH)
    return {"accuracy": None, "classes": [str(c) for c in bundle.get("classes", [])]}


def train_model(
    seeds_train: int = 8,
    seeds_test: int = 4,
    windows_per_seed: int = 10,
    extra_attack: str | None = None,
    save_baseline: bool = False,
) -> dict[str, Any]:
    X_train, y_train, X_test, y_test = generate_dataset(
        seeds_per_class_train=seeds_train,
        seeds_per_class_test=seeds_test,
        windows_per_seed=windows_per_seed,
        extra_attack=extra_attack,
    )
    clf = RandomForestClassifier(
        n_estimators=100,
        max_depth=12,
        random_state=42,
        class_weight="balanced",
    )
    clf.fit(X_train, y_train)

    y_pred = clf.predict(X_test)
    classes = [str(c) for c in clf.classes_]
    acc = float(accuracy_score(y_test, y_pred))
    cm = confusion_matrix(y_test, y_pred, labels=classes).tolist()

    payload = {
        "model": clf,
        "classes": classes,
        "feature_names": FEATURE_NAMES,
    }
    joblib.dump(payload, MODEL_PATH)

    metrics = {
        "accuracy": round(acc, 4),
        "classes": classes,
        "confusion_matrix": cm,
        "n_train": len(X_train),
        "n_test_heldout_ranges": len(X_test),
        "note": "Evaluated on held-out seeds AND shifted instability/forgery parameter ranges.",
    }
    METRICS_PATH.write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    # Never overwrite baseline backups during a live twist retrain.
    if save_baseline and extra_attack is None:
        shutil.copy2(MODEL_PATH, BASELINE_MODEL_PATH)
        shutil.copy2(METRICS_PATH, BASELINE_METRICS_PATH)

    return metrics


if __name__ == "__main__":
    m = train_model(save_baseline=True)
    print(json.dumps(m, indent=2))
