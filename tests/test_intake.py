from __future__ import annotations

import json
import unittest

from hidden_service_miner.intake import parse_batch_bytes, sanitize_records
from hidden_service_miner.types import AppealIngestRecord


class IntakeTests(unittest.TestCase):
    def test_parse_json_batch_normalizes_fields(self) -> None:
        payload = json.dumps(
            [
                {
                    "external_case_id": "CASE-001",
                    "submitted_at": "2026-01-10",
                    "agency_code": "MGOV",
                    "agency_name": "Министерство цифрового развития",
                    "applicant_type": "organization",
                    "channel": "portal",
                    "theme": "digital",
                    "status": "in review",
                    "due_at": "2026-01-20",
                    "title": "Изменение адреса бизнеса",
                    "body": "Нужно обновить адрес для ИП и лицензии",
                    "has_attachments": True,
                    "attachment_types": ["pdf"],
                    "source_system": "eOtinish",
                    "source_url": "https://eotinish.example/cases/CASE-001",
                    "source_locator": "eOtinish > CASE-001",
                }
            ]
        ).encode("utf-8")

        records = parse_batch_bytes(payload, "batch.json")

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].channel, "portal")
        self.assertEqual(records[0].status, "in_review")
        self.assertEqual(records[0].applicant_type, "B2B")
        self.assertEqual(records[0].attachment_count, 1)
        self.assertEqual(records[0].metadata["source_url"], "https://eotinish.example/cases/CASE-001")
        self.assertEqual(records[0].metadata["source_locator"], "eOtinish > CASE-001")

    def test_sanitize_records_redacts_pii_and_hashes_case_ids(self) -> None:
        records = [
            AppealIngestRecord(
                external_case_id="CASE-PII-001",
                submitted_at="2026-01-10",
                agency_code="AKM",
                agency_name="Акимат Алматы",
                applicant_type="B2C",
                channel="portal",
                theme="social",
                status="new",
                due_at=None,
                title="Меня зовут Айжан Ермекова, пособие не видно",
                body=(
                    "Мой ИИН 123456789012, телефон +7 701 777 77 77, "
                    "почта aijan@example.com, адрес ул. Абая 10, кв 12."
                ),
                has_attachments=False,
                attachment_count=0,
                attachment_types=tuple(),
                source_system="eOtinish",
            )
        ]

        sanitized = sanitize_records(records, actor="unit-test")

        self.assertEqual(len(sanitized.accepted_records), 1)
        record = sanitized.accepted_records[0]
        self.assertNotEqual(record.case_hash, "CASE-PII-001")
        self.assertIn("email", record.redaction_flags)
        self.assertIn("phone", record.redaction_flags)
        self.assertIn("id_number", record.redaction_flags)
        self.assertIn("[EMAIL_REDACTED]", record.body)
        self.assertIn("[PHONE_REDACTED]", record.body)
        self.assertNotIn("123456789012", record.body)
        self.assertNotIn("Айжан Ермекова", record.title)
        self.assertTrue(record.source_url.startswith("eotinish://"))

    def test_sanitize_records_keeps_process_step_metadata_for_costing(self) -> None:
        records = [
            AppealIngestRecord(
                external_case_id="CASE-PROCESS-001",
                submitted_at="2026-01-10",
                agency_code="SOC",
                agency_name="Министерство труда",
                applicant_type="B2C",
                channel="portal",
                theme="social",
                status="in_review",
                due_at=None,
                title="Дозагрузка документов по пособию",
                body="По заявке попросили донести документы и повторно проверить кейс.",
                has_attachments=True,
                attachment_count=1,
                attachment_types=("pdf",),
                source_system="eOtinish",
                metadata={
                    "process_steps": [
                        {
                            "step_id": "registration",
                            "step_name": "Регистрация обращения",
                            "role": "Оператор первой линии",
                            "manual_minutes": 6,
                            "digital_minutes": 2,
                            "cost_per_hour": 3600,
                        }
                    ]
                },
            )
        ]

        sanitized = sanitize_records(records, actor="unit-test")

        self.assertEqual(len(sanitized.accepted_records), 1)
        record = sanitized.accepted_records[0]
        self.assertIn("process_steps", record.metadata)
        self.assertEqual(record.metadata["process_steps"][0]["step_id"], "registration")
        self.assertEqual(record.metadata["process_steps"][0]["manual_minutes"], 6)

    def test_sanitize_records_preserves_real_source_trace(self) -> None:
        records = [
            AppealIngestRecord(
                external_case_id="CASE-TRACE-001",
                submitted_at="2026-01-10",
                agency_code="EDU",
                agency_name="Управление образования Астаны",
                applicant_type="B2C",
                channel="portal",
                theme="education",
                status="registered",
                due_at="2026-01-20",
                title="Перенос очереди в детский сад",
                body="После переезда очередь пропала.",
                has_attachments=False,
                attachment_count=0,
                attachment_types=tuple(),
                source_system="eOtinish",
                metadata={
                    "source_url": "https://eotinish.example/cases/CASE-TRACE-001",
                    "source_locator": "eOtinish > Обращения > CASE-TRACE-001",
                },
            )
        ]

        sanitized = sanitize_records(records, actor="unit-test")

        record = sanitized.accepted_records[0]
        self.assertTrue(record.source_url.startswith("eotinish://"))
        self.assertEqual(record.metadata["source_locator"], f"eOtinish > {record.external_case_hash}")
        self.assertFalse(record.metadata["has_direct_source_link"])

    def test_sanitize_records_preserves_public_source_link_for_whitelisted_domains(self) -> None:
        records = [
            AppealIngestRecord(
                external_case_id="CASE-PUBLIC-001",
                submitted_at="2026-01-10",
                agency_code="GOV4C",
                agency_name="Gov4C",
                applicant_type="B2C",
                channel="portal",
                theme="justice",
                status="resolved",
                due_at=None,
                title="Как получить ЭЦП",
                body="Нужна ссылка на публичный источник.",
                has_attachments=False,
                attachment_count=0,
                attachment_types=tuple(),
                source_system="seed_demo",
                metadata={
                    "source_url": "https://dialog.egov.kz/blogs/all-questions/case-1",
                    "source_locator": "dialog.egov.kz > case-1",
                },
            )
        ]

        sanitized = sanitize_records(records, actor="unit-test")

        record = sanitized.accepted_records[0]
        self.assertEqual(record.source_url, "https://dialog.egov.kz/blogs/all-questions/case-1")
        self.assertEqual(record.metadata["source_locator"], "dialog.egov.kz > case-1")
        self.assertTrue(record.metadata["has_direct_source_link"])

    def test_sanitize_records_keeps_digital_domain_out_of_business(self) -> None:
        records = [
            AppealIngestRecord(
                external_case_id="CASE-DIGITAL-001",
                submitted_at="2026-01-10",
                agency_code="MDDIAI",
                agency_name="Министерство цифрового развития",
                applicant_type="B2C",
                channel="portal",
                theme="digital",
                status="new",
                due_at=None,
                title="Проблема с ЭЦП",
                body="Не получается войти в госуслуги и подписать заявление.",
                has_attachments=False,
                attachment_count=0,
                attachment_types=tuple(),
                source_system="eOtinish",
            )
        ]

        sanitized = sanitize_records(records, actor="unit-test")

        self.assertEqual(sanitized.accepted_records[0].domain, "digital")


if __name__ == "__main__":
    unittest.main()
