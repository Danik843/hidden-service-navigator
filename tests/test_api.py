from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from hidden_service_miner.api import create_app
from hidden_service_miner.config import AppConfig
from hidden_service_miner.monitoring import run_monitoring_cycle


class ApiTests(unittest.TestCase):
    def _build_config(self, mode: str) -> AppConfig:
        temp_dir = Path(tempfile.mkdtemp())
        return AppConfig(
            mode=mode,
            artifact_dir=temp_dir / "artifacts",
            sqlite_path=temp_dir / "artifacts" / "hidden_service_miner.db",
            database_url=None,
            storage_backend="sqlite",
            api_base_url="http://testserver",
            api_bearer_token="secret-token",
            max_upload_bytes=1024 * 1024,
            public_demo_label="Только демонстрационные данные",
            public_demo_url=None,
            monitoring_input_mode="batch",
            monitoring_window_days=30,
            monitoring_daily_dir=temp_dir / "ingest" / "daily",
            monitoring_run_time="06:00",
            monitoring_api_url=None,
            monitoring_api_token=None,
        )

    def _sample_batch(self) -> bytes:
        return json.dumps(
            [
                {
                    "external_case_id": "CASE-100",
                    "submitted_at": "2026-01-10",
                    "agency_code": "EDU",
                    "agency_name": "Управление образования Астаны",
                    "applicant_type": "individual",
                    "channel": "portal",
                    "theme": "education",
                    "status": "new",
                    "due_at": "2026-01-20",
                    "title": "Перенос очереди в детский сад",
                    "body": "После переезда очередь в садик пропала, пришлось идти в ЦОН.",
                    "has_attachments": False,
                    "attachment_types": [],
                    "source_system": "eOtinish",
                },
                {
                    "external_case_id": "CASE-101",
                    "submitted_at": "2026-01-11",
                    "agency_code": "SOC",
                    "agency_name": "Министерство труда",
                    "applicant_type": "individual",
                    "channel": "portal",
                    "theme": "social",
                    "status": "in_review",
                    "due_at": "2026-01-22",
                    "title": "Опекунство и пособие",
                    "body": "Нужно понять, как оформить опекунство и получить положенное пособие.",
                    "has_attachments": True,
                    "attachment_types": ["pdf"],
                    "source_system": "eOtinish",
                },
            ]
        ).encode("utf-8")

    def test_internal_mode_accepts_batch_and_returns_observable_metrics(self) -> None:
        app = create_app(self._build_config("internal_readonly"))
        client = TestClient(app)

        upload = client.post(
            "/api/v1/intake/eotinish-batch",
            headers={"Authorization": "Bearer secret-token"},
            files={"file": ("batch.json", self._sample_batch(), "application/json")},
            data={"actor": "integration-test"},
        )
        self.assertEqual(upload.status_code, 200)
        payload = upload.json()
        self.assertEqual(payload["job"]["status"], "completed")

        recommendations = client.get("/api/v1/recommendations")
        self.assertEqual(recommendations.status_code, 200)
        self.assertEqual(recommendations.json()["source_list"], "fresh_signals")
        self.assertGreaterEqual(len(recommendations.json()["items"]), 1)
        self.assertIn("future_service_name", recommendations.json()["items"][0])
        self.assertIn("intent_name", recommendations.json()["items"][0])
        self.assertIn("split_method", recommendations.json()["items"][0])
        self.assertIn("ai_reason", recommendations.json()["items"][0])

        fresh_signals = client.get("/api/v1/fresh-signals")
        self.assertEqual(fresh_signals.status_code, 200)
        item = fresh_signals.json()["items"][0]
        self.assertIn("median_response_days", item)
        self.assertIn("matched_service_count", item)
        self.assertNotIn("roi", item)
        self.assertNotIn("employee_hours_saved", item)

        csv_export = client.get("/api/v1/exports/top5.csv")
        self.assertEqual(csv_export.status_code, 200)
        self.assertIn("median_response_days", csv_export.text)
        self.assertNotIn("roi", csv_export.text.lower())

    def test_public_demo_blocks_intake_endpoint(self) -> None:
        app = create_app(self._build_config("public_demo"))
        client = TestClient(app)

        response = client.post(
            "/api/v1/intake/eotinish-batch",
            headers={"Authorization": "Bearer secret-token"},
            files={"file": ("batch.json", self._sample_batch(), "application/json")},
            data={"actor": "integration-test"},
        )

        self.assertEqual(response.status_code, 403)

    def test_monitoring_endpoints_return_latest_report_and_history(self) -> None:
        config = self._build_config("internal_readonly")
        config.monitoring_daily_dir.mkdir(parents=True, exist_ok=True)
        (config.monitoring_daily_dir / "daily.json").write_text(
            json.dumps(
                [
                    {
                        "external_case_id": "CASE-100",
                        "submitted_at": "2026-03-28",
                        "agency_code": "EDU",
                        "agency_name": "Управление образования",
                        "applicant_type": "individual",
                        "channel": "portal",
                        "theme": "education",
                        "status": "new",
                        "title": "Очередь в детский сад",
                        "body": "Очередь в детский сад не продвигается.",
                        "has_attachments": False,
                        "source_system": "eOtinish",
                        "metadata": {"theme_id": "education_kindergarten_access", "theme_name": "Очередь в детский сад"},
                    }
                ]
            ),
            encoding="utf-8",
        )
        summary = run_monitoring_cycle(config=config)
        app = create_app(config)
        client = TestClient(app)

        latest_run = client.get("/api/v1/monitoring/runs/latest")
        self.assertEqual(latest_run.status_code, 200)
        self.assertEqual(latest_run.json()["run"]["job_id"], summary["monitoring"]["run_id"])

        latest_report = client.get("/api/v1/monitoring/reports/latest")
        self.assertEqual(latest_report.status_code, 200)
        self.assertIn("new_services", latest_report.json()["report"])

        history = client.get("/api/v1/monitoring/services/education_kindergarten_access/history")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(len(history.json()["items"]), 1)


if __name__ == "__main__":
    unittest.main()
