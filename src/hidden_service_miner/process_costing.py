from __future__ import annotations

from collections import defaultdict
import re
from typing import Any, Iterable

from .types import ProcessCostModel, ProcessStepEstimate, RequestRecord

DEFAULT_ROLE_COST_PER_HOUR = 5_100.0
ROLE_COST_PER_HOUR = {
    "Оператор первой линии": 3_600.0,
    "Профильный специалист": 5_400.0,
    "Межведомственный координатор": 6_200.0,
    "Старший специалист": 6_800.0,
}

SEGMENT_MINUTE_MULTIPLIER = {
    "B2C": 1.0,
    "B2B": 1.12,
    "Mixed": 1.06,
}

DOMAIN_MINUTE_MULTIPLIER = {
    "education": 1.00,
    "healthcare": 1.03,
    "social": 0.98,
    "justice": 1.02,
    "migration": 1.15,
    "business": 1.14,
    "licensing": 1.18,
    "land": 1.20,
    "transport": 1.00,
}

PROXY_DIGITAL_REDUCTION = {
    "hidden": 0.26,
    "partial": 0.42,
    "ambiguous": 0.58,
}

PROXY_STEP_TEMPLATES: dict[str, tuple[dict[str, Any], ...]] = {
    "hidden": (
        {"step_id": "registration", "step_name": "Регистрация и первичная проверка", "owner_role": "Оператор первой линии", "manual_minutes": 6.0, "digital_minutes": 2.0},
        {"step_id": "routing", "step_name": "Маршрутизация обращения", "owner_role": "Оператор первой линии", "manual_minutes": 4.0, "digital_minutes": 1.5},
        {"step_id": "verification", "step_name": "Проверка документов и реестров", "owner_role": "Профильный специалист", "manual_minutes": 11.0, "digital_minutes": 4.0},
        {"step_id": "coordination", "step_name": "Межведомственное согласование", "owner_role": "Межведомственный координатор", "manual_minutes": 13.0, "digital_minutes": 4.5},
        {"step_id": "follow_up", "step_name": "Обратная связь заявителю", "owner_role": "Профильный специалист", "manual_minutes": 8.0, "digital_minutes": 2.5},
        {"step_id": "closure", "step_name": "Финальное закрытие кейса", "owner_role": "Старший специалист", "manual_minutes": 5.0, "digital_minutes": 2.0},
    ),
    "partial": (
        {"step_id": "registration", "step_name": "Регистрация и первичная проверка", "owner_role": "Оператор первой линии", "manual_minutes": 5.0, "digital_minutes": 2.0},
        {"step_id": "verification", "step_name": "Проверка документов и реестров", "owner_role": "Профильный специалист", "manual_minutes": 10.0, "digital_minutes": 4.0},
        {"step_id": "follow_up", "step_name": "Запрос недостающих данных", "owner_role": "Профильный специалист", "manual_minutes": 7.0, "digital_minutes": 2.5},
        {"step_id": "closure", "step_name": "Финальное закрытие кейса", "owner_role": "Старший специалист", "manual_minutes": 4.0, "digital_minutes": 1.5},
    ),
    "ambiguous": (
        {"step_id": "registration", "step_name": "Регистрация обращения", "owner_role": "Оператор первой линии", "manual_minutes": 5.0, "digital_minutes": 2.5},
        {"step_id": "review", "step_name": "Ручная проверка кейса", "owner_role": "Профильный специалист", "manual_minutes": 8.0, "digital_minutes": 5.0},
        {"step_id": "closure", "step_name": "Финальное закрытие кейса", "owner_role": "Старший специалист", "manual_minutes": 4.0, "digital_minutes": 2.0},
    ),
}

DOMAIN_EXTRA_STEPS: dict[str, tuple[dict[str, Any], ...]] = {
    "licensing": (
        {"step_id": "permit_alignment", "step_name": "Сверка разрешительных режимов", "owner_role": "Межведомственный координатор", "manual_minutes": 9.0, "digital_minutes": 3.0},
    ),
    "business": (
        {"step_id": "registry_alignment", "step_name": "Сверка данных между регистрами", "owner_role": "Профильный специалист", "manual_minutes": 7.0, "digital_minutes": 2.5},
    ),
    "migration": (
        {"step_id": "employer_check", "step_name": "Проверка работодателя и статуса разрешения", "owner_role": "Межведомственный координатор", "manual_minutes": 8.0, "digital_minutes": 3.0},
    ),
    "land": (
        {"step_id": "land_case_sync", "step_name": "Согласование земельного кейса", "owner_role": "Межведомственный координатор", "manual_minutes": 10.0, "digital_minutes": 3.5},
    ),
}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "step"


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _first_present(*values: Any) -> Any:
    for value in values:
        if value is not None and value != "":
            return value
    return None


def _role_cost(role: str) -> float:
    return ROLE_COST_PER_HOUR.get(role, DEFAULT_ROLE_COST_PER_HOUR)


def _request_source_trace(record: RequestRecord) -> dict[str, Any]:
    metadata = record.metadata or {}
    locator = metadata.get("source_locator")
    source_url = record.source_url
    has_direct_link = bool(metadata.get("has_direct_source_link")) or (
        isinstance(source_url, str) and source_url.startswith(("http://", "https://", "eotinish://"))
    )
    return {
        "trace_type": "request",
        "trace_id": record.request_id,
        "request_id": record.request_id,
        "external_case_hash": record.external_case_hash,
        "source_system": record.source_system,
        "ingest_source": record.ingest_source,
        "source_url": source_url,
        "source_locator": str(locator) if locator else source_url,
        "submitted_at": record.submitted_at,
        "agency": record.agency,
        "theme_id": record.theme_id,
        "job_id": record.job_id,
        "has_direct_link": has_direct_link,
    }


def _unique_request_traces(records: Iterable[RequestRecord]) -> list[dict[str, Any]]:
    traces_by_id: dict[str, dict[str, Any]] = {}
    for record in records:
        traces_by_id.setdefault(record.request_id, _request_source_trace(record))
    return list(traces_by_id.values())


def _build_process_source_trace(
    *,
    trace_id: str,
    source_kind: str,
    title: str,
    description: str,
    methodology: str,
    related_requests: list[dict[str, Any]],
    step_name: str | None = None,
    owner_role: str | None = None,
) -> dict[str, Any]:
    return {
        "trace_type": "process_source",
        "trace_id": trace_id,
        "source_kind": source_kind,
        "title": title,
        "description": description,
        "methodology": methodology,
        "related_requests": related_requests[:5],
        "step_name": step_name,
        "owner_role": owner_role,
    }


def has_process_steps(record: RequestRecord) -> bool:
    metadata = record.metadata or {}
    direct_steps = metadata.get("process_steps")
    profile = metadata.get("processing_profile")
    profile_steps = profile.get("steps") if isinstance(profile, dict) else None
    return (isinstance(direct_steps, list) and bool(direct_steps)) or (
        isinstance(profile_steps, list) and bool(profile_steps)
    )


def _normalize_step_payload(
    raw_step: dict[str, Any],
    *,
    default_source: str,
    default_digital_reduction: float,
    index: int,
) -> ProcessStepEstimate | None:
    step_name = str(raw_step.get("step_name") or raw_step.get("name") or raw_step.get("title") or "").strip()
    step_id = str(raw_step.get("step_id") or (_slug(step_name) if step_name else f"step-{index}")).strip()
    if not step_name:
        step_name = step_id.replace("-", " ").strip().capitalize()
    owner_role = str(
        raw_step.get("owner_role") or raw_step.get("role") or raw_step.get("employee_role") or "Профильный специалист"
    ).strip()
    manual_minutes = max(
        0.0,
        _to_float(
            _first_present(
                raw_step.get("manual_minutes"),
                raw_step.get("employee_minutes"),
                raw_step.get("baseline_minutes"),
                raw_step.get("manual_processing_minutes"),
            )
        ),
    )
    if manual_minutes <= 0:
        return None
    digital_minutes = max(
        0.0,
        _to_float(
            _first_present(
                raw_step.get("digital_minutes"),
                raw_step.get("target_minutes"),
                raw_step.get("digital_processing_minutes"),
            ),
            manual_minutes * default_digital_reduction,
        ),
    )
    digital_minutes = min(manual_minutes, digital_minutes)
    cost_per_hour = max(0.0, _to_float(raw_step.get("cost_per_hour"), _role_cost(owner_role)))
    minutes_saved = max(0.0, manual_minutes - digital_minutes)
    return ProcessStepEstimate(
        step_id=step_id,
        step_name=step_name,
        owner_role=owner_role,
        evidence_source=str(raw_step.get("evidence_source") or default_source),
        manual_minutes_per_request=round(manual_minutes, 2),
        digital_minutes_per_request=round(digital_minutes, 2),
        minutes_saved_per_request=round(minutes_saved, 2),
        cost_per_hour=round(cost_per_hour, 2),
        manual_cost_per_request=round(cost_per_hour * manual_minutes / 60.0, 2),
        digital_cost_per_request=round(cost_per_hour * digital_minutes / 60.0, 2),
        coverage_share=round(_to_float(raw_step.get("coverage_share"), 1.0), 3),
    )


def _request_steps(record: RequestRecord) -> list[dict[str, Any]]:
    metadata = record.metadata or {}
    if isinstance(metadata.get("process_steps"), list):
        return [dict(step) for step in metadata["process_steps"] if isinstance(step, dict)]
    profile = metadata.get("processing_profile")
    if isinstance(profile, dict) and isinstance(profile.get("steps"), list):
        return [dict(step) for step in profile["steps"] if isinstance(step, dict)]
    return []


def _compose_process_cost_model(
    *,
    source: str,
    methodology: str,
    steps: list[ProcessStepEstimate],
    source_trace: dict[str, Any],
) -> ProcessCostModel:
    manual_employee_minutes_per_request = round(sum(step.manual_minutes_per_request for step in steps), 2)
    digital_employee_minutes_per_request = round(sum(step.digital_minutes_per_request for step in steps), 2)
    employee_minutes_saved_per_request = round(
        max(0.0, manual_employee_minutes_per_request - digital_employee_minutes_per_request),
        2,
    )
    manual_cost_per_request = round(sum(step.manual_cost_per_request for step in steps), 2)
    digital_cost_per_request = round(sum(step.digital_cost_per_request for step in steps), 2)
    return ProcessCostModel(
        source=source,
        methodology=methodology,
        steps=tuple(steps),
        manual_employee_minutes_per_request=manual_employee_minutes_per_request,
        digital_employee_minutes_per_request=digital_employee_minutes_per_request,
        employee_minutes_saved_per_request=employee_minutes_saved_per_request,
        manual_cost_per_request=manual_cost_per_request,
        digital_cost_per_request=digital_cost_per_request,
        source_trace=source_trace,
    )


def _build_observed_process_cost_model(
    requests: Iterable[RequestRecord],
    *,
    cluster_label: str,
) -> ProcessCostModel | None:
    request_list = list(requests)
    if not request_list:
        return None
    reduction = PROXY_DIGITAL_REDUCTION.get(cluster_label, 0.42)
    grouped: dict[tuple[str, str, str], dict[str, float | str]] = {}
    step_coverage: defaultdict[tuple[str, str, str], int] = defaultdict(int)
    step_request_records: defaultdict[tuple[str, str, str], list[RequestRecord]] = defaultdict(list)
    observed_request_records: list[RequestRecord] = []
    records_with_steps = 0

    for record in request_list:
        raw_steps = _request_steps(record)
        if not raw_steps:
            continue
        records_with_steps += 1
        observed_request_records.append(record)
        seen_keys: set[tuple[str, str, str]] = set()
        for index, raw_step in enumerate(raw_steps, start=1):
            normalized = _normalize_step_payload(
                raw_step,
                default_source="observed_metadata",
                default_digital_reduction=reduction,
                index=index,
            )
            if normalized is None:
                continue
            key = (normalized.step_id, normalized.step_name, normalized.owner_role)
            bucket = grouped.setdefault(
                key,
                {
                    "manual_minutes_sum": 0.0,
                    "digital_minutes_sum": 0.0,
                    "cost_per_hour_sum": 0.0,
                    "evidence_source": normalized.evidence_source,
                    "count": 0.0,
                },
            )
            bucket["manual_minutes_sum"] = float(bucket["manual_minutes_sum"]) + normalized.manual_minutes_per_request
            bucket["digital_minutes_sum"] = float(bucket["digital_minutes_sum"]) + normalized.digital_minutes_per_request
            bucket["cost_per_hour_sum"] = float(bucket["cost_per_hour_sum"]) + normalized.cost_per_hour
            bucket["count"] = float(bucket["count"]) + 1.0
            step_request_records[key].append(record)
            if key not in seen_keys:
                step_coverage[key] += 1
                seen_keys.add(key)

    coverage_rate = records_with_steps / max(1, len(request_list))
    if coverage_rate < 0.6 or not grouped:
        return None

    methodology = "Реальные шаги работы взяты из metadata.process_steps и усреднены по похожим обращениям."
    overall_source_trace = _build_process_source_trace(
        trace_id="process_source:observed_metadata",
        source_kind="observed_metadata",
        title="Откуда взят расчёт шагов работы",
        description="Расчёт собран по реальным шагам работы, которые были указаны в данных.",
        methodology=methodology,
        related_requests=_unique_request_traces(observed_request_records),
    )
    steps: list[ProcessStepEstimate] = []
    for key, bucket in grouped.items():
        count = max(1.0, float(bucket["count"]))
        manual_minutes = float(bucket["manual_minutes_sum"]) / max(1, len(request_list))
        digital_minutes = float(bucket["digital_minutes_sum"]) / max(1, len(request_list))
        cost_per_hour = float(bucket["cost_per_hour_sum"]) / count
        steps.append(
            ProcessStepEstimate(
                step_id=key[0],
                step_name=key[1],
                owner_role=key[2],
                evidence_source=str(bucket["evidence_source"]),
                manual_minutes_per_request=round(manual_minutes, 2),
                digital_minutes_per_request=round(digital_minutes, 2),
                minutes_saved_per_request=round(max(0.0, manual_minutes - digital_minutes), 2),
                cost_per_hour=round(cost_per_hour, 2),
                manual_cost_per_request=round(cost_per_hour * manual_minutes / 60.0, 2),
                digital_cost_per_request=round(cost_per_hour * digital_minutes / 60.0, 2),
                coverage_share=round(step_coverage[key] / max(1, len(request_list)), 3),
                source_trace=_build_process_source_trace(
                    trace_id=f"process_step_source:{key[0]}",
                    source_kind="observed_metadata",
                    title=f"Откуда взят шаг «{key[1]}»",
                    description="Этот шаг взят из реальных шагов работы в данных.",
                    methodology=methodology,
                    related_requests=_unique_request_traces(step_request_records[key]),
                    step_name=key[1],
                    owner_role=key[2],
                ),
            )
        )

    return _compose_process_cost_model(
        source="observed_metadata",
        methodology=methodology,
        steps=steps,
        source_trace=overall_source_trace,
    )


def build_proxy_process_cost_model(
    cluster_label: str,
    segment: str,
    domain: str,
    requests: Iterable[RequestRecord],
) -> ProcessCostModel:
    template_steps = list(PROXY_STEP_TEMPLATES.get(cluster_label, PROXY_STEP_TEMPLATES["ambiguous"]))
    template_steps.extend(DOMAIN_EXTRA_STEPS.get(domain, ()))
    minute_multiplier = SEGMENT_MINUTE_MULTIPLIER.get(segment, 1.05) * DOMAIN_MINUTE_MULTIPLIER.get(domain, 1.0)
    request_list = list(requests)
    methodology = (
        "В самих данных нет явных шагов работы, поэтому система взяла понятный типовой маршрут "
        "и применила его к найденным обращениям."
    )
    overall_source_trace = _build_process_source_trace(
        trace_id="process_source:proxy_blueprint",
        source_kind="proxy_blueprint",
        title="Откуда взят расчёт шагов работы",
        description="В данных не было явных шагов работы. Поэтому система использовала типовой маршрут и привязала его к реальным обращениям ниже.",
        methodology=methodology,
        related_requests=_unique_request_traces(request_list),
    )
    steps: list[ProcessStepEstimate] = []

    for template in template_steps:
        owner_role = str(template["owner_role"])
        manual_minutes = round(float(template["manual_minutes"]) * minute_multiplier, 2)
        digital_base = float(
            template.get("digital_minutes") or manual_minutes * PROXY_DIGITAL_REDUCTION.get(cluster_label, 0.42)
        )
        digital_minutes = round(min(manual_minutes, digital_base * max(0.92, minute_multiplier * 0.82)), 2)
        cost_per_hour = _role_cost(owner_role)
        steps.append(
            ProcessStepEstimate(
                step_id=str(template["step_id"]),
                step_name=str(template["step_name"]),
                owner_role=owner_role,
                evidence_source="proxy_blueprint",
                manual_minutes_per_request=manual_minutes,
                digital_minutes_per_request=digital_minutes,
                minutes_saved_per_request=round(max(0.0, manual_minutes - digital_minutes), 2),
                cost_per_hour=round(cost_per_hour, 2),
                manual_cost_per_request=round(cost_per_hour * manual_minutes / 60.0, 2),
                digital_cost_per_request=round(cost_per_hour * digital_minutes / 60.0, 2),
                coverage_share=1.0,
                source_trace=_build_process_source_trace(
                    trace_id=f"process_step_source:{template['step_id']}",
                    source_kind="proxy_blueprint",
                    title=f"Откуда взят шаг «{template['step_name']}»",
                    description="Это типовой шаг. Он показан для реальных обращений ниже, потому что в данных не было явного списка шагов работы.",
                    methodology=methodology,
                    related_requests=_unique_request_traces(request_list),
                    step_name=str(template["step_name"]),
                    owner_role=owner_role,
                ),
            )
        )

    return _compose_process_cost_model(
        source="proxy_blueprint",
        methodology=methodology,
        steps=steps,
        source_trace=overall_source_trace,
    )


def build_process_cost_model(
    requests: Iterable[RequestRecord],
    *,
    cluster_label: str,
    segment: str,
    domain: str,
) -> ProcessCostModel:
    request_list = list(requests)
    observed = _build_observed_process_cost_model(request_list, cluster_label=cluster_label)
    if observed is not None:
        return observed
    return build_proxy_process_cost_model(
        cluster_label=cluster_label,
        segment=segment,
        domain=domain,
        requests=request_list,
    )
