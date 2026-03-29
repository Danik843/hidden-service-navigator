from __future__ import annotations

from dataclasses import dataclass

from .intent_model import intent_classifier_info, predict_request_intent
from .types import IntentPrediction, RequestRecord


@dataclass(frozen=True)
class HybridIntentPredictor:
    model_version: str

    @classmethod
    def from_repo_defaults(cls) -> "HybridIntentPredictor":
        artifact = intent_classifier_info()
        return cls(model_version=artifact.model_version)

    def predict(self, request: RequestRecord, *, coarse_theme_name: str) -> IntentPrediction:
        return predict_request_intent(request, coarse_theme_name)
