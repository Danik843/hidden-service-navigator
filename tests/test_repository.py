from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hidden_service_miner.repository import SqlArtifactRepository
from hidden_service_miner.types import AuditEvent, DailyMonitoringReport, IntegrationJob, MonitoringRun


class RepositoryTests(unittest.TestCase):
    def test_sqlalchemy_repository_round_trips_summary_job_and_audit_event(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "state.db"
            repository = SqlArtifactRepository(f"sqlite+pysqlite:///{db_path.as_posix()}")
            repository.init_schema()

            summary = {"project": {"name": "Hidden Service Miner"}, "recommendations": []}
            job = IntegrationJob(
                job_id="job-1",
                mode="internal_readonly",
                source_system="eotinish",
                actor="tester",
                status="completed",
                total_records=3,
                accepted_records=2,
                rejected_records=1,
                redacted_records=1,
                deduped_records=2,
                artifact_version="summary-1",
                created_at="2026-03-27T10:00:00Z",
                completed_at="2026-03-27T10:01:00Z",
            )
            event = AuditEvent(
                event_id="event-1",
                job_id="job-1",
                event_type="batch_ingested",
                actor="tester",
                payload={"accepted_count": 2},
                created_at="2026-03-27T10:00:30Z",
            )

            repository.save_job_bundle(job, summary, [event])

            self.assertEqual(repository.get_latest_summary(), summary)
            loaded_job = repository.get_job("job-1")
            self.assertIsNotNone(loaded_job)
            self.assertEqual(loaded_job.accepted_count, 2)
            self.assertEqual(len(repository.list_audit_events(job_id="job-1")), 1)
            repository.dispose()

    def test_repository_round_trips_monitoring_run_and_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "state.db"
            repository = SqlArtifactRepository(f"sqlite+pysqlite:///{db_path.as_posix()}")
            repository.init_schema()

            run = MonitoringRun(
                run_id="run-1",
                job_id="job-1",
                run_date="2026-03-28",
                window_start="2026-02-27",
                window_end="2026-03-28",
                input_mode="both",
                source_count=2,
                new_record_count=3,
                window_record_count=10,
                status="completed",
                created_at="2026-03-28T06:00:00Z",
                completed_at="2026-03-28T06:01:00Z",
            )
            report = DailyMonitoringReport(
                run_id="run-1",
                run_date="2026-03-28",
                window_start="2026-02-27",
                window_end="2026-03-28",
                new_record_count=3,
                window_record_count=10,
                new_services=({"candidate_id": "svc-1"},),
                changed_services=tuple(),
                resolved_or_faded=tuple(),
                created_at="2026-03-28T06:01:00Z",
            )

            repository.save_monitoring_run(run, report)

            self.assertEqual(repository.get_latest_monitoring_run().run_id, "run-1")
            self.assertEqual(repository.get_monitoring_report("2026-03-28").run_id, "run-1")
            self.assertEqual(len(repository.list_service_history("svc-1")), 1)
            repository.dispose()


if __name__ == "__main__":
    unittest.main()
