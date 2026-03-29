from __future__ import annotations

import unittest

from hidden_service_miner.text import classify_segment, dedupe_requests, normalize_text
from hidden_service_miner.types import RequestRecord


class TextOpsTests(unittest.TestCase):
    def test_normalize_text_strips_punctuation_and_case(self) -> None:
        self.assertEqual(normalize_text("  ЭЦП, онлайн!!!  "), "эцп онлайн")

    def test_classify_segment_detects_business_language(self) -> None:
        self.assertEqual(classify_segment("ИП сменил адрес магазина и лицензию"), "B2B")
        self.assertEqual(classify_segment("Как перевести ребенка в поликлинику"), "B2C")

    def test_dedupe_requests_removes_exact_duplicates(self) -> None:
        request_one = RequestRecord(
            request_id="req-1",
            title="Как получить ЭЦП?",
            body="Нужна электронная подпись онлайн.",
            submitted_at="2025-01-01",
            agency="Gov4C",
            domain="justice",
            channel="dialog.egov.kz",
            segment="B2C",
            route_type="existing",
            source_url="https://example.com/1",
        )
        request_two = RequestRecord(
            request_id="req-2",
            title="Как получить ЭЦП?",
            body="Нужна электронная подпись онлайн.",
            submitted_at="2025-01-02",
            agency="Gov4C",
            domain="justice",
            channel="dialog.egov.kz",
            segment="B2C",
            route_type="existing",
            source_url="https://example.com/2",
        )
        self.assertEqual(len(dedupe_requests([request_one, request_two])), 1)


if __name__ == "__main__":
    unittest.main()
