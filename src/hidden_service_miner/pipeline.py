from __future__ import annotations

import csv
import json
import uuid
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any

from .analysis import build_candidates, cluster_requests, match_services
from .config import ROOT_DIR, AppConfig, load_config
from .dates import normalize_date_string, parse_flexible_datetime, sort_date_key
from .intake import load_seed_demo_batch, sanitize_records
from .repository import SqlArtifactRepository
from .seed_data import load_public_sources_manifest, load_service_catalog
from .text import dedupe_requests
from .types import AuditEvent, IntegrationJob, SanitizedAppealRecord

ARTIFACTS_DIR = ROOT_DIR / "artifacts"
SUMMARY_PATH = ARTIFACTS_DIR / "analysis.json"
SQLITE_PATH = ARTIFACTS_DIR / "hidden_service_miner.db"
TOP5_CSV_PATH = ARTIFACTS_DIR / "top5.csv"
RECOMMENDATIONS_JSON_PATH = ARTIFACTS_DIR / "recommendations.json"
ARTIFACT_DIR = ARTIFACTS_DIR
JSON_ARTIFACT = SUMMARY_PATH
SQLITE_ARTIFACT = SQLITE_PATH
MODEL_VERSION = "hsm-public-1"
STABLE_SERVICE_THRESHOLD = 50
FORBIDDEN_PUBLIC_KEYS = {
    "roi",
    "employee_hours_saved",
    "citizen_hours_saved",
    "current_manual_cost_per_request",
    "confidence_score",
    "hidden_score",
    "manual_share",
    "service_gap_score",
    "proxy_blueprint",
    "legacy_proxy",
}


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _display_value(value: Any, unit: str) -> str:
    if value is None:
        return "нет данных"
    if unit in {"обращение", "ведомство", "услуга", "тема"}:
        return str(int(value))
    if unit == "день":
        return f"{float(value):.1f} дн."
    return str(value)


def _manifest_ref(reference_id: str | None, manifest_index: dict[str, Any]) -> dict[str, Any] | None:
    if not reference_id:
        return None
    reference = manifest_index.get(reference_id)
    if reference is None:
        return None
    return reference.to_dict() if hasattr(reference, "to_dict") else dict(reference)


def _normalize_source_reference(payload: dict[str, Any] | None) -> dict[str, Any]:
    payload = dict(payload or {})
    url = payload.get("url") or payload.get("source_url")
    archive_path = payload.get("archive_path")
    return {
        "reference_id": payload.get("reference_id") or payload.get("source_reference_id") or payload.get("request_id") or payload.get("service_id"),
        "reference_type": payload.get("reference_type") or ("public_url" if str(url or "").startswith("http") else "internal_trace"),
        "title": payload.get("title") or payload.get("service_name") or payload.get("label") or "Источник",
        "url": url,
        "archive_path": archive_path,
        "source_locator": payload.get("source_locator"),
        "published_at": payload.get("published_at"),
        "captured_at": payload.get("captured_at"),
        "excerpt": payload.get("excerpt") or payload.get("archive_excerpt"),
    }


def _has_openable_source(source_ref: dict[str, Any]) -> bool:
    return bool(source_ref.get("url") or source_ref.get("archive_path"))


def _request_ref(request: SanitizedAppealRecord, manifest_index: dict[str, Any]) -> dict[str, Any]:
    manifest_ref = _manifest_ref(str(request.metadata.get("source_reference_id") or ""), manifest_index)
    if manifest_ref is not None:
        return _normalize_source_reference(manifest_ref)
    return _normalize_source_reference(
        {
        "reference_id": request.request_id,
        "reference_type": "internal_trace",
        "title": request.title,
        "url": request.source_url if request.source_url.startswith("http") else None,
        "archive_path": request.metadata.get("archive_path"),
        "source_locator": request.metadata.get("source_locator"),
        "published_at": request.metadata.get("published_at"),
        "captured_at": request.metadata.get("captured_at"),
        "excerpt": request.body,
        "archive_excerpt": None,
        }
    )


def _service_ref(service_payload: dict[str, Any], manifest_index: dict[str, Any]) -> dict[str, Any]:
    trace = service_payload.get("source_trace", {})
    manifest_ref = _manifest_ref(str(trace.get("reference_id") or ""), manifest_index)
    if manifest_ref is not None:
        return _normalize_source_reference(manifest_ref)
    return _normalize_source_reference(
        {
            "reference_id": trace.get("reference_id") or service_payload.get("service_id"),
            "reference_type": trace.get("reference_type"),
            "title": trace.get("title") or service_payload.get("name"),
            "url": trace.get("url") or trace.get("source_url"),
            "archive_path": trace.get("archive_path"),
            "source_locator": trace.get("source_locator"),
            "published_at": trace.get("published_at"),
            "captured_at": trace.get("captured_at"),
            "excerpt": trace.get("excerpt"),
            "archive_excerpt": trace.get("archive_excerpt"),
        }
    )


def _source_input(*, label: str, value: int | float, unit: str, refs: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "label": label,
        "value": value,
        "unit": unit,
        "display_value": _display_value(value, unit),
        "source_refs": refs,
    }


def _trace(
    *,
    trace_id: str,
    title: str,
    value: int | float | None,
    unit: str,
    formula: str,
    numeric_formula: str,
    explanation: str,
    source_inputs: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "trace_id": trace_id,
        "title": title,
        "value": value,
        "unit": unit,
        "display_value": _display_value(value, unit),
        "formula": formula,
        "numeric_formula": numeric_formula,
        "explanation": explanation,
        "source_inputs": source_inputs,
        "source_refs": [ref for item in source_inputs for ref in item["source_refs"]],
    }


def _request_lookup(records: list[SanitizedAppealRecord]) -> dict[str, SanitizedAppealRecord]:
    return {record.request_id: record for record in records}


def _response_days(request: SanitizedAppealRecord) -> int | None:
    question_date = str(request.metadata.get("question_date") or request.submitted_at)
    answer_date = str(request.metadata.get("answer_date") or "")
    if not question_date or not answer_date:
        return None
    parsed_question = parse_flexible_datetime(question_date)
    parsed_answer = parse_flexible_datetime(answer_date)
    if parsed_question is None or parsed_answer is None:
        return None
    return (parsed_answer - parsed_question).days


def _candidate_metric_traces(
    candidate: dict[str, Any],
    request_lookup: dict[str, SanitizedAppealRecord],
    manifest_index: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    theme_records = [
        request_lookup[request_id]
        for request_id in candidate["source_case_hashes"]
        if request_id in request_lookup
    ]
    volume_inputs = [
        _source_input(
            label=request.title,
            value=1,
            unit="обращение",
            refs=[_request_ref(request, manifest_index)],
        )
        for request in theme_records
    ]
    answered_inputs = [
        _source_input(
            label=request.title,
            value=1 if request.metadata.get("has_answer") else 0,
            unit="обращение",
            refs=[_request_ref(request, manifest_index)],
        )
        for request in theme_records
    ]

    agency_groups: dict[str, list[SanitizedAppealRecord]] = {}
    for request in theme_records:
        agency_groups.setdefault(request.agency, []).append(request)
    agency_inputs = [
        _source_input(
            label=agency,
            value=1,
            unit="ведомство",
            refs=[_request_ref(request, manifest_index) for request in grouped_requests],
        )
        for agency, grouped_requests in agency_groups.items()
    ]

    response_items = [
        (request, _response_days(request))
        for request in theme_records
    ]
    response_inputs = [
        _source_input(
            label=request.title,
            value=days,
            unit="день",
            refs=[_request_ref(request, manifest_index)],
        )
        for request, days in response_items
        if days is not None
    ]
    response_values = sorted(int(item["value"]) for item in response_inputs)
    if not response_values:
        response_formula = "Типичный срок ответа = нет данных"
    elif len(response_values) == 1:
        response_formula = f"Типичный срок ответа = {response_values[0]} = {candidate['median_response_days']}"
    elif len(response_values) % 2 == 0:
        left = response_values[len(response_values) // 2 - 1]
        right = response_values[len(response_values) // 2]
        response_formula = f"Типичный срок ответа = ({left} + {right}) ÷ 2 = {candidate['median_response_days']}"
    else:
        middle = response_values[len(response_values) // 2]
        response_formula = f"Типичный срок ответа = {middle} = {candidate['median_response_days']}"

    service_inputs = [
        _source_input(
            label=service["name"],
            value=1,
            unit="услуга",
            refs=[_service_ref(service, manifest_index)],
        )
        for service in candidate["matched_services"]
    ]

    return {
        "volume": _trace(
            trace_id=f"{candidate['candidate_id']}:volume",
            title="Количество обращений в теме",
            value=candidate["volume"],
            unit="обращение",
            formula="Количество обращений в теме = сумма всех обращений по этой теме",
            numeric_formula=f"Количество обращений в теме = {' + '.join('1' for _ in volume_inputs)} = {candidate['volume']}",
            explanation="Считаются все обращения из frozen snapshot, которые отнесены к одной теме.",
            source_inputs=volume_inputs,
        ),
        "answered_request_count": _trace(
            trace_id=f"{candidate['candidate_id']}:answered_request_count",
            title="Сколько обращений уже получили ответ",
            value=candidate["answered_request_count"],
            unit="обращение",
            formula="Сколько обращений уже получили ответ = сумма обращений, где на странице есть официальный ответ",
            numeric_formula=f"Сколько обращений уже получили ответ = {' + '.join(str(item['value']) for item in answered_inputs)} = {candidate['answered_request_count']}",
            explanation="Учитываются только страницы, где в публичной карточке обращения есть официальный ответ.",
            source_inputs=answered_inputs,
        ),
        "distinct_agency_count": _trace(
            trace_id=f"{candidate['candidate_id']}:distinct_agency_count",
            title="Сколько разных ведомств встречается в теме",
            value=candidate["distinct_agency_count"],
            unit="ведомство",
            formula="Сколько разных ведомств встречается в теме = число разных ведомств среди обращений темы",
            numeric_formula=f"Сколько разных ведомств встречается в теме = {' + '.join('1' for _ in agency_inputs)} = {candidate['distinct_agency_count']}",
            explanation="Если похожие обращения идут в разные ведомства, это признак запутанного пользовательского пути.",
            source_inputs=agency_inputs,
        ),
        "median_response_days": _trace(
            trace_id=f"{candidate['candidate_id']}:median_response_days",
            title="Типичный срок ответа",
            value=candidate["median_response_days"],
            unit="день",
            formula="Типичный срок ответа = середина списка сроков ответа по обращениям темы",
            numeric_formula=response_formula,
            explanation="Берутся календарные дни между датой вопроса и датой ответа на странице обращения.",
            source_inputs=response_inputs,
        ),
        "matched_service_count": _trace(
            trace_id=f"{candidate['candidate_id']}:matched_service_count",
            title="Сколько похожих официальных услуг найдено",
            value=candidate["matched_service_count"],
            unit="услуга",
            formula="Сколько похожих официальных услуг найдено = число официальных услуг, которые система сопоставила с темой",
            numeric_formula=f"Сколько похожих официальных услуг найдено = {' + '.join('1' for _ in service_inputs)} = {candidate['matched_service_count']}",
            explanation="Показываются только официальные страницы и реестр услуг eGov.",
            source_inputs=service_inputs,
        ),
    }


def _rank_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        candidates,
        key=lambda item: (
            item["volume"],
            item["median_response_days"] or -1,
            item["distinct_agency_count"],
            sort_date_key(item["latest_question_date"]),
        ),
        reverse=True,
    )


def _is_stable_service_candidate(candidate: dict[str, Any], *, support_threshold: int) -> bool:
    return bool(
        candidate.get("name_is_specific")
        and not candidate.get("mixed_cluster_flag")
        and int(candidate.get("volume") or 0) >= support_threshold
    )


def _partition_candidates(
    candidates: list[dict[str, Any]],
    *,
    support_threshold: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    stable_services: list[dict[str, Any]] = []
    fresh_signals: list[dict[str, Any]] = []
    for candidate in candidates:
        is_stable = _is_stable_service_candidate(candidate, support_threshold=support_threshold)
        decorated = {
            **candidate,
            "min_support_met": int(candidate.get("volume") or 0) >= support_threshold,
            "list_type": "stable_service" if is_stable else "fresh_signal",
        }
        if is_stable:
            stable_services.append(decorated)
        else:
            fresh_signals.append(decorated)
    return stable_services, fresh_signals


def _overview_traces(
    records: list[SanitizedAppealRecord],
    candidates: list[dict[str, Any]],
    request_lookup: dict[str, SanitizedAppealRecord],
    manifest_index: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    accepted_inputs = [
        _source_input(
            label=request.title,
            value=1,
            unit="обращение",
            refs=[_request_ref(request, manifest_index)],
        )
        for request in records
    ]
    answered_inputs = [
        _source_input(
            label=request.title,
            value=1 if request.metadata.get("has_answer") else 0,
            unit="обращение",
            refs=[_request_ref(request, manifest_index)],
        )
        for request in records
    ]
    theme_inputs = [
        _source_input(
            label=candidate["future_service_name"],
            value=1,
            unit="тема",
            refs=[_request_ref(request_lookup[candidate["representative_request_ids"][0]], manifest_index)],
        )
        for candidate in candidates
        if candidate["representative_request_ids"]
    ]
    return {
        "accepted_records": _trace(
            trace_id="overview:accepted_records",
            title="Сколько обращений вошло в пример",
            value=len(records),
            unit="обращение",
            formula="Сколько обращений вошло в пример = сумма всех обращений frozen snapshot",
            numeric_formula=f"Сколько обращений вошло в пример = {' + '.join('1' for _ in accepted_inputs)} = {len(records)}",
            explanation="Это число строится только из реальных публичных страниц, сохранённых для демо.",
            source_inputs=accepted_inputs,
        ),
        "answered_records": _trace(
            trace_id="overview:answered_records",
            title="Сколько обращений уже получили ответ",
            value=sum(int(item["value"]) for item in answered_inputs),
            unit="обращение",
            formula="Сколько обращений уже получили ответ = сумма обращений, где на странице есть официальный ответ",
            numeric_formula=f"Сколько обращений уже получили ответ = {' + '.join(str(item['value']) for item in answered_inputs)} = {sum(int(item['value']) for item in answered_inputs)}",
            explanation="В frozen snapshot для каждого обращения отдельно отмечено, есть ли официальный ответ на странице.",
            source_inputs=answered_inputs,
        ),
        "theme_count": _trace(
            trace_id="overview:theme_count",
            title="Сколько будущих услуг выделено",
            value=len(candidates),
            unit="тема",
            formula="Сколько будущих услуг выделено = число разных повторяющихся услуг, которые система увидела в frozen snapshot",
            numeric_formula=f"Сколько будущих услуг выделено = {' + '.join('1' for _ in theme_inputs)} = {len(candidates)}",
            explanation="Каждая будущая услуга собирает под собой группу похожих реальных обращений.",
            source_inputs=theme_inputs,
        ),
    }


def summary_has_calculation_traces(summary: dict[str, Any]) -> bool:
    serialized = json.dumps(summary, ensure_ascii=False)
    if any(key in serialized for key in FORBIDDEN_PUBLIC_KEYS):
        return False
    overview = summary.get("calculation_traces", {}).get("overview", {})
    visible_candidates = summary.get("recommendations") or summary.get("fresh_signals") or summary.get("candidates") or []
    if not overview or not visible_candidates:
        return False
    for recommendation in visible_candidates:
        if not recommendation.get("future_service_name") or not recommendation.get("source_theme_name"):
            return False
        for item in recommendation.get("representative_requests", []):
            if not _has_openable_source(_normalize_source_reference(item.get("source_trace"))):
                return False
        for item in recommendation.get("matched_services", []):
            if not _has_openable_source(_normalize_source_reference(item.get("source_trace"))):
                return False
    trace_groups = [overview]
    trace_groups.extend(item.get("calculation_traces", {}) for item in visible_candidates)
    trace_groups.extend(item.get("calculation_traces", {}) for item in summary.get("candidates", []))
    for group in trace_groups:
        if not group:
            return False
        for trace in group.values():
            if not trace.get("formula") or not trace.get("source_inputs"):
                return False
            if summary.get("mode") == "public_demo":
                if not any(
                    str(ref.get("url") or "").startswith("https://")
                    for source_input in trace["source_inputs"]
                    for ref in source_input.get("source_refs", [])
                ):
                    return False
    return True


def _build_job(
    *,
    job_id: str,
    mode: str,
    source_system: str,
    actor: str,
    total_records: int,
    accepted_records: int,
    rejected_records: int,
    redacted_records: int,
    deduped_records: int,
    input_filename: str | None,
) -> IntegrationJob:
    created_at = utc_now()
    return IntegrationJob(
        job_id=job_id,
        mode=mode,
        source_system=source_system,
        actor=actor,
        status="completed",
        total_records=total_records,
        accepted_records=accepted_records,
        rejected_records=rejected_records,
        redacted_records=redacted_records,
        deduped_records=deduped_records,
        artifact_version=f"{MODEL_VERSION}:{created_at}",
        input_filename=input_filename,
        created_at=created_at,
        completed_at=created_at,
    )


def build_summary(
    records: list[SanitizedAppealRecord],
    *,
    job: IntegrationJob,
    audit_events: list[AuditEvent],
    mode: str,
    support_threshold: int = STABLE_SERVICE_THRESHOLD,
) -> dict[str, Any]:
    manifest_index = load_public_sources_manifest()
    deduped_records = dedupe_requests(list(records))
    clusters, embedder = cluster_requests(deduped_records)
    catalog = load_service_catalog()
    matches = match_services(clusters, catalog, embedder)
    ranked_candidates = _rank_candidates(build_candidates(clusters, matches))
    request_lookup = _request_lookup(records)

    candidate_payloads = []
    for candidate in ranked_candidates:
        if not candidate.get("future_service_name"):
            continue
        representative_requests = [
            {
                **request,
                "source_trace": _normalize_source_reference(request.get("source_trace")),
            }
            for request in candidate.get("representative_requests", [])
            if _has_openable_source(_normalize_source_reference(request.get("source_trace")))
        ]
        matched_services = [
            {
                **service,
                "source_trace": _normalize_source_reference(service.get("source_trace")),
            }
            for service in candidate.get("matched_services", [])
            if _has_openable_source(_normalize_source_reference(service.get("source_trace")))
        ]
        candidate_payloads.append(
            {
                **candidate,
                "representative_requests": representative_requests,
                "matched_services": matched_services,
                "matched_service_count": len(matched_services),
                "calculation_traces": _candidate_metric_traces(
                    {
                        **candidate,
                        "representative_requests": representative_requests,
                        "matched_services": matched_services,
                        "matched_service_count": len(matched_services),
                    },
                    request_lookup,
                    manifest_index,
                ),
            }
        )
    stable_services, fresh_signals = _partition_candidates(candidate_payloads, support_threshold=support_threshold)
    recommendation_payloads = [
        {
            **candidate,
            "rank": index,
            "why_in_top": (
                "под этой будущей услугой есть повторяющиеся реальные обращения по одному сценарию",
                "в основной список попадают только устойчивые сценарии с достаточным объёмом",
                "показаны только официальные аналоги услуг",
            ),
        }
        for index, candidate in enumerate(stable_services[:5], start=1)
    ]
    stable_ranked = [{**candidate, "rank": index} for index, candidate in enumerate(stable_services, start=1)]
    fresh_ranked = [{**candidate, "rank": index} for index, candidate in enumerate(fresh_signals, start=1)]
    all_candidates = [*stable_ranked, *fresh_ranked]
    overview = _overview_traces(records, candidate_payloads, request_lookup, manifest_index)
    service_source_ids = {
        reference_id
        for candidate in candidate_payloads
        for reference_id in candidate["service_source_refs"]
        if reference_id
    }
    return {
        "mode": mode,
        "project": {
            "name": "Hidden Service Miner",
            "buyer": "Gov4C / МЦРИАП",
            "candidate_count": len(all_candidates),
            "model_version": MODEL_VERSION,
        },
        "meta": {
            "candidate_count": len(all_candidates),
            "recommendation_count": len(recommendation_payloads),
            "request_count": len(records),
        },
        "observable_metrics": {
            "accepted_records": overview["accepted_records"]["value"],
            "answered_records": overview["answered_records"]["value"],
            "theme_count": overview["theme_count"]["value"],
        },
        "monitoring": {
            "run_id": job.job_id,
            "run_date": normalize_date_string(job.completed_at or job.created_at) or utc_now()[:10],
            "window_start": normalize_date_string(job.completed_at or job.created_at) or utc_now()[:10],
            "window_end": normalize_date_string(job.completed_at or job.created_at) or utc_now()[:10],
            "input_mode": "single_run",
            "input_source_count": 0,
            "new_record_count": len(records),
            "window_record_count": len(records),
            "stable_service_count": len(stable_ranked),
            "fresh_signal_count": len(fresh_ranked),
            "new_service_count": 0,
            "changed_service_count": 0,
            "resolved_or_faded_count": 0,
            "status": job.status,
        },
        "job": job.to_dict(),
        "audit_events": [event.to_dict() for event in audit_events],
        "requests": [record.to_dict() for record in records],
        "source_manifest": [
            item.to_dict() if hasattr(item, "to_dict") else dict(item)
            for item in manifest_index.values()
        ],
        "service_sources": [
            (manifest_index[reference_id].to_dict() if hasattr(manifest_index[reference_id], "to_dict") else dict(manifest_index[reference_id]))
            for reference_id in sorted(service_source_ids)
            if reference_id in manifest_index
        ],
        "stable_services": stable_ranked,
        "fresh_signals": fresh_ranked,
        "candidates": all_candidates,
        "recommendations": recommendation_payloads,
        "ui_candidates": all_candidates,
        "ui_recommendations": recommendation_payloads,
        "calculation_traces": {
            "overview": overview,
        },
    }


def build_top5_csv(summary: dict[str, Any]) -> str:
    buffer = StringIO()
    fieldnames = [
        "rank",
        "candidate_id",
        "future_service_name",
        "source_theme_name",
        "cluster_name",
        "gap_type",
        "domain",
        "owner_suggestion",
        "volume",
        "answered_request_count",
        "distinct_agency_count",
        "median_response_days",
        "matched_service_count",
        "latest_question_date",
        "source_case_hashes",
    ]
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    for recommendation in summary.get("recommendations", []):
        writer.writerow(
            {
                "rank": recommendation["rank"],
                "candidate_id": recommendation["candidate_id"],
                "future_service_name": recommendation["future_service_name"],
                "source_theme_name": recommendation["source_theme_name"],
                "cluster_name": recommendation["cluster_name"],
                "gap_type": recommendation["gap_type"],
                "domain": recommendation["domain"],
                "owner_suggestion": recommendation["owner_suggestion"],
                "volume": recommendation["volume"],
                "answered_request_count": recommendation["answered_request_count"],
                "distinct_agency_count": recommendation["distinct_agency_count"],
                "median_response_days": recommendation["median_response_days"],
                "matched_service_count": recommendation["matched_service_count"],
                "latest_question_date": recommendation["latest_question_date"],
                "source_case_hashes": "; ".join(recommendation["source_case_hashes"]),
            }
        )
    return buffer.getvalue()


def _write_artifacts(summary: dict[str, Any], config: AppConfig) -> None:
    config.artifact_dir.mkdir(parents=True, exist_ok=True)
    config.summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (config.artifact_dir / "recommendations.json").write_text(
        json.dumps(summary["recommendations"], ensure_ascii=False, indent=2),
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


def process_sanitized_batch(
    records: list[SanitizedAppealRecord],
    *,
    config: AppConfig | None = None,
    job_id: str | None = None,
    actor: str = "system",
    source_system: str = "internal_batch",
    audit_events: list[AuditEvent] | None = None,
    rejected_records: int = 0,
    redacted_records: int = 0,
    input_filename: str | None = None,
) -> dict[str, Any]:
    config = config or load_config()
    repository = SqlArtifactRepository(config.sqlalchemy_database_url)
    repository.init_schema()
    deduped = dedupe_requests(list(records))
    job = _build_job(
        job_id=job_id or str(uuid.uuid4()),
        mode=config.mode,
        source_system=source_system,
        actor=actor,
        total_records=len(records) + rejected_records,
        accepted_records=len(records),
        rejected_records=rejected_records,
        redacted_records=redacted_records,
        deduped_records=len(deduped),
        input_filename=input_filename,
    )
    summary = build_summary(records, job=job, audit_events=audit_events or [], mode=config.mode)
    _write_artifacts(summary, config)
    repository.save_job_bundle(job, summary, audit_events or [])
    repository.dispose()
    return summary


def run_pipeline(config: AppConfig | None = None) -> dict[str, Any]:
    config = config or load_config()
    if config.mode == "public_demo":
        batch = load_seed_demo_batch()
        job_id = str(uuid.uuid4())
        sanitization = sanitize_records(batch, actor="system:public_demo", job_id=job_id)
        return process_sanitized_batch(
            sanitization.accepted_records,
            config=config,
            job_id=job_id,
            actor="system:public_demo",
            source_system="public_snapshot",
            audit_events=sanitization.audit_events,
            rejected_records=len(sanitization.rejected_records),
            redacted_records=sanitization.redacted_record_count,
            input_filename=Path("samples/public_appeals_snapshot.json").name,
        )
    summary_path = config.artifact_dir / "analysis.json"
    if summary_path.exists():
        return json.loads(summary_path.read_text(encoding="utf-8"))
    raise RuntimeError("В internal_readonly сначала загрузите файл обращений.")


def upgrade_summary_snapshot(summary: dict[str, Any], *, mode_override: str | None = None) -> dict[str, Any]:
    if summary_has_calculation_traces(summary):
        return summary
    mode = mode_override or str(summary.get("mode") or "public_demo")
    if mode == "public_demo":
        return run_pipeline(load_config(mode_override="public_demo", fail_fast=False))
    records = [SanitizedAppealRecord(**payload) for payload in summary.get("requests", [])]
    if not records:
        return summary
    job_payload = summary.get("job")
    job = IntegrationJob.from_dict(job_payload) if job_payload else _build_job(
        job_id=str(uuid.uuid4()),
        mode=mode,
        source_system="snapshot_upgrade",
        actor="system:snapshot_upgrade",
        total_records=len(records),
        accepted_records=len(records),
        rejected_records=0,
        redacted_records=0,
        deduped_records=len(records),
        input_filename="analysis.json",
    )
    audit_events = [AuditEvent.from_dict(item) for item in summary.get("audit_events", [])]
    return build_summary(records, job=job, audit_events=audit_events, mode=mode)
