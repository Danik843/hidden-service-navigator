from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from hidden_service_miner.config import AppConfig
from hidden_service_miner.monitoring import run_monitoring_cycle


class MonitoringTests(unittest.TestCase):
    def _build_config(self, temp_dir: Path, *, input_mode: str = "batch", api_url: str | None = None) -> AppConfig:
        return AppConfig(
            mode="internal_readonly",
            artifact_dir=temp_dir / "artifacts",
            sqlite_path=temp_dir / "artifacts" / "hidden_service_miner.db",
            database_url=None,
            storage_backend="sqlite",
            api_base_url="http://testserver",
            api_bearer_token="secret-token",
            max_upload_bytes=1024 * 1024,
            public_demo_label="Только демонстрационные данные",
            public_demo_url=None,
            monitoring_input_mode=input_mode,
            monitoring_window_days=30,
            monitoring_daily_dir=temp_dir / "ingest" / "daily",
            monitoring_run_time="06:00",
            monitoring_api_url=api_url,
            monitoring_api_token="monitoring-token",
        )

    def _write_batch(self, path: Path, records: list[dict[str, object]]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_batch_monitoring_builds_daily_report_and_flags_new_and_changed_services(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir_name:
            temp_dir = Path(temp_dir_name)
            config = self._build_config(temp_dir)
            self._write_batch(
                config.monitoring_daily_dir / "2026-03-27.json",
                [
                    {
                        "external_case_id": "EDU-001",
                        "submitted_at": "2026-03-27",
                        "agency_code": "EDU",
                        "agency_name": "Управление образования",
                        "applicant_type": "individual",
                        "channel": "portal",
                        "theme": "education",
                        "status": "new",
                        "title": "Очередь в детский сад не движется",
                        "body": "Ребенок не продвигается в очереди в детский сад.",
                        "has_attachments": False,
                        "source_system": "eOtinish",
                        "metadata": {"theme_id": "education_kindergarten_access", "theme_name": "Очередь в детский сад"},
                    },
                    {
                        "external_case_id": "EDU-002",
                        "submitted_at": "2026-03-27",
                        "agency_code": "EDU",
                        "agency_name": "Управление образования",
                        "applicant_type": "individual",
                        "channel": "portal",
                        "theme": "education",
                        "status": "new",
                        "title": "Проверка позиции в очереди в детский сад",
                        "body": "Нужно проверить, почему очередь в детский сад не меняется.",
                        "has_attachments": False,
                        "source_system": "eOtinish",
                        "metadata": {"theme_id": "education_kindergarten_access", "theme_name": "Очередь в детский сад"},
                    },
                ],
            )

            first_summary = run_monitoring_cycle(config=config, run_date=date(2026, 3, 27))

            self.assertEqual(first_summary["monitoring"]["run_date"], "2026-03-27")
            self.assertEqual(first_summary["monitoring"]["new_service_count"], 1)
            self.assertEqual(first_summary["fresh_signals"][0]["change_status"], "новая")
            self.assertTrue((config.artifact_dir / "daily-report-2026-03-27.json").exists())
            self.assertTrue((config.artifact_dir / "daily-report-2026-03-27.csv").exists())

            self._write_batch(
                config.monitoring_daily_dir / "2026-03-28.json",
                [
                    {
                        "external_case_id": "EDU-003",
                        "submitted_at": "2026-03-28",
                        "agency_code": "EDU",
                        "agency_name": "Управление образования",
                        "applicant_type": "individual",
                        "channel": "portal",
                        "theme": "education",
                        "status": "new",
                        "title": "Статус очереди в детский сад",
                        "body": "Нужно понять, почему не меняется статус очереди.",
                        "has_attachments": False,
                        "source_system": "eOtinish",
                        "metadata": {"theme_id": "education_kindergarten_access", "theme_name": "Очередь в детский сад"},
                    },
                    {
                        "external_case_id": "DIG-001",
                        "submitted_at": "2026-03-28",
                        "agency_code": "DIG",
                        "agency_name": "МЦРИАП",
                        "applicant_type": "individual",
                        "channel": "portal",
                        "theme": "digital",
                        "status": "new",
                        "title": "Не работает ЭЦП",
                        "body": "Не могу зайти и подписать заявление через ЭЦП.",
                        "has_attachments": False,
                        "source_system": "eOtinish",
                        "metadata": {"theme_id": "digital_service_access", "theme_name": "Проблемы с ЭЦП"},
                    },
                ],
            )

            second_summary = run_monitoring_cycle(config=config, run_date=date(2026, 3, 28))

            self.assertEqual(second_summary["monitoring"]["run_date"], "2026-03-28")
            self.assertEqual(second_summary["monitoring"]["new_service_count"], 1)
            self.assertEqual(second_summary["monitoring"]["changed_service_count"], 1)
            written_summary = json.loads((config.artifact_dir / "analysis.json").read_text(encoding="utf-8"))
            self.assertEqual(written_summary["monitoring"]["run_date"], "2026-03-28")
            self.assertEqual(written_summary["monitoring"]["new_service_count"], 1)
            self.assertEqual(written_summary["monitoring"]["changed_service_count"], 1)
            status_lookup = {item["candidate_id"]: item["change_status"] for item in second_summary["candidates"]}
            self.assertEqual(status_lookup["digital_service_access"], "новая")
            self.assertEqual(status_lookup["education_kindergarten_access"], "усилилась")

    def test_first_bootstrap_run_analyzes_full_start_batch_even_if_dates_are_older_than_window(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir_name:
            temp_dir = Path(temp_dir_name)
            config = self._build_config(temp_dir, input_mode="batch")
            self._write_batch(
                config.monitoring_daily_dir / "bootstrap.json",
                [
                    {
                        "external_case_id": "DIG-OLD-001",
                        "submitted_at": "2026-01-10",
                        "agency_code": "DIG",
                        "agency_name": "МЦРИАП",
                        "applicant_type": "individual",
                        "channel": "portal",
                        "theme": "digital",
                        "status": "new",
                        "title": "Не работает ЭЦП",
                        "body": "Не могу подписать заявление через ЭЦП.",
                        "has_attachments": False,
                        "source_system": "dialog.egov.kz",
                        "metadata": {"theme_id": "digital_service_access", "theme_name": "Проблемы с ЭЦП"},
                    },
                    {
                        "external_case_id": "DIG-OLD-002",
                        "submitted_at": "2026-01-11",
                        "agency_code": "DIG",
                        "agency_name": "МЦРИАП",
                        "applicant_type": "individual",
                        "channel": "portal",
                        "theme": "digital",
                        "status": "new",
                        "title": "Ошибка подписи через ЭЦП",
                        "body": "При подаче заявления электронная подпись не срабатывает.",
                        "has_attachments": False,
                        "source_system": "dialog.egov.kz",
                        "metadata": {"theme_id": "digital_service_access", "theme_name": "Проблемы с ЭЦП"},
                    },
                    {
                        "external_case_id": "DIG-OLD-003",
                        "submitted_at": "2026-01-12",
                        "agency_code": "DIG",
                        "agency_name": "МЦРИАП",
                        "applicant_type": "individual",
                        "channel": "portal",
                        "theme": "digital",
                        "status": "new",
                        "title": "Невозможно войти с ЭЦП",
                        "body": "Система не принимает ЭЦП при входе.",
                        "has_attachments": False,
                        "source_system": "dialog.egov.kz",
                        "metadata": {"theme_id": "digital_service_access", "theme_name": "Проблемы с ЭЦП"},
                    },
                ],
            )

            summary = run_monitoring_cycle(config=config, run_date=date(2026, 3, 28))

            self.assertEqual(summary["monitoring"]["analysis_scope"], "bootstrap_batch")
            self.assertEqual(summary["monitoring"]["analysis_record_count"], 3)
            self.assertEqual(summary["monitoring"]["window_record_count"], 0)
            self.assertEqual(summary["fresh_signals"][0]["candidate_id"], "digital_service_access")
            self.assertEqual(summary["fresh_signals"][0]["volume"], 3)

    def test_combined_monitoring_deduplicates_batch_and_api_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir_name:
            temp_dir = Path(temp_dir_name)
            config = self._build_config(temp_dir, input_mode="both", api_url="https://monitoring.example/api")
            self._write_batch(
                config.monitoring_daily_dir / "2026-03-28.json",
                [
                    {
                        "external_case_id": "SHARED-001",
                        "submitted_at": "2026-03-28",
                        "agency_code": "DIG",
                        "agency_name": "МЦРИАП",
                        "applicant_type": "individual",
                        "channel": "portal",
                        "theme": "digital",
                        "status": "new",
                        "title": "Не работает ЭЦП",
                        "body": "Не могу подписать заявление.",
                        "has_attachments": False,
                        "source_system": "eOtinish",
                    }
                ],
            )

            class FakeResponse:
                def raise_for_status(self) -> None:
                    return None

                def json(self) -> list[dict[str, object]]:
                    return [
                        {
                            "external_case_id": "SHARED-001",
                            "submitted_at": "2026-03-28",
                            "agency_code": "DIG",
                            "agency_name": "МЦРИАП",
                            "applicant_type": "individual",
                            "channel": "portal",
                            "theme": "digital",
                            "status": "new",
                            "title": "Не работает ЭЦП",
                            "body": "Не могу подписать заявление.",
                            "has_attachments": False,
                            "source_system": "eOtinish",
                        }
                    ]

            with patch("hidden_service_miner.monitoring.requests.get", return_value=FakeResponse()):
                summary = run_monitoring_cycle(config=config, run_date=date(2026, 3, 28))

            self.assertEqual(summary["monitoring"]["new_record_count"], 1)
            self.assertEqual(summary["monitoring"]["input_source_count"], 2)

    def test_empty_day_still_builds_monitoring_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir_name:
            temp_dir = Path(temp_dir_name)
            config = self._build_config(temp_dir, input_mode="batch")

            summary = run_monitoring_cycle(config=config, run_date=date(2026, 3, 28))

            self.assertEqual(summary["monitoring"]["status"], "completed_no_new_records")
            self.assertEqual(summary["monitoring"]["new_service_count"], 0)
            self.assertEqual(summary["recommendations"], [])
            self.assertTrue((config.artifact_dir / "analysis.json").exists())
            self.assertTrue((config.artifact_dir / "daily-report-2026-03-28.json").exists())

    def test_monitoring_separates_stable_service_from_fresh_signal_inside_broad_mortgage_theme(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir_name:
            temp_dir = Path(temp_dir_name)
            config = self._build_config(temp_dir, input_mode="batch")
            records: list[dict[str, object]] = []
            for index in range(52):
                records.append(
                    {
                        "external_case_id": f"MORT-PUR-{index}",
                        "submitted_at": f"2026-03-{(index % 20) + 1:02d}",
                        "agency_code": "OTBASY",
                        "agency_name": "Отбасы Банк",
                        "applicant_type": "individual",
                        "channel": "portal",
                        "theme": "social",
                        "status": "new",
                        "title": f"Участие в жилищной программе через Отбасы Банк {index}",
                        "body": "Хочу подать заявку на участие в жилищной программе и купить жилье через Отбасы Банк.",
                        "has_attachments": False,
                        "source_system": "dialog.egov.kz",
                        "metadata": {"theme_id": "mortgage_broad", "theme_name": "Ипотека"},
                    }
                )
            for index in range(3):
                records.append(
                    {
                        "external_case_id": f"MORT-RES-{index}",
                        "submitted_at": f"2026-03-{25 + index:02d}",
                        "agency_code": "OTBASY",
                        "agency_name": "Отбасы Банк",
                        "applicant_type": "individual",
                        "channel": "portal",
                        "theme": "social",
                        "status": "new",
                        "title": f"Реструктуризация ипотечного займа {index}",
                        "body": "Прошу реструктуризацию ипотечного займа и отсрочку из-за тяжелого финансового положения.",
                        "has_attachments": False,
                        "source_system": "dialog.egov.kz",
                        "metadata": {"theme_id": "mortgage_broad", "theme_name": "Ипотека"},
                    }
                )
            self._write_batch(config.monitoring_daily_dir / "2026-03-28.json", records)

            summary = run_monitoring_cycle(config=config, run_date=date(2026, 3, 28))

            stable_names = {item["future_service_name"] for item in summary["stable_services"]}
            fresh_names = {item["future_service_name"] for item in summary["fresh_signals"]}

            self.assertGreaterEqual(summary["monitoring"]["stable_service_count"], 1)
            self.assertGreaterEqual(summary["monitoring"]["fresh_signal_count"], 1)
            self.assertTrue(any("Отбасы Банк" in name for name in stable_names))
            self.assertTrue(any("Реструктуризация" in name for name in fresh_names))
            self.assertEqual(
                [item["candidate_id"] for item in summary["recommendations"]],
                [item["candidate_id"] for item in summary["stable_services"][:5]],
            )


if __name__ == "__main__":
    unittest.main()
