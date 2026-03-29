from __future__ import annotations

from .types import ClusterCandidate, PriorityRecommendation, ProcessCostModel, ProcessStepEstimate, RoiScenario

IMPLEMENTATION_COST_BASE = {"hidden": 2_800_000.0, "partial": 1_450_000.0, "ambiguous": 950_000.0}
CITIZEN_MINUTES_BASE = {"B2C": 42.0, "B2B": 58.0, "Mixed": 50.0}
PROXY_SCALING_FACTOR = {"B2C": 420, "B2B": 260, "Mixed": 320}
FALLBACK_PROCESS_BASE = {
    "B2C": {"manual_minutes": 24.0, "digital_minutes": 7.0, "cost_per_hour": 4200.0},
    "B2B": {"manual_minutes": 33.0, "digital_minutes": 9.0, "cost_per_hour": 4700.0},
    "Mixed": {"manual_minutes": 28.0, "digital_minutes": 8.0, "cost_per_hour": 4450.0},
}


def _fallback_process_cost_model(segment: str) -> ProcessCostModel:
    profile = FALLBACK_PROCESS_BASE.get(segment, FALLBACK_PROCESS_BASE["Mixed"])
    step = ProcessStepEstimate(
        step_id="fallback_manual_route",
        step_name="Усредненный ручной маршрут обработки",
        owner_role="Профильный специалист",
        evidence_source="legacy_proxy",
        manual_minutes_per_request=profile["manual_minutes"],
        digital_minutes_per_request=profile["digital_minutes"],
        minutes_saved_per_request=round(profile["manual_minutes"] - profile["digital_minutes"], 2),
        cost_per_hour=profile["cost_per_hour"],
        manual_cost_per_request=round(profile["cost_per_hour"] * profile["manual_minutes"] / 60.0, 2),
        digital_cost_per_request=round(profile["cost_per_hour"] * profile["digital_minutes"] / 60.0, 2),
        coverage_share=1.0,
    )
    return ProcessCostModel(
        source="legacy_proxy",
        methodology="Резервный профиль на основе прежних средних допущений по трудозатратам.",
        steps=(step,),
        manual_employee_minutes_per_request=profile["manual_minutes"],
        digital_employee_minutes_per_request=profile["digital_minutes"],
        employee_minutes_saved_per_request=round(profile["manual_minutes"] - profile["digital_minutes"], 2),
        manual_cost_per_request=step.manual_cost_per_request,
        digital_cost_per_request=step.digital_cost_per_request,
    )


def estimate_recommendation(candidate: ClusterCandidate, annualization_factor: int | None = None, rank: int = 1) -> PriorityRecommendation:
    segment = candidate.segment_mix
    annualized_volume = candidate.volume * (annualization_factor or PROXY_SCALING_FACTOR.get(segment, 200))
    process_cost_model = candidate.process_cost_model or _fallback_process_cost_model(segment)
    manual_cost = process_cost_model.manual_cost_per_request
    digital_cost = process_cost_model.digital_cost_per_request
    implementation_cost = IMPLEMENTATION_COST_BASE.get(candidate.cluster_label, 1_200_000.0)
    delta_cost = manual_cost - digital_cost
    annual_employee_hours_current = annualized_volume * process_cost_model.manual_employee_minutes_per_request / 60
    employee_hours_saved = annualized_volume * process_cost_model.employee_minutes_saved_per_request / 60

    low = annualized_volume * delta_cost * 0.65 - implementation_cost * 1.15
    base = annualized_volume * delta_cost - implementation_cost
    high = annualized_volume * delta_cost * 1.25 - implementation_cost * 0.90
    citizen_hours_saved = annualized_volume * CITIZEN_MINUTES_BASE.get(segment, 45.0) / 60

    return PriorityRecommendation(
        rank=rank,
        candidate_id=candidate.candidate_id,
        cluster_name=candidate.cluster_name,
        cluster_label=candidate.cluster_label,
        owner_suggestion=candidate.owner_suggestion,
        domain=candidate.domain,
        volume=candidate.volume,
        annualized_volume=annualized_volume,
        roi=RoiScenario(low=round(low, 2), base=round(base, 2), high=round(high, 2)),
        citizen_hours_saved=round(citizen_hours_saved, 2),
        current_manual_cost_per_request=manual_cost,
        digital_cost_per_request=digital_cost,
        implementation_cost=implementation_cost,
        confidence_score=candidate.confidence_score,
        hidden_score=candidate.hidden_score,
        explanation=candidate.explanation,
        annual_employee_hours_current=round(annual_employee_hours_current, 2),
        employee_hours_saved=round(employee_hours_saved, 2),
        manual_employee_minutes_per_request=process_cost_model.manual_employee_minutes_per_request,
        digital_employee_minutes_per_request=process_cost_model.digital_employee_minutes_per_request,
        employee_minutes_saved_per_request=process_cost_model.employee_minutes_saved_per_request,
        process_cost_model=process_cost_model,
        source_case_hashes=candidate.source_case_hashes,
    )


def rank_recommendations(candidates: list[ClusterCandidate], top_n: int = 5) -> list[PriorityRecommendation]:
    prioritized_candidates = [
        candidate
        for candidate in candidates
        if candidate.cluster_label == "hidden"
        or (
            candidate.cluster_label == "partial"
            and (candidate.manual_share >= 0.60 or candidate.service_gap_score >= 0.80)
        )
    ]
    prioritized_candidates = [
        candidate
        for candidate in prioritized_candidates
        if not (
            (candidate.nearest_service_name == candidate.cluster_name and candidate.hidden_score < 0.90)
            or (
                candidate.cluster_label == "partial"
                and candidate.nearest_service_similarity >= 0.55
                and candidate.manual_share < 0.75
            )
        )
    ]
    prioritized_candidates = sorted(
        prioritized_candidates,
        key=lambda item: (
            estimate_recommendation(item).roi.base,
            item.hidden_score,
            item.confidence_score,
        ),
        reverse=True,
    )
    selected: list[ClusterCandidate] = []
    remaining = list(prioritized_candidates)

    def pick_segment(segment: str, limit: int) -> None:
        nonlocal remaining
        segment_items = [candidate for candidate in remaining if candidate.segment_mix == segment][:limit]
        selected.extend(segment_items)
        taken = {candidate.candidate_id for candidate in segment_items}
        remaining = [candidate for candidate in remaining if candidate.candidate_id not in taken]

    pick_segment("B2C", 2)
    pick_segment("B2B", 1)
    for candidate in remaining:
        if len(selected) >= top_n:
            break
        selected.append(candidate)

    recommendations = [estimate_recommendation(candidate, rank=index + 1) for index, candidate in enumerate(selected[:top_n])]
    reranked: list[PriorityRecommendation] = []
    for index, recommendation in enumerate(recommendations, start=1):
        reranked.append(
            PriorityRecommendation(
                rank=index,
                candidate_id=recommendation.candidate_id,
                cluster_name=recommendation.cluster_name,
                cluster_label=recommendation.cluster_label,
                owner_suggestion=recommendation.owner_suggestion,
                domain=recommendation.domain,
                volume=recommendation.volume,
                annualized_volume=recommendation.annualized_volume,
                roi=recommendation.roi,
                citizen_hours_saved=recommendation.citizen_hours_saved,
                current_manual_cost_per_request=recommendation.current_manual_cost_per_request,
                digital_cost_per_request=recommendation.digital_cost_per_request,
                implementation_cost=recommendation.implementation_cost,
                confidence_score=recommendation.confidence_score,
                hidden_score=recommendation.hidden_score,
                explanation=recommendation.explanation,
                annual_employee_hours_current=recommendation.annual_employee_hours_current,
                employee_hours_saved=recommendation.employee_hours_saved,
                manual_employee_minutes_per_request=recommendation.manual_employee_minutes_per_request,
                digital_employee_minutes_per_request=recommendation.digital_employee_minutes_per_request,
                employee_minutes_saved_per_request=recommendation.employee_minutes_saved_per_request,
                process_cost_model=recommendation.process_cost_model,
                source_case_hashes=recommendation.source_case_hashes,
            )
        )
    return reranked
