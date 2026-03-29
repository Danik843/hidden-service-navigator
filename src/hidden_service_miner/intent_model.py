from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import numpy as np

from .ai_embeddings import load_embedding_backend
from .config import load_config
from .intent_taxonomy import INTENT_BY_ID, INTENT_IDS, coarse_theme_family, fallback_prediction, prediction_from_schema, request_context_text
from .types import IntentClassifierArtifact, IntentPrediction, RequestRecord

FAMILY_ORDER = ("mortgage", "kindergarten", "healthcare", "social", "business", "digital")


def _theme_family_features(request: RequestRecord, coarse_theme_name: str) -> np.ndarray:
    family = coarse_theme_family(request, coarse_theme_name)
    return np.array([1.0 if family == current else 0.0 for current in FAMILY_ORDER], dtype=np.float32)


def _lexical_features(request: RequestRecord, coarse_theme_name: str) -> np.ndarray:
    text = request_context_text(request, coarse_theme_name)
    features: list[float] = []
    for intent_id in INTENT_IDS:
        schema = INTENT_BY_ID[intent_id]
        features.append(float(sum(1 for token in schema["scope"] if token in text)))
        features.append(float(sum(1 for token in schema["keys"] if token in text)))
    return np.array(features, dtype=np.float32)


def build_intent_feature_vector(request: RequestRecord, coarse_theme_name: str) -> np.ndarray:
    backend = load_embedding_backend()
    embedding = np.asarray(backend.encode([request_context_text(request, coarse_theme_name)])[0], dtype=np.float32)
    lexical = _lexical_features(request, coarse_theme_name)
    theme = _theme_family_features(request, coarse_theme_name)
    return np.concatenate([embedding, lexical, theme]).astype(np.float32)


@lru_cache(maxsize=1)
def load_intent_classifier_bundle() -> dict[str, Any]:
    config = load_config(fail_fast=False)
    bundle = joblib.load(config.intent_model_path)
    return dict(bundle)


def intent_classifier_info() -> IntentClassifierArtifact:
    config = load_config(fail_fast=False)
    bundle = load_intent_classifier_bundle()
    return IntentClassifierArtifact(
        model_version=str(bundle["model_version"]),
        model_path=str(config.intent_model_path),
        embedding_backend="onnx_local",
        label_count=len(bundle["labels"]),
        lexical_feature_count=len(INTENT_IDS) * 2 + len(FAMILY_ORDER),
        confidence_threshold=float(bundle["confidence_threshold"]),
    )


def _rule_fallback_predict(request: RequestRecord, coarse_theme_name: str, *, model_version: str, reason_prefix: str) -> IntentPrediction:
    text = request_context_text(request, coarse_theme_name)
    best_schema = None
    best_score = 0
    family = coarse_theme_family(request, coarse_theme_name)
    for schema in INTENT_BY_ID.values():
        if schema["family"] != family:
            continue
        if not any(token in text for token in schema["scope"]):
            continue
        score = sum(1 for token in schema["keys"] if token in text)
        if score > best_score:
            best_schema = schema
            best_score = score
    if best_schema is None or best_score == 0:
        return fallback_prediction(request, coarse_theme_name, model_version=model_version, reason_prefix=reason_prefix)
    return prediction_from_schema(
        best_schema,
        request,
        coarse_theme_name,
        split_method="rule_fallback",
        model_version=model_version,
        ai_reason=f"{reason_prefix} Система оперлась на ключевые слова и широкую тему, потому что ML-предсказание было недостаточно уверенным.",
    )


def predict_request_intent(request: RequestRecord, coarse_theme_name: str, *, minimum_confidence: float | None = None) -> IntentPrediction:
    config = load_config(fail_fast=False)
    bundle = load_intent_classifier_bundle()
    classifier = bundle["classifier"]
    labels: list[str] = list(bundle["labels"])
    confidence_threshold = float(minimum_confidence if minimum_confidence is not None else bundle["confidence_threshold"])
    prototypes: dict[str, list[str]] = dict(bundle.get("prototype_titles") or {})
    feature_vector = build_intent_feature_vector(request, coarse_theme_name).reshape(1, -1)
    probabilities = classifier.predict_proba(feature_vector)[0]
    best_index = int(np.argmax(probabilities))
    predicted_intent_id = labels[best_index]
    predicted_probability = float(probabilities[best_index])
    schema = INTENT_BY_ID.get(predicted_intent_id)
    current_family = coarse_theme_family(request, coarse_theme_name)
    if schema is None or schema["family"] != current_family or predicted_probability < confidence_threshold:
        if config.rule_fallback_enabled:
            return _rule_fallback_predict(
                request,
                coarse_theme_name,
                model_version=str(bundle["model_version"]),
                reason_prefix="Сработал запасной контур.",
            )
        raise RuntimeError("Intent-модель не дала валидный сценарий, а rule fallback отключён.")
    return prediction_from_schema(
        schema,
        request,
        coarse_theme_name,
        split_method="ml_primary",
        model_version=str(bundle["model_version"]),
        ai_reason=(
            f"Локальная модель выделила сценарий '{schema['name']}' по тексту обращения и широкой теме. "
            f"Опорные примеры: {', '.join(prototypes.get(predicted_intent_id, [])[:2]) or 'нет данных'}."
        ),
        prototype_titles=tuple(prototypes.get(predicted_intent_id, [])[:3]),
    )


def save_intent_classifier_bundle(bundle: dict[str, Any], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, output_path)
    load_intent_classifier_bundle.cache_clear()
    return output_path
