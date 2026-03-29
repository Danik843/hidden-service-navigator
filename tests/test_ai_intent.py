from __future__ import annotations

import unittest

from hidden_service_miner.types import RequestRecord


class AiIntentTests(unittest.TestCase):
    def test_local_embedding_backend_loads_repo_model_and_returns_fixed_size_vector(self) -> None:
        from hidden_service_miner.ai_embeddings import LocalOnnxEmbeddingBackend

        backend = LocalOnnxEmbeddingBackend.from_repo_defaults()
        vectors = backend.encode(["Ипотека и покупка жилья через Отбасы Банк", "Реструктуризация займа из-за просрочки"])

        self.assertEqual(len(vectors), 2)
        self.assertEqual(len(vectors[0]), backend.embedding_dim)
        self.assertEqual(len(vectors[1]), backend.embedding_dim)
        self.assertNotEqual(vectors[0], vectors[1])

    def test_hybrid_intent_predictor_separates_mortgage_program_and_restructure(self) -> None:
        from hidden_service_miner.ai_intent import HybridIntentPredictor

        predictor = HybridIntentPredictor.from_repo_defaults()
        purchase_prediction = predictor.predict(
            RequestRecord(
                request_id="mortgage-program",
                title="Хочу участвовать в жилищной программе через Отбасы Банк",
                body="Нужно подать заявку на покупку жилья через Отбасы Банк.",
                submitted_at="2026-03-28",
                agency="Отбасы Банк",
                domain="social",
                channel="portal",
                segment="B2C",
                route_type="existing",
                source_url="https://dialog.egov.kz/blogs/all-questions/900001",
                theme_id="mortgage_broad",
                metadata={"theme_name": "Ипотека"},
            ),
            coarse_theme_name="Ипотека",
        )
        restructure_prediction = predictor.predict(
            RequestRecord(
                request_id="mortgage-restructure",
                title="Прошу реструктуризацию ипотечного займа",
                body="Нужна отсрочка платежа и реструктуризация из-за тяжелого финансового положения.",
                submitted_at="2026-03-28",
                agency="Отбасы Банк",
                domain="social",
                channel="portal",
                segment="B2C",
                route_type="existing",
                source_url="https://dialog.egov.kz/blogs/all-questions/900002",
                theme_id="mortgage_broad",
                metadata={"theme_name": "Ипотека"},
            ),
            coarse_theme_name="Ипотека",
        )

        self.assertEqual(purchase_prediction.intent_id, "mortgage_program")
        self.assertEqual(restructure_prediction.intent_id, "mortgage_restructure")
        self.assertEqual(purchase_prediction.split_method, "ml_primary")
        self.assertEqual(restructure_prediction.split_method, "ml_primary")

    def test_hybrid_intent_predictor_uses_rule_fallback_for_unknown_request(self) -> None:
        from hidden_service_miner.ai_intent import HybridIntentPredictor

        predictor = HybridIntentPredictor.from_repo_defaults()
        prediction = predictor.predict(
            RequestRecord(
                request_id="unknown-theme",
                title="Не могу понять, что делать",
                body="Прошу дать общее разъяснение по моей ситуации без явного сценария.",
                submitted_at="2026-03-28",
                agency="Неизвестный орган",
                domain="justice",
                channel="portal",
                segment="B2C",
                route_type="manual",
                source_url="https://dialog.egov.kz/blogs/all-questions/900003",
                theme_id="general_questions",
                metadata={"theme_name": "Общие вопросы"},
            ),
            coarse_theme_name="Общие вопросы",
        )

        self.assertEqual(prediction.split_method, "rule_fallback")
        self.assertTrue(prediction.ai_reason)


if __name__ == "__main__":
    unittest.main()
