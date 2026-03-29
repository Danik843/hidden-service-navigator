from __future__ import annotations

import unittest

from hidden_service_miner.ai_embeddings import load_embedding_backend
from hidden_service_miner.intent_model import predict_request_intent
from hidden_service_miner.types import RequestRecord


class AiTests(unittest.TestCase):
    def _request(self, *, title: str, body: str, theme_name: str = "Ипотека") -> RequestRecord:
        return RequestRecord(
            request_id="case-1",
            title=title,
            body=body,
            submitted_at="2026-03-28",
            agency="Отбасы Банк",
            domain="social",
            channel="portal",
            segment="B2C",
            route_type="existing",
            source_url="https://dialog.egov.kz/blogs/all-questions/1",
            theme_id="mortgage_broad",
            metadata={"theme_name": theme_name},
        )

    def test_local_onnx_embedding_backend_loads_from_models_dir(self) -> None:
        backend = load_embedding_backend()
        vectors = backend.encode(["Ипотека и реструктуризация займа"])

        self.assertTrue(str(backend.model_path).endswith(".onnx"))
        self.assertEqual(len(vectors), 1)
        self.assertEqual(len(vectors[0]), backend.embedding_dim)

    def test_intent_classifier_separates_purchase_from_restructure(self) -> None:
        purchase = self._request(
            title="Участие в жилищной программе через Отбасы Банк",
            body="Хочу купить жилье и подать заявку на участие в жилищной программе.",
        )
        restructure = self._request(
            title="Реструктуризация ипотечного займа",
            body="Прошу отсрочку и реструктуризацию займа из-за тяжелого финансового положения.",
        )

        purchase_prediction = predict_request_intent(purchase, coarse_theme_name="Ипотека")
        restructure_prediction = predict_request_intent(restructure, coarse_theme_name="Ипотека")

        self.assertNotEqual(purchase_prediction.intent_id, restructure_prediction.intent_id)
        self.assertIn("жилищн", purchase_prediction.ai_reason.lower())
        self.assertIn("реструктур", restructure_prediction.predicted_service_name.lower())

    def test_rule_fallback_turns_on_when_model_confidence_is_forced_high(self) -> None:
        request = self._request(
            title="Неясный вопрос по ипотеке",
            body="Нужна помощь по моей ситуации.",
        )

        prediction = predict_request_intent(
            request,
            coarse_theme_name="Ипотека",
            minimum_confidence=0.9999,
        )

        self.assertEqual(prediction.split_method, "rule_fallback")
        self.assertTrue(prediction.ai_reason)

    def test_prediction_name_is_not_generic(self) -> None:
        request = self._request(
            title="Участие в жилищной программе через Отбасы Банк",
            body="Хочу купить жилье и подать заявку на участие в жилищной программе.",
        )

        prediction = predict_request_intent(request, coarse_theme_name="Ипотека")

        self.assertNotEqual(prediction.predicted_service_name, "Ипотека")
        self.assertNotIn("Онлайн-услуга", prediction.predicted_service_name)


if __name__ == "__main__":
    unittest.main()
