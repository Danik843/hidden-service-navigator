from __future__ import annotations

import unittest

from hidden_service_miner.analysis import build_candidates, cluster_requests, match_services
from hidden_service_miner.seed_data import load_seed_requests, load_service_catalog
from hidden_service_miner.text import dedupe_requests
from hidden_service_miner.types import RequestRecord, ServiceCatalogItem


class AnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.requests = dedupe_requests(load_seed_requests())
        cls.catalog = load_service_catalog()
        cls.clusters, cls.embedder = cluster_requests(cls.requests)
        cls.matches = match_services(cls.clusters, cls.catalog, cls.embedder)
        cls.candidates = build_candidates(cls.clusters, cls.matches)

    def test_public_demo_snapshot_splits_real_themes_into_concrete_scenarios(self) -> None:
        self.assertGreaterEqual(len(self.clusters), 5)
        self.assertTrue(
            {"healthcare_clinic_access", "digital_service_access", "education_kindergarten_access", "business_procurement_workflow", "social_benefits_support"}.issubset(
                {cluster["theme_id"] for cluster in self.clusters}
            )
        )
        self.assertTrue(all(cluster["future_service_name"] != cluster["coarse_theme_name"] for cluster in self.clusters))

    def test_match_services_finds_official_eds_entry_for_digital_theme(self) -> None:
        digital_cluster = next(cluster for cluster in self.clusters if cluster["theme_id"] == "digital_service_access")
        matched_services = self.matches[digital_cluster["cluster_id"]]

        self.assertGreaterEqual(len(matched_services), 1)
        self.assertEqual(matched_services[0][0].name, "Получение электронной цифровой подписи")
        self.assertTrue(matched_services[0][0].source_url.startswith("https://"))

    def test_candidates_keep_real_request_and_service_sources(self) -> None:
        self.assertGreaterEqual(len(self.candidates), 5)
        lead = self.candidates[0]

        self.assertTrue(lead["future_service_name"])
        self.assertTrue(lead["source_theme_name"])
        self.assertEqual(lead["coarse_theme_name"], lead["source_theme_name"])
        self.assertEqual(lead["intent_name"], lead["cluster_name"])
        self.assertIn("representative_requests", lead)
        self.assertGreaterEqual(len(lead["representative_requests"]), 2)
        self.assertTrue(
            all(
                request["source_trace"]["url"].startswith("https://dialog.egov.kz/")
                for request in lead["representative_requests"]
            )
        )
        self.assertIn("matched_services", lead)
        self.assertGreaterEqual(len(lead["matched_services"]), 1)
        self.assertTrue(
            all(
                service["source_trace"]["url"].startswith("https://")
                for service in lead["matched_services"]
            )
        )

    def test_cluster_requests_sorts_mixed_format_dates_by_real_date(self) -> None:
        older = RequestRecord(
            request_id="case-older",
            title="Поздний ответ по поликлинике",
            body="Нужно ускорить запись к врачу.",
            submitted_at="31.01.2026",
            agency="Минздрав",
            domain="healthcare",
            channel="portal",
            segment="B2C",
            route_type="manual",
            source_url="https://dialog.egov.kz/blogs/all-questions/older",
            theme_id="healthcare_monitoring",
            metadata={
                "theme_name": "Поликлиника",
                "owner_suggestion": "Владелец-1",
                "question_date": "31.01.2026",
                "answer_date": "02.02.2026",
                "has_answer": True,
                "source_reference_id": "appeal-671679",
            },
        )
        newer = RequestRecord(
            request_id="case-newer",
            title="Новая жалоба по поликлинике",
            body="Электронная очередь в поликлинике не работает.",
            submitted_at="05.02.2026",
            agency="Минздрав",
            domain="healthcare",
            channel="portal",
            segment="B2C",
            route_type="manual",
            source_url="https://dialog.egov.kz/blogs/all-questions/newer",
            theme_id="healthcare_monitoring",
            metadata={
                "theme_name": "Поликлиника",
                "owner_suggestion": "Владелец-2",
                "question_date": "05.02.2026",
                "answer_date": "09.02.2026",
                "has_answer": True,
                "source_reference_id": "appeal-671656",
            },
        )

        clusters, embedder = cluster_requests([older, newer])
        candidates = build_candidates(clusters, match_services(clusters, load_service_catalog(), embedder))

        self.assertEqual(clusters[0]["owner_suggestion"], "Владелец-2")
        self.assertEqual(candidates[0]["latest_question_date"], "05.02.2026")

    def test_match_services_does_not_mix_b2c_and_b2b_audiences(self) -> None:
        request = RequestRecord(
            request_id="case-b2c",
            title="ЭЦП не работает у гражданина",
            body="Не могу подписать заявление через ЭЦП.",
            submitted_at="2026-02-10",
            agency="МЦРИАП",
            domain="digital",
            channel="portal",
            segment="B2C",
            route_type="manual",
            source_url="https://dialog.egov.kz/blogs/all-questions/case-b2c",
            theme_id="digital_signature_access",
            metadata={
                "theme_name": "Проблемы с ЭЦП",
                "source_reference_id": "appeal-671679",
            },
        )
        clusters, embedder = cluster_requests([request])
        catalog = [
            ServiceCatalogItem(
                service_id="svc-b2c",
                name="Получение электронной цифровой подписи",
                audience="B2C",
                owner="МЦРИАП",
                domain="digital",
                description="ЭЦП для физических лиц.",
                keywords=("эцп", "подпись", "заявление"),
                source_url="https://egov.kz/eds",
                source_trace={"reference_id": "service-digital-eds", "url": "https://egov.kz/eds"},
            ),
            ServiceCatalogItem(
                service_id="svc-b2b",
                name="Казначейское сопровождение обязательств",
                audience="B2B",
                owner="Минфин",
                domain="business",
                description="Процедуры обязательств и договоров.",
                keywords=("эцп", "подпись", "договор"),
                source_url="https://egov.kz/business",
                source_trace={"reference_id": "service-business-procurement", "url": "https://egov.kz/business"},
            ),
        ]

        matches = match_services(clusters, catalog, embedder)

        self.assertEqual([service.service_id for service, _ in matches["digital_signature_access"]], ["svc-b2c"])

    def test_cluster_requests_splits_broad_mortgage_theme_by_intent(self) -> None:
        purchase = RequestRecord(
            request_id="mortgage-purchase",
            title="Прошу помочь с участием в жилищной программе через Отбасы Банк",
            body="Нужно оформить участие в программе и получить жилье через Отбасы Банк.",
            submitted_at="2026-03-28",
            agency="Отбасы Банк",
            domain="social",
            channel="open_dialog",
            segment="B2C",
            route_type="existing",
            source_url="https://dialog.egov.kz/blogs/all-questions/910001",
            theme_id="mortgage_broad",
            metadata={"theme_name": "Ипотека"},
        )
        purchase_follow_up = RequestRecord(
            request_id="mortgage-purchase-follow-up",
            title="Получение ипотечного займа на жилье через Отбасы Банк",
            body="Хочу подать заявку на покупку квартиры по жилищной программе Отбасы Банка.",
            submitted_at="2026-03-27",
            agency="Отбасы Банк",
            domain="social",
            channel="open_dialog",
            segment="B2C",
            route_type="existing",
            source_url="https://dialog.egov.kz/blogs/all-questions/910002",
            theme_id="mortgage_broad",
            metadata={"theme_name": "Ипотека"},
        )
        restructure = RequestRecord(
            request_id="mortgage-restructure",
            title="Прошу реструктуризацию займа в связи с тяжелым финансовым положением",
            body="Не могу вовремя платить ипотечный займ, прошу реструктуризацию и отсрочку платежа.",
            submitted_at="2026-03-26",
            agency="Отбасы Банк",
            domain="social",
            channel="open_dialog",
            segment="B2C",
            route_type="existing",
            source_url="https://dialog.egov.kz/blogs/all-questions/910003",
            theme_id="mortgage_broad",
            metadata={"theme_name": "Ипотека"},
        )
        restructure_follow_up = RequestRecord(
            request_id="mortgage-restructure-follow-up",
            title="Нужна отсрочка по ипотеке из-за просрочки и потери дохода",
            body="Из-за тяжелого финансового положения прошу отсрочку и пересмотр условий ипотечного займа.",
            submitted_at="2026-03-25",
            agency="Отбасы Банк",
            domain="social",
            channel="open_dialog",
            segment="B2C",
            route_type="existing",
            source_url="https://dialog.egov.kz/blogs/all-questions/910004",
            theme_id="mortgage_broad",
            metadata={"theme_name": "Ипотека"},
        )

        clusters, embedder = cluster_requests([purchase, purchase_follow_up, restructure, restructure_follow_up])
        candidates = build_candidates(clusters, match_services(clusters, load_service_catalog(), embedder))

        self.assertEqual(len(clusters), 2)
        self.assertEqual({cluster["coarse_theme_name"] for cluster in clusters}, {"Ипотека"})
        self.assertTrue(any("Реструктуризация" in candidate["future_service_name"] for candidate in candidates))
        self.assertTrue(any("Отбасы Банк" in candidate["future_service_name"] for candidate in candidates))
        for candidate in candidates:
            self.assertNotEqual(candidate["future_service_name"], "Онлайн-услуга: Ипотека")
            self.assertNotEqual(candidate["future_service_name"], "Ипотека")
        purchase_cluster = next(candidate for candidate in candidates if "Реструктуризация" not in candidate["future_service_name"])
        restructure_cluster = next(candidate for candidate in candidates if "Реструктуризация" in candidate["future_service_name"])
        self.assertEqual(
            {request["request_id"] for request in purchase_cluster["representative_requests"]},
            {"mortgage-purchase", "mortgage-purchase-follow-up"},
        )
        self.assertEqual(
            {request["request_id"] for request in restructure_cluster["representative_requests"]},
            {"mortgage-restructure", "mortgage-restructure-follow-up"},
        )

    def test_cluster_requests_groups_live_records_without_theme_id_by_similarity(self) -> None:
        kindergarten_first = RequestRecord(
            request_id="live-1",
            title="Очередь в детский сад не двигается",
            body="Не можем дождаться очереди в детский сад, статус не меняется несколько месяцев.",
            submitted_at="2026-03-28",
            agency="Управление образования",
            domain="education",
            channel="open_dialog",
            segment="B2C",
            route_type="existing",
            source_url="https://dialog.egov.kz/blogs/all-questions/900001",
            theme_id=None,
            metadata={},
        )
        kindergarten_second = RequestRecord(
            request_id="live-2",
            title="Проверка очереди в садик",
            body="Прошу помочь понять, почему очередь в детский сад не продвигается и как проверить статус.",
            submitted_at="2026-03-27",
            agency="Управление образования",
            domain="education",
            channel="open_dialog",
            segment="B2C",
            route_type="existing",
            source_url="https://dialog.egov.kz/blogs/all-questions/900002",
            theme_id=None,
            metadata={},
        )
        digital_issue = RequestRecord(
            request_id="live-3",
            title="ЭЦП не подписывает заявление",
            body="Не получается войти через ЭЦП и подписать электронное заявление.",
            submitted_at="2026-03-26",
            agency="МЦРИАП",
            domain="digital",
            channel="open_dialog",
            segment="B2C",
            route_type="existing",
            source_url="https://dialog.egov.kz/blogs/all-questions/900003",
            theme_id=None,
            metadata={},
        )

        clusters, _embedder = cluster_requests([kindergarten_first, kindergarten_second, digital_issue])

        self.assertEqual(len(clusters), 2)
        self.assertEqual(max(len(cluster["requests"]) for cluster in clusters), 2)
        self.assertTrue(all(cluster["theme_id"] for cluster in clusters))


if __name__ == "__main__":
    unittest.main()
