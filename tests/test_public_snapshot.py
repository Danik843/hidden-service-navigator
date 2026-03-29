from __future__ import annotations

import unittest
from pathlib import Path

from hidden_service_miner.seed_data import load_public_sources_manifest, load_seed_requests, load_service_catalog


class PublicSnapshotTests(unittest.TestCase):
    def test_public_snapshot_records_have_manifest_entries_and_archives(self) -> None:
        manifest = load_public_sources_manifest()
        requests = load_seed_requests()

        self.assertGreaterEqual(len(requests), 10)
        for request in requests:
            source_reference_id = request.metadata.get("source_reference_id")
            self.assertIsNotNone(source_reference_id)
            self.assertIn(source_reference_id, manifest)
            reference = manifest[source_reference_id]
            self.assertTrue((reference.url or "").startswith("https://"))
            self.assertTrue(reference.archive_path)
            self.assertTrue(Path(reference.archive_path).exists())

    def test_service_catalog_sources_are_in_manifest(self) -> None:
        manifest = load_public_sources_manifest()
        catalog = load_service_catalog()

        self.assertGreaterEqual(len(catalog), 5)
        for service in catalog:
            source_reference_id = service.source_trace.get("reference_id")
            self.assertIsNotNone(source_reference_id)
            self.assertIn(source_reference_id, manifest)
            self.assertTrue((service.source_url or "").startswith("https://"))


if __name__ == "__main__":
    unittest.main()
