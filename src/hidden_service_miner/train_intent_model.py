from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression

from .ai_embeddings import build_onnx_embedding_model
from .config import load_config
from .intent_model import build_intent_feature_vector, save_intent_classifier_bundle
from .types import RequestRecord


def _load_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _request_from_row(row: dict[str, str], *, index: int) -> RequestRecord:
    return RequestRecord(
        request_id=f"train-{index}",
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


def train_intent_model(labels_path: Path | None = None) -> tuple[Path, Path]:
    config = load_config(fail_fast=False)
    labels_file = labels_path or (config.model_dir.parent / "samples" / "labels" / "intent_labels.csv")
    rows = _load_rows(labels_file)
    build_onnx_embedding_model(config.embedding_model_path)

    requests = [_request_from_row(row, index=index) for index, row in enumerate(rows, start=1)]
    features = np.stack(
        [build_intent_feature_vector(request, coarse_theme_name=row["coarse_theme_name"]) for request, row in zip(requests, rows, strict=True)]
    )
    labels = [row["intent_id"] for row in rows]
    classifier = LogisticRegression(max_iter=2500, random_state=42)
    classifier.fit(features, labels)

    prototype_titles: dict[str, list[str]] = {}
    for row in rows:
        prototype_titles.setdefault(row["intent_id"], [])
        if row["title"] not in prototype_titles[row["intent_id"]]:
            prototype_titles[row["intent_id"]].append(row["title"])

    model_version = f"hsm-intent-{datetime.now(UTC).strftime('%Y%m%d')}"
    bundle = {
        "model_version": model_version,
        "labels": list(classifier.classes_),
        "classifier": classifier,
        "confidence_threshold": 0.52,
        "prototype_titles": prototype_titles,
    }
    model_path = save_intent_classifier_bundle(bundle, config.intent_model_path)
    metadata_path = config.intent_model_path.with_suffix(".json")
    metadata_path.write_text(
        json.dumps(
            {
                "model_version": model_version,
                "embedding_model_path": str(config.embedding_model_path),
                "intent_model_path": str(config.intent_model_path),
                "label_count": len(set(labels)),
                "training_row_count": len(rows),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return config.embedding_model_path, model_path


def main() -> None:
    embedding_path, model_path = train_intent_model()
    print(f"Embedding model saved to {embedding_path}")
    print(f"Intent classifier saved to {model_path}")


if __name__ == "__main__":
    main()
