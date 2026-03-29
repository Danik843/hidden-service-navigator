from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from .config import load_config
from .intent_model import build_intent_feature_vector, load_intent_classifier_bundle
from .types import RequestRecord


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _request(row: dict[str, str], *, index: int) -> RequestRecord:
    return RequestRecord(
        request_id=f"eval-{index}",
        title=row["title"],
        body=row["body"],
        submitted_at="2026-03-29",
        agency="Hidden Service Miner",
        domain="social",
        channel="portal",
        segment="B2C",
        route_type="existing",
        source_url="https://example.org",
        theme_id=row["coarse_theme_name"],
        metadata={"theme_name": row["coarse_theme_name"]},
    )


def eval_intent_model(labels_path: Path | None = None) -> dict[str, object]:
    config = load_config(fail_fast=False)
    labels_file = labels_path or (config.model_dir.parent / "samples" / "labels" / "intent_labels.csv")
    rows = _rows(labels_file)
    classifier = load_intent_classifier_bundle()["classifier"]
    features = np.stack(
        [
            build_intent_feature_vector(_request(row, index=index), coarse_theme_name=row["coarse_theme_name"])
            for index, row in enumerate(rows, start=1)
        ]
    )
    expected = [row["intent_id"] for row in rows]
    predicted = list(classifier.predict(features))
    correct = sum(1 for left, right in zip(expected, predicted, strict=True) if left == right)
    accuracy = correct / len(expected) if expected else 0.0
    payload = {
        "evaluated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "row_count": len(rows),
        "accuracy": round(float(accuracy), 4),
        "expected": expected,
        "predicted": predicted,
    }
    eval_dir = config.model_dir / "intent_split" / "eval_runs"
    eval_dir.mkdir(parents=True, exist_ok=True)
    (eval_dir / "latest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def main() -> None:
    result = eval_intent_model()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
