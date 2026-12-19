"""Train Shuri's Eye RandomForest classifier and save metrics honestly."""

from __future__ import annotations

import json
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


def train_model(
    seeds_train: int = 8,
    seeds_test: int = 4,
    windows_per_seed: int = 10,
    extra_attack: str | None = None,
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
    classes = list(clf.classes_)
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
    return metrics


if __name__ == "__main__":
    m = train_model()
    print(json.dumps(m, indent=2))
