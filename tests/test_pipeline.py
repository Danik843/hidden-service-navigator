from __future__ import annotations

import json
import unittest

from hidden_service_miner.pipeline import build_top5_csv, run_pipeline, summary_has_calculation_traces


FORBIDDEN_PUBLIC_FIELDS = (
    "proxy_blueprint",
    "legacy_proxy",
    "\"roi\"",
    "employee_hours_saved",
    "citizen_hours_saved",
    "current_manual_cost_per_request",
    "confidence_score",
    "hidden_score",
    "manual_share",
    "service_gap_score",
)


class PipelineTests(unittest.TestCase):
    def test_pipeline_builds_source_backed_public_summary(self) -> None:
        summary = run_pipeline()

        self.assertEqual(summary["mode"], "public_demo")
        self.assertIn("stable_services", summary)
        self.assertIn("fresh_signals", summary)
        self.assertEqual(summary["recommendations"], summary["stable_services"][:5])
        self.assertTrue(summary_has_calculation_traces(summary))
        self.assertGreaterEqual(len(summary["fresh_signals"]), 1)
        self.assertIn("future_service_name", summary["fresh_signals"][0])
        self.assertIn("future_service_description", summary["fresh_signals"][0])
        self.assertIn("source_theme_name", summary["fresh_signals"][0])
        self.assertEqual(summary["ui_recommendations"], summary["recommendations"])

        overview = summary["calculation_traces"]["overview"]
        self.assertIn("accepted_records", overview)
        self.assertIn("answered_records", overview)
        self.assertIn("theme_count", overview)

        serialized = json.dumps(summary, ensure_ascii=False)
        for forbidden in FORBIDDEN_PUBLIC_FIELDS:
            self.assertNotIn(forbidden, serialized)

        for trace in overview.values():
            self.assertGreaterEqual(len(trace["source_inputs"]), 1)
            self.assertTrue(
                any(
                    ref.get("url", "").startswith("https://")
                    for source_input in trace["source_inputs"]
                    for ref in source_input["source_refs"]
                )
            )

        for recommendation in summary["candidates"]:
            self.assertIn("calculation_traces", recommendation)
            self.assertEqual(
                set(recommendation["calculation_traces"]),
                {"volume", "answered_request_count", "distinct_agency_count", "median_response_days", "matched_service_count"},
            )
            self.assertTrue(recommendation["future_service_name"])
            self.assertTrue(recommendation["future_service_description"])
            self.assertTrue(recommendation["source_theme_name"])
            self.assertIn("coarse_theme_name", recommendation)
            self.assertIn("intent_name", recommendation)
            self.assertIn("list_type", recommendation)
            self.assertIn("split_method", recommendation)
            self.assertIn("intent_model_version", recommendation)
            self.assertIn("ai_reason", recommendation)
            self.assertIn("prototype_titles", recommendation)
            self.assertTrue(
                all(
                    (request["source_trace"].get("url") or "").startswith("https://")
                    or bool(request["source_trace"].get("archive_path"))
                    for request in recommendation["representative_requests"]
                )
            )
            self.assertTrue(
                all(
                    (service["source_trace"].get("url") or "").startswith("https://")
                    or bool(service["source_trace"].get("archive_path"))
                    for service in recommendation["matched_services"]
                )
            )
            for trace in recommendation["calculation_traces"].values():
                self.assertGreaterEqual(len(trace["source_inputs"]), 1)
                self.assertTrue(
                    any(
                        ref.get("url", "").startswith("https://")
                        for source_input in trace["source_inputs"]
                        for ref in source_input["source_refs"]
                    )
                )

    def test_top5_csv_contains_only_observable_metrics(self) -> None:
        summary = run_pipeline()
        csv_export = build_top5_csv(summary)

        self.assertIn("median_response_days", csv_export)
        self.assertIn("matched_service_count", csv_export)
        self.assertIn("future_service_name", csv_export)
        self.assertNotIn("roi", csv_export.lower())
        self.assertNotIn("employee_hours_saved", csv_export)


if __name__ == "__main__":
    unittest.main()
