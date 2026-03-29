from __future__ import annotations

import csv
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from pathlib import Path
from typing import Any

import requests

from .config import AppConfig, load_config
from .dates import normalize_date_string
from .intake import parse_batch_bytes, sanitize_records
from .pipeline import build_summary, build_top5_csv
from .repository import SqlArtifactRepository
from .types import DailyInputSource, DailyMonitoringReport, DailyServiceSignal, IntegrationJob, MonitoringRun, SanitizedAppealRecord


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _run_date(value: date | None) -> date:
    return value or datetime.now(UTC).date()


def _extract_payload_items(payload: object) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [dict(item) for item in payload]
    if isinstance(payload, dict):
        records = payload.get("records") or payload.get("items") or []
        return [dict(item) for item in records]
    raise ValueError("Источник мониторинга должен вернуть список или объект с records/items.")


def _collect_batch_records(config: AppConfig, run_date_value: date) -> tuple[list[Any], list[DailyInputSource]]:
    daily_dir = config.monitoring_daily_dir
    if not daily_dir.exists():
        return [], []
    records = []
    sources: list[DailyInputSource] = []
    for path in sorted(daily_dir.glob("*")):
        if path.suffix.lower() not in {".json", ".csv"}:
            continue
        parsed_records = parse_batch_bytes(path.read_bytes(), path.name)
        records.extend(parsed_records)
        sources.append(
            DailyInputSource(
                source_type="batch",
                source_id=path.name,
                location=str(path),
                record_count=len(parsed_records),
                collected_for_date=run_date_value.isoformat(),
            )
        )
    return records, sources


def _collect_api_records(config: AppConfig, run_date_value: date) -> tuple[list[Any], list[DailyInputSource]]:
    if not config.monitoring_api_url:
        return [], []
    headers = {}
    if config.monitoring_api_token:
        headers["Authorization"] = f"Bearer {config.monitoring_api_token}"
    response = requests.get(
        config.monitoring_api_url,
        headers=headers,
        params={"date_from": run_date_value.isoformat(), "date_to": run_date_value.isoformat()},
        timeout=30,
    )
    response.raise_for_status()
    items = _extract_payload_items(response.json())
    return (
        parse_batch_bytes(json.dumps(items, ensure_ascii=False).encode("utf-8"), "monitoring.json"),
        [
            DailyInputSource(
                source_type="api",
                source_id=run_date_value.isoformat(),
                location=config.monitoring_api_url,
                record_count=len(items),
                collected_for_date=run_date_value.isoformat(),
            )
        ],
    )


def collect_daily_inputs(config: AppConfig, run_date_value: date) -> tuple[list[Any], list[DailyInputSource]]:
    raw_records = []
    sources: list[DailyInputSource] = []
    if config.monitoring_input_mode in {"batch", "both"}:
        batch_records, batch_sources = _collect_batch_records(config, run_date_value)
        raw_records.extend(batch_records)
        sources.extend(batch_sources)
    if config.monitoring_input_mode in {"api", "both"}:
        api_records, api_sources = _collect_api_records(config, run_date_value)
        raw_records.extend(api_records)
        sources.extend(api_sources)
    return raw_records, sources


def _build_job(*, run_id: str, config: AppConfig, source_system: str, actor: str, total_records: int, accepted_records: int, rejected_records: int, redacted_records: int, deduped_records: int, input_filename: str | None, status: str) -> IntegrationJob:
    created_at = utc_now()
    return IntegrationJob(
        job_id=run_id,
        mode=config.mode,
        source_system=source_system,
        actor=actor,
        status=status,
        total_records=total_records,
        accepted_records=accepted_records,
        rejected_records=rejected_records,
        redacted_records=redacted_records,
        deduped_records=deduped_records,
        artifact_version=f"{config.model_version}:{created_at}",
        input_filename=input_filename,
        created_at=created_at,
        completed_at=created_at,
    )


def _signal_from_candidate(candidate: dict[str, Any], *, previous: dict[str, Any] | None, rank: int, run_date: str) -> dict[str, Any]:
    previous_rank = previous.get("current_rank") if previous else None
    previous_volume = int(previous.get("volume") or 0) if previous else 0
    if previous is None:
        change_status = "новая"
        first_seen_at = run_date
    elif int(candidate["volume"]) > previous_volume or (previous_rank is not None and rank < int(previous_rank)):
        change_status = "усилилась"
        first_seen_at = str(previous.get("first_seen_at") or run_date)
    elif int(candidate["volume"]) < previous_volume or (previous_rank is not None and rank > int(previous_rank)):
        change_status = "ослабла"
        first_seen_at = str(previous.get("first_seen_at") or run_date)
    else:
        change_status = "без изменений"
        first_seen_at = str(previous.get("first_seen_at") or run_date)
    signal = DailyServiceSignal(
        candidate_id=str(candidate["candidate_id"]),
        future_service_name=str(candidate["future_service_name"]),
        list_type=str(candidate.get("list_type") or "stable_service"),
        change_status=change_status,
        previous_rank=int(previous_rank) if previous_rank is not None else None,
        current_rank=rank,
        first_seen_at=first_seen_at,
        last_seen_at=run_date,
        volume=int(candidate["volume"]),
        answered_request_count=int(candidate["answered_request_count"]),
        distinct_agency_count=int(candidate["distinct_agency_count"]),
        median_response_days=float(candidate["median_response_days"]) if candidate.get("median_response_days") is not None else None,
    )
    return signal.to_dict()


def _apply_monitoring_diff(
    summary: dict[str, Any],
    *,
    previous_report: DailyMonitoringReport | None,
    run: MonitoringRun,
    input_sources: list[DailyInputSource],
    analysis_record_count: int,
    analysis_scope: str,
) -> DailyMonitoringReport:
    previous_lookup = {
        str(item["candidate_id"]): item
        for item in (previous_report.services if previous_report else ())
    }
    current_signals = []
    signal_lookup: dict[str, dict[str, Any]] = {}
    for rank, candidate in enumerate(summary.get("candidates", []), start=1):
        signal = _signal_from_candidate(candidate, previous=previous_lookup.get(str(candidate["candidate_id"])), rank=rank, run_date=run.run_date)
        signal_lookup[str(candidate["candidate_id"])] = signal
        current_signals.append(signal)

    resolved_or_faded = []
    for candidate_id, previous_signal in previous_lookup.items():
        if candidate_id in signal_lookup:
            continue
        resolved_or_faded.append(
            {
                **previous_signal,
                "change_status": "выбыла",
                "current_rank": None,
                "last_seen_at": run.run_date,
            }
        )

    for collection_name in ("candidates", "recommendations", "stable_services", "fresh_signals", "ui_candidates", "ui_recommendations"):
        for item in summary.get(collection_name, []):
            signal = signal_lookup.get(str(item["candidate_id"]))
            if signal:
                item.update(
                    {
                        "change_status": signal["change_status"],
                        "previous_rank": signal["previous_rank"],
                        "current_rank": signal["current_rank"],
                        "first_seen_at": signal["first_seen_at"],
                        "last_seen_at": signal["last_seen_at"],
                        "is_new_today": signal["change_status"] == "новая",
                    }
                )

    new_services = tuple(item for item in current_signals if item["change_status"] == "новая")
    changed_services = tuple(item for item in current_signals if item["change_status"] in {"усилилась", "ослабла"})
    report = DailyMonitoringReport(
        run_id=run.run_id,
        run_date=run.run_date,
        window_start=run.window_start,
        window_end=run.window_end,
        new_record_count=run.new_record_count,
        window_record_count=run.window_record_count,
        new_services=new_services,
        changed_services=changed_services,
        resolved_or_faded=tuple(resolved_or_faded),
        services=tuple(current_signals),
        input_sources=tuple(source.to_dict() for source in input_sources),
        created_at=run.completed_at or run.created_at,
    )
    summary["monitoring"] = {
        "run_id": run.run_id,
        "run_date": run.run_date,
        "window_start": run.window_start,
        "window_end": run.window_end,
        "input_mode": run.input_mode,
        "input_source_count": run.source_count,
        "new_record_count": run.new_record_count,
        "analysis_record_count": analysis_record_count,
        "analysis_scope": analysis_scope,
        "window_record_count": run.window_record_count,
        "stable_service_count": len(summary.get("stable_services", [])),
        "fresh_signal_count": len(summary.get("fresh_signals", [])),
        "new_service_count": len(new_services),
        "changed_service_count": len(changed_services),
        "resolved_or_faded_count": len(resolved_or_faded),
        "status": run.status,
        "report_preview": {
            "new_services": list(new_services),
            "changed_services": list(changed_services),
            "resolved_or_faded": list(resolved_or_faded),
        },
    }
    return report


def _empty_summary(job: IntegrationJob, *, mode: str) -> dict[str, Any]:
    return {
        "mode": mode,
        "project": {"name": "Hidden Service Miner", "buyer": "Gov4C / МЦРИАП", "candidate_count": 0, "model_version": "hsm-monitoring-1"},
        "meta": {"candidate_count": 0, "recommendation_count": 0, "request_count": 0},
        "observable_metrics": {"accepted_records": 0, "answered_records": 0, "theme_count": 0},
        "job": job.to_dict(),
        "audit_events": [],
        "requests": [],
        "source_manifest": [],
        "service_sources": [],
        "stable_services": [],
        "fresh_signals": [],
        "candidates": [],
        "recommendations": [],
        "ui_candidates": [],
        "ui_recommendations": [],
        "calculation_traces": {"overview": {}},
    }


def _merge_monitoring_summaries(
    *,
    stable_summary: dict[str, Any] | None,
    fresh_summary: dict[str, Any] | None,
) -> dict[str, Any]:
    base = dict(stable_summary or fresh_summary or {})
    stable_services = list((stable_summary or {}).get("stable_services", []))
    stable_ids = {str(item["candidate_id"]) for item in stable_services}
    if fresh_summary is not None:
        raw_fresh = fresh_summary.get("candidates", [])
    else:
        raw_fresh = (stable_summary or {}).get("fresh_signals", [])
    fresh_signals = [
        {**item, "list_type": "fresh_signal"}
        for item in raw_fresh
        if str(item["candidate_id"]) not in stable_ids
    ]
    stable_ranked = [{**item, "list_type": "stable_service", "rank": index} for index, item in enumerate(stable_services, start=1)]
    fresh_ranked = [{**item, "list_type": "fresh_signal", "rank": index} for index, item in enumerate(fresh_signals, start=1)]
    recommendations = [
        {
            **item,
            "rank": index,
            "why_in_top": (
                "под этой будущей услугой есть повторяющиеся реальные обращения по одному сценарию",
                "в основной список попадают только устойчивые сценарии с достаточным объёмом",
                "показаны только официальные аналоги услуг",
            ),
        }
        for index, item in enumerate(stable_ranked[:5], start=1)
    ]
    combined = [*stable_ranked, *fresh_ranked]
    project = dict(base.get("project") or {})
    meta = dict(base.get("meta") or {})
    project["candidate_count"] = len(combined)
    meta["candidate_count"] = len(combined)
    meta["recommendation_count"] = len(recommendations)
    return {
        **base,
        "project": project,
        "meta": meta,
        "stable_services": stable_ranked,
        "fresh_signals": fresh_ranked,
        "candidates": combined,
        "recommendations": recommendations,
        "ui_candidates": combined,
        "ui_recommendations": recommendations,
    }


def _write_monitoring_artifacts(summary: dict[str, Any], report: DailyMonitoringReport, config: AppConfig) -> None:
    config.artifact_dir.mkdir(parents=True, exist_ok=True)
    summary_path = config.artifact_dir / "analysis.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (config.artifact_dir / "recommendations.json").write_text(
        json.dumps(summary.get("recommendations", []), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (config.artifact_dir / "stable-services.json").write_text(
        json.dumps(summary.get("stable_services", []), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (config.artifact_dir / "fresh-signals.json").write_text(
        json.dumps(summary.get("fresh_signals", []), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (config.artifact_dir / "top5.csv").write_text(build_top5_csv(summary), encoding="utf-8")

    report_payload = report.to_dict()
    report_json_path = config.artifact_dir / f"daily-report-{report.run_date}.json"
    report_json_path.write_text(json.dumps(report_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_json_path = config.artifact_dir / "daily-report-latest.json"
    latest_json_path.write_text(json.dumps(report_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    csv_buffer = StringIO()
    writer = csv.DictWriter(
        csv_buffer,
        fieldnames=[
            "run_date",
            "category",
            "candidate_id",
            "future_service_name",
            "list_type",
            "change_status",
            "previous_rank",
            "current_rank",
            "volume",
        ],
    )
    writer.writeheader()
    for category_name, items in (
        ("new_services", report.new_services),
        ("changed_services", report.changed_services),
        ("resolved_or_faded", report.resolved_or_faded),
    ):
        for item in items:
            writer.writerow(
                {
                    "run_date": report.run_date,
                    "category": category_name,
                    "candidate_id": item.get("candidate_id"),
                    "future_service_name": item.get("future_service_name"),
                    "list_type": item.get("list_type"),
                    "change_status": item.get("change_status"),
                    "previous_rank": item.get("previous_rank"),
                    "current_rank": item.get("current_rank"),
                    "volume": item.get("volume"),
                }
            )
    csv_path = config.artifact_dir / f"daily-report-{report.run_date}.csv"
    csv_path.write_text(csv_buffer.getvalue(), encoding="utf-8")
    (config.artifact_dir / "daily-report-latest.csv").write_text(csv_buffer.getvalue(), encoding="utf-8")


def run_monitoring_cycle(config: AppConfig | None = None, *, run_date: date | None = None, actor: str = "system:monitoring") -> dict[str, Any]:
    config = config or load_config()
    run_day = _run_date(run_date)
    run_id = str(uuid.uuid4())
    repository = SqlArtifactRepository(config.sqlalchemy_database_url)
    repository.init_schema()

    raw_records, input_sources = collect_daily_inputs(config, run_day)
    if config.mode == "public_demo" and not raw_records:
        from .intake import load_seed_demo_batch

        seed_records = load_seed_demo_batch()
        raw_records = seed_records
        input_sources = [
            DailyInputSource(
                source_type="public_demo",
                source_id="public_appeals_snapshot",
                location="samples/public_appeals_snapshot.json",
                record_count=len(seed_records),
                collected_for_date=run_day.isoformat(),
            )
        ]

    if raw_records:
        sanitization = sanitize_records(raw_records, actor=actor, job_id=run_id)
        accepted_records = []
        for record in sanitization.accepted_records:
            normalized_date = normalize_date_string(record.submitted_at) or run_day.isoformat()
            accepted_records.append(
                SanitizedAppealRecord(
                    **{
                        **record.to_dict(),
                        "metadata": {**record.metadata, "normalized_submitted_date": normalized_date},
                    }
                )
            )
        new_record_count = repository.save_monitoring_records(accepted_records, seen_at=utc_now())
        rejected_count = len(sanitization.rejected_records)
        redacted_count = sanitization.redacted_record_count
        audit_events = sanitization.audit_events
    else:
        accepted_records = []
        new_record_count = 0
        rejected_count = 0
        redacted_count = 0
        audit_events = []

    window_end = run_day
    window_start = run_day - timedelta(days=max(int(config.monitoring_window_days), 1) - 1)
    window_records = repository.list_monitoring_records(window_start.isoformat(), window_end.isoformat())
    stable_records = repository.list_latest_monitoring_records(limit=5000)
    previous_report = repository.get_previous_monitoring_report(run_day.isoformat())
    analysis_scope = "rolling_window"
    analysis_records = stable_records
    if previous_report is None and accepted_records:
        analysis_scope = "bootstrap_batch"
        analysis_records = stable_records or accepted_records
    status = "completed_no_new_records" if new_record_count == 0 else "completed"
    job = _build_job(
        run_id=run_id,
        config=config,
        source_system="monitoring",
        actor=actor,
        total_records=len(raw_records),
        accepted_records=len(accepted_records),
        rejected_records=rejected_count,
        redacted_records=redacted_count,
        deduped_records=len(analysis_records),
        input_filename=None,
        status=status,
    )

    if analysis_records or window_records:
        stable_summary = (
            build_summary(analysis_records, job=job, audit_events=audit_events, mode=config.mode)
            if analysis_records
            else None
        )
        fresh_summary = (
            build_summary(window_records, job=job, audit_events=audit_events, mode=config.mode)
            if window_records
            else None
        )
        summary = _merge_monitoring_summaries(stable_summary=stable_summary, fresh_summary=fresh_summary)
    else:
        latest_summary = repository.get_latest_summary()
        summary = latest_summary if latest_summary else _empty_summary(job, mode=config.mode)
        summary["job"] = job.to_dict()

    monitoring_run = MonitoringRun(
        run_id=run_id,
        job_id=job.job_id,
        run_date=run_day.isoformat(),
        window_start=window_start.isoformat(),
        window_end=window_end.isoformat(),
        input_mode=config.monitoring_input_mode,
        source_count=len(input_sources),
        new_record_count=new_record_count,
        window_record_count=len(window_records),
        status=status,
        created_at=job.created_at or utc_now(),
        completed_at=job.completed_at,
    )
    report = _apply_monitoring_diff(
        summary,
        previous_report=previous_report,
        run=monitoring_run,
        input_sources=input_sources,
        analysis_record_count=len(analysis_records),
        analysis_scope=analysis_scope,
    )
    repository.save_job_bundle(job, summary, audit_events)
    repository.save_monitoring_run(monitoring_run, report)
    _write_monitoring_artifacts(summary, report, config)
    repository.dispose()
    return summary
