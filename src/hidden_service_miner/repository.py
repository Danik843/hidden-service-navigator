from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import Column, MetaData, String, Table, Text, create_engine, delete, desc, insert, select
from sqlalchemy.pool import NullPool

from .types import AuditEvent, DailyMonitoringReport, IntegrationJob, MonitoringRun, SanitizedAppealRecord


class SqlArtifactRepository:
    def __init__(self, database_url: str) -> None:
        engine_kwargs: dict[str, Any] = {"future": True}
        if database_url.startswith("sqlite"):
            engine_kwargs["poolclass"] = NullPool
        self.engine = create_engine(database_url, **engine_kwargs)
        self.metadata = MetaData()
        self.jobs = Table(
            "integration_jobs",
            self.metadata,
            Column("job_id", String(64), primary_key=True),
            Column("mode", String(32), nullable=False),
            Column("source_system", String(64), nullable=False),
            Column("actor", String(128), nullable=False),
            Column("status", String(32), nullable=False),
            Column("total_records", String(32), nullable=False),
            Column("accepted_records", String(32), nullable=False),
            Column("rejected_records", String(32), nullable=False),
            Column("redacted_records", String(32), nullable=False),
            Column("deduped_records", String(32), nullable=False),
            Column("artifact_version", String(64), nullable=False),
            Column("input_filename", String(256)),
            Column("error_message", Text),
            Column("created_at", String(64)),
            Column("completed_at", String(64)),
        )
        self.audit_events = Table(
            "audit_events",
            self.metadata,
            Column("event_id", String(64), primary_key=True),
            Column("job_id", String(64), nullable=False),
            Column("event_type", String(64), nullable=False),
            Column("actor", String(128), nullable=False),
            Column("payload_json", Text, nullable=False),
            Column("created_at", String(64), nullable=False),
        )
        self.summaries = Table(
            "artifact_summaries",
            self.metadata,
            Column("job_id", String(64), primary_key=True),
            Column("created_at", String(64), nullable=False),
            Column("summary_json", Text, nullable=False),
        )
        self.monitoring_records = Table(
            "monitoring_records",
            self.metadata,
            Column("request_id", String(64), primary_key=True),
            Column("submitted_date", String(16), nullable=False),
            Column("first_seen_at", String(64), nullable=False),
            Column("record_json", Text, nullable=False),
        )
        self.monitoring_runs = Table(
            "monitoring_runs",
            self.metadata,
            Column("run_id", String(64), primary_key=True),
            Column("job_id", String(64), nullable=False),
            Column("run_date", String(16), nullable=False),
            Column("window_start", String(16), nullable=False),
            Column("window_end", String(16), nullable=False),
            Column("input_mode", String(32), nullable=False),
            Column("source_count", String(32), nullable=False),
            Column("new_record_count", String(32), nullable=False),
            Column("window_record_count", String(32), nullable=False),
            Column("status", String(32), nullable=False),
            Column("created_at", String(64), nullable=False),
            Column("completed_at", String(64)),
        )
        self.monitoring_reports = Table(
            "monitoring_reports",
            self.metadata,
            Column("run_id", String(64), primary_key=True),
            Column("run_date", String(16), nullable=False),
            Column("created_at", String(64), nullable=False),
            Column("report_json", Text, nullable=False),
        )

    def init_schema(self) -> None:
        if self.engine.url.get_backend_name() == "sqlite" and self.engine.url.database:
            Path(self.engine.url.database).parent.mkdir(parents=True, exist_ok=True)
        self.metadata.create_all(self.engine)

    def dispose(self) -> None:
        self.engine.dispose()

    def ping(self) -> bool:
        with self.engine.connect() as connection:
            connection.execute(select(self.jobs.c.job_id).limit(1))
        return True

    def save_job_bundle(self, job: IntegrationJob, summary: dict[str, Any], audit_events: list[AuditEvent]) -> None:
        self.init_schema()
        with self.engine.begin() as connection:
            connection.execute(delete(self.audit_events).where(self.audit_events.c.job_id == job.job_id))
            connection.execute(delete(self.summaries).where(self.summaries.c.job_id == job.job_id))
            connection.execute(delete(self.jobs).where(self.jobs.c.job_id == job.job_id))
            connection.execute(insert(self.jobs).values(**job.to_dict()))
            if audit_events:
                connection.execute(
                    insert(self.audit_events),
                    [
                        {
                            "event_id": event.event_id,
                            "job_id": event.job_id,
                            "event_type": event.event_type,
                            "actor": event.actor,
                            "payload_json": json.dumps(event.payload, ensure_ascii=False),
                            "created_at": event.created_at,
                        }
                        for event in audit_events
                    ],
                )
            connection.execute(
                insert(self.summaries).values(
                    job_id=job.job_id,
                    created_at=job.completed_at or job.created_at or "",
                    summary_json=json.dumps(summary, ensure_ascii=False),
                )
            )

    def get_job(self, job_id: str) -> IntegrationJob | None:
        self.init_schema()
        with self.engine.connect() as connection:
            row = connection.execute(
                select(self.jobs).where(self.jobs.c.job_id == job_id)
            ).mappings().first()
        return IntegrationJob.from_dict(dict(row)) if row else None

    def list_audit_events(self, job_id: str) -> list[AuditEvent]:
        self.init_schema()
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(self.audit_events).where(self.audit_events.c.job_id == job_id)
            ).mappings().all()
        return [
            AuditEvent(
                event_id=str(row["event_id"]),
                job_id=str(row["job_id"]),
                event_type=str(row["event_type"]),
                actor=str(row["actor"]),
                payload=json.loads(str(row["payload_json"])),
                created_at=str(row["created_at"]),
            )
            for row in rows
        ]

    def get_summary(self, job_id: str) -> dict[str, Any] | None:
        self.init_schema()
        with self.engine.connect() as connection:
            row = connection.execute(
                select(self.summaries).where(self.summaries.c.job_id == job_id)
            ).mappings().first()
        return json.loads(str(row["summary_json"])) if row else None

    def get_latest_summary(self) -> dict[str, Any] | None:
        self.init_schema()
        with self.engine.connect() as connection:
            row = connection.execute(
                select(self.summaries).order_by(desc(self.summaries.c.created_at)).limit(1)
            ).mappings().first()
        return json.loads(str(row["summary_json"])) if row else None

    def get_latest_job(self) -> IntegrationJob | None:
        self.init_schema()
        with self.engine.connect() as connection:
            row = connection.execute(
                select(self.jobs).order_by(desc(self.jobs.c.completed_at), desc(self.jobs.c.created_at)).limit(1)
            ).mappings().first()
        return IntegrationJob.from_dict(dict(row)) if row else None

    def save_monitoring_records(self, records: list[SanitizedAppealRecord], *, seen_at: str) -> int:
        self.init_schema()
        new_records = 0
        unique_records = {record.request_id: record for record in records}
        with self.engine.begin() as connection:
            existing_ids = {
                row["request_id"]
                for row in connection.execute(
                    select(self.monitoring_records.c.request_id).where(
                        self.monitoring_records.c.request_id.in_(list(unique_records))
                    )
                ).mappings().all()
            } if unique_records else set()
            payloads = []
            for record in unique_records.values():
                if record.request_id in existing_ids:
                    continue
                payloads.append(
                    {
                        "request_id": record.request_id,
                        "submitted_date": str(record.metadata.get("normalized_submitted_date") or record.submitted_at),
                        "first_seen_at": seen_at,
                        "record_json": json.dumps(record.to_dict(), ensure_ascii=False),
                    }
                )
            if payloads:
                connection.execute(insert(self.monitoring_records), payloads)
                new_records = len(payloads)
        return new_records

    def list_monitoring_records(self, window_start: str, window_end: str) -> list[SanitizedAppealRecord]:
        self.init_schema()
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(self.monitoring_records).where(
                    self.monitoring_records.c.submitted_date >= window_start,
                    self.monitoring_records.c.submitted_date <= window_end,
                ).order_by(self.monitoring_records.c.submitted_date)
            ).mappings().all()
        return [SanitizedAppealRecord(**json.loads(str(row["record_json"]))) for row in rows]

    def list_latest_monitoring_records(self, limit: int) -> list[SanitizedAppealRecord]:
        self.init_schema()
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(self.monitoring_records)
                .order_by(desc(self.monitoring_records.c.submitted_date), desc(self.monitoring_records.c.first_seen_at))
                .limit(limit)
            ).mappings().all()
        return [SanitizedAppealRecord(**json.loads(str(row["record_json"]))) for row in rows]

    def save_monitoring_run(self, run: MonitoringRun, report: DailyMonitoringReport) -> None:
        self.init_schema()
        with self.engine.begin() as connection:
            connection.execute(delete(self.monitoring_reports).where(self.monitoring_reports.c.run_id == run.run_id))
            connection.execute(delete(self.monitoring_runs).where(self.monitoring_runs.c.run_id == run.run_id))
            connection.execute(insert(self.monitoring_runs).values(**run.to_dict()))
            connection.execute(
                insert(self.monitoring_reports).values(
                    run_id=report.run_id,
                    run_date=report.run_date,
                    created_at=report.created_at or run.completed_at or run.created_at,
                    report_json=json.dumps(report.to_dict(), ensure_ascii=False),
                )
            )

    def get_monitoring_run(self, run_id: str) -> MonitoringRun | None:
        self.init_schema()
        with self.engine.connect() as connection:
            row = connection.execute(
                select(self.monitoring_runs).where(self.monitoring_runs.c.run_id == run_id)
            ).mappings().first()
        return MonitoringRun.from_dict(dict(row)) if row else None

    def get_latest_monitoring_run(self) -> MonitoringRun | None:
        self.init_schema()
        with self.engine.connect() as connection:
            row = connection.execute(
                select(self.monitoring_runs).order_by(desc(self.monitoring_runs.c.run_date), desc(self.monitoring_runs.c.created_at)).limit(1)
            ).mappings().first()
        return MonitoringRun.from_dict(dict(row)) if row else None

    def get_monitoring_report(self, run_date: str) -> DailyMonitoringReport | None:
        self.init_schema()
        with self.engine.connect() as connection:
            row = connection.execute(
                select(self.monitoring_reports).where(self.monitoring_reports.c.run_date == run_date)
            ).mappings().first()
        return DailyMonitoringReport.from_dict(json.loads(str(row["report_json"]))) if row else None

    def get_latest_monitoring_report(self) -> DailyMonitoringReport | None:
        self.init_schema()
        with self.engine.connect() as connection:
            row = connection.execute(
                select(self.monitoring_reports).order_by(desc(self.monitoring_reports.c.run_date), desc(self.monitoring_reports.c.created_at)).limit(1)
            ).mappings().first()
        return DailyMonitoringReport.from_dict(json.loads(str(row["report_json"]))) if row else None

    def get_previous_monitoring_report(self, run_date: str) -> DailyMonitoringReport | None:
        self.init_schema()
        with self.engine.connect() as connection:
            row = connection.execute(
                select(self.monitoring_reports)
                .where(self.monitoring_reports.c.run_date < run_date)
                .order_by(desc(self.monitoring_reports.c.run_date), desc(self.monitoring_reports.c.created_at))
                .limit(1)
            ).mappings().first()
        return DailyMonitoringReport.from_dict(json.loads(str(row["report_json"]))) if row else None

    def list_service_history(self, candidate_id: str) -> list[dict[str, Any]]:
        self.init_schema()
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(self.monitoring_reports).order_by(self.monitoring_reports.c.run_date)
            ).mappings().all()
        history_by_run: dict[tuple[str, str], dict[str, Any]] = {}
        for row in rows:
            report = DailyMonitoringReport.from_dict(json.loads(str(row["report_json"])))
            collections = [
                *report.services,
                *report.new_services,
                *report.changed_services,
                *report.resolved_or_faded,
            ]
            for item in collections:
                if str(item.get("candidate_id")) == candidate_id:
                    history_by_run[(report.run_date, candidate_id)] = item
        return list(history_by_run.values())
