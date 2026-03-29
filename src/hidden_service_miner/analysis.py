from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
from statistics import median
from typing import Any

from .dates import parse_flexible_date, sort_date_key
from .intent_model import predict_request_intent
from .intent_taxonomy import is_specific_service_name
from .text import classify_segment, cosine_similarity, normalize_text, top_terms
from .types import RequestRecord, ServiceCatalogItem
from .vectorize import TfidfEmbedder, mean_vector


def _request_source_trace(request: RequestRecord) -> dict[str, Any]:
    return {
        "reference_id": str(request.metadata.get("source_reference_id") or request.request_id),
        "reference_type": "public_url" if request.source_url.startswith("http") else "internal_trace",
        "title": request.title,
        "url": request.source_url if request.source_url.startswith("http") else None,
        "archive_path": request.metadata.get("archive_path"),
        "source_locator": request.metadata.get("source_locator"),
        "published_at": request.metadata.get("published_at"),
        "captured_at": request.metadata.get("captured_at"),
        "excerpt": request.body,
    }


def _slug(value: str) -> str:
    cleaned = normalize_text(value).replace(" ", "-").strip("-")
    return cleaned[:48] or "topic"


def _auto_theme_name(requests: tuple[RequestRecord, ...]) -> str:
    top = top_terms((request.combined_text() for request in requests), limit=3)
    return "Тема: " + ", ".join(top) if top else f"Тема: {requests[0].domain}"


def _auto_theme_id(domain: str, theme_name: str, requests: tuple[RequestRecord, ...]) -> str:
    basis = "|".join([domain, theme_name, *sorted(request.request_id for request in requests)])
    return f"auto-{_slug(domain)}-{_slug(theme_name)}-{hashlib.sha1(basis.encode('utf-8')).hexdigest()[:8]}"


def _segment_mix(requests: tuple[RequestRecord, ...]) -> str:
    counts = Counter(request.segment or classify_segment(request.combined_text()) for request in requests)
    return next(iter(counts)) if len(counts) == 1 else "Mixed"


def _make_cluster(
    *,
    coarse_theme_id: str,
    coarse_theme_name: str,
    theme_requests: tuple[RequestRecord, ...],
    vector_lookup: dict[str, dict[str, float]],
    cluster_id: str,
    prediction: Any,
    split_applied: bool,
) -> dict[str, Any]:
    lead = theme_requests[0]
    naming_evidence = tuple(dict.fromkeys([*prediction.prototype_titles, *(request.title for request in theme_requests[:2])]))
    return {
        "cluster_id": cluster_id,
        "theme_id": coarse_theme_id,
        "theme_name": prediction.intent_name,
        "coarse_theme_id": coarse_theme_id,
        "coarse_theme_name": coarse_theme_name,
        "intent_id": prediction.intent_id,
        "intent_name": prediction.intent_name,
        "future_service_name": prediction.predicted_service_name,
        "future_service_description": prediction.description,
        "gap_type": str(lead.metadata.get("gap_type") or "Нужна ручная проверка"),
        "owner_suggestion": str(lead.metadata.get("owner_suggestion") or lead.agency),
        "explanation": f"{prediction.split_reason} Внутри этой услуги собраны обращения только про сценарий: {prediction.intent_name.lower()}.",
        "split_reason": prediction.split_reason,
        "naming_evidence": naming_evidence,
        "mixed_cluster_flag": False,
        "name_is_specific": is_specific_service_name(prediction.predicted_service_name, coarse_theme_name),
        "domain": lead.domain,
        "segment_mix": _segment_mix(theme_requests),
        "requests": theme_requests,
        "top_terms": top_terms(request.combined_text() for request in theme_requests),
        "centroid": mean_vector([vector_lookup[item.request_id] for item in theme_requests]),
        "split_applied": split_applied,
        "split_method": prediction.split_method,
        "intent_model_version": prediction.intent_model_version,
        "ai_reason": prediction.ai_reason,
        "prototype_titles": prediction.prototype_titles,
    }


def _split_theme_into_intents(
    *,
    coarse_theme_id: str,
    coarse_theme_name: str,
    theme_requests: tuple[RequestRecord, ...],
    vector_lookup: dict[str, dict[str, float]],
) -> list[dict[str, Any]]:
    grouped: dict[str, list[RequestRecord]] = defaultdict(list)
    predictions: dict[str, Any] = {}
    for request in theme_requests:
        prediction = predict_request_intent(request, coarse_theme_name)
        predictions[request.request_id] = prediction
        grouped[prediction.intent_id].append(request)
    split_applied = len(grouped) > 1
    clusters: list[dict[str, Any]] = []
    for intent_id, grouped_requests in grouped.items():
        sorted_requests = tuple(sorted(grouped_requests, key=lambda item: sort_date_key(item.submitted_at), reverse=True))
        cluster_id = coarse_theme_id if not split_applied else f"{coarse_theme_id}__{intent_id}"
        clusters.append(
            _make_cluster(
                coarse_theme_id=coarse_theme_id,
                coarse_theme_name=coarse_theme_name,
                theme_requests=sorted_requests,
                vector_lookup=vector_lookup,
                cluster_id=cluster_id,
                prediction=predictions[sorted_requests[0].request_id],
                split_applied=split_applied,
            )
        )
    return clusters


def cluster_requests(requests: list[RequestRecord], similarity_threshold: float = 0.0) -> tuple[list[dict[str, Any]], TfidfEmbedder]:
    embedder = TfidfEmbedder(min_doc_frequency=1)
    vectors = embedder.fit_transform([request.combined_text() for request in requests])
    vector_lookup = {request.request_id: vector for request, vector in zip(requests, vectors, strict=True)}
    grouped: dict[str, list[RequestRecord]] = defaultdict(list)
    unassigned: list[RequestRecord] = []
    for request in requests:
        if request.theme_id:
            grouped[request.theme_id].append(request)
        else:
            unassigned.append(request)
    clusters: list[dict[str, Any]] = []
    for coarse_theme_id, theme_requests in grouped.items():
        sorted_requests = tuple(sorted(theme_requests, key=lambda item: sort_date_key(item.submitted_at), reverse=True))
        coarse_theme_name = str(sorted_requests[0].metadata.get("theme_name") or coarse_theme_id)
        clusters.extend(
            _split_theme_into_intents(
                coarse_theme_id=coarse_theme_id,
                coarse_theme_name=coarse_theme_name,
                theme_requests=sorted_requests,
                vector_lookup=vector_lookup,
            )
        )

    auto_clusters: list[dict[str, Any]] = []
    dynamic_threshold = similarity_threshold or 0.18
    for request in sorted(unassigned, key=lambda item: sort_date_key(item.submitted_at), reverse=True):
        request_vector = vector_lookup[request.request_id]
        best_index = None
        best_score = -1.0
        for index, cluster in enumerate(auto_clusters):
            if cluster["domain"] != request.domain:
                continue
            score = cosine_similarity(request_vector, cluster["centroid"])
            if score > best_score:
                best_index = index
                best_score = score
        if best_index is None or best_score < dynamic_threshold:
            auto_clusters.append({"domain": request.domain, "requests": [request], "centroid": request_vector})
            continue
        cluster = auto_clusters[best_index]
        cluster["requests"] = [*cluster["requests"], request]
        cluster["centroid"] = mean_vector([vector_lookup[item.request_id] for item in cluster["requests"]])

    for cluster in auto_clusters:
        sorted_requests = tuple(sorted(cluster["requests"], key=lambda item: sort_date_key(item.submitted_at), reverse=True))
        coarse_theme_name = _auto_theme_name(sorted_requests)
        coarse_theme_id = _auto_theme_id(cluster["domain"], coarse_theme_name, sorted_requests)
        clusters.extend(
            _split_theme_into_intents(
                coarse_theme_id=coarse_theme_id,
                coarse_theme_name=coarse_theme_name,
                theme_requests=sorted_requests,
                vector_lookup=vector_lookup,
            )
        )

    return sorted(
        clusters,
        key=lambda item: (len(item["requests"]), max(sort_date_key(request.submitted_at) for request in item["requests"]), item["future_service_name"]),
        reverse=True,
    ), embedder


def match_services(clusters: list[dict[str, Any]], catalog: list[ServiceCatalogItem], embedder: TfidfEmbedder) -> dict[str, list[tuple[ServiceCatalogItem, float]]]:
    del embedder
    documents = [
        f"{cluster['future_service_name']}. {cluster['intent_name']}. {cluster['coarse_theme_name']}. {' '.join(cluster['top_terms'])}. {cluster['explanation']}"
        for cluster in clusters
    ] + [service.search_text() for service in catalog]
    search_embedder = TfidfEmbedder(min_doc_frequency=1)
    vectors = search_embedder.fit_transform(documents)
    cluster_vectors = vectors[: len(clusters)]
    service_vectors = vectors[len(clusters):]
    matches: dict[str, list[tuple[ServiceCatalogItem, float]]] = {}
    for cluster, cluster_vector in zip(clusters, cluster_vectors, strict=True):
        scored: list[tuple[ServiceCatalogItem, float]] = []
        for service, service_vector in zip(catalog, service_vectors, strict=True):
            if cluster["segment_mix"] == "B2C" and service.audience not in {"B2C", "Mixed"}:
                continue
            if cluster["segment_mix"] == "B2B" and service.audience not in {"B2B", "Mixed"}:
                continue
            score = _cosine_similarity(cluster_vector, service_vector)
            if score >= 0.08:
                scored.append((service, round(score, 3)))
        matches[cluster["cluster_id"]] = sorted(scored, key=lambda item: item[1], reverse=True)
    return matches


def _cosine_similarity(left: dict[str, float], right: dict[str, float]) -> float:
    common = set(left).intersection(right)
    if not common:
        return 0.0
    numerator = sum(left[key] * right[key] for key in common)
    left_norm = sum(value * value for value in left.values()) ** 0.5
    right_norm = sum(value * value for value in right.values()) ** 0.5
    return 0.0 if left_norm == 0 or right_norm == 0 else numerator / (left_norm * right_norm)


def build_candidates(clusters: list[dict[str, Any]], matches: dict[str, list[tuple[ServiceCatalogItem, float]]]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for cluster in clusters:
        theme_requests = cluster["requests"]
        matched_services = matches.get(cluster["cluster_id"], [])[:2]
        response_days = _response_days(theme_requests)
        representative_requests = tuple(
            {
                "request_id": request.request_id,
                "title": request.title,
                "agency": request.agency,
                "submitted_at": request.submitted_at,
                "question_date": request.metadata.get("question_date") or request.submitted_at,
                "answer_date": request.metadata.get("answer_date"),
                "has_answer": bool(request.metadata.get("has_answer")),
                "snippet": request.body,
                "source_trace": _request_source_trace(request),
            }
            for request in theme_requests[:3]
        )
        matched_service_payload = tuple(
            {"service_id": service.service_id, "name": service.name, "owner": service.owner, "source_trace": dict(service.source_trace)}
            for service, _score in matched_services
        )
        source_case_hashes = tuple(request.external_case_hash or request.request_id for request in theme_requests)
        candidates.append(
            {
                "candidate_id": cluster["cluster_id"],
                "cluster_id": cluster["cluster_id"],
                "cluster_name": cluster["intent_name"],
                "future_service_name": cluster["future_service_name"],
                "future_service_description": cluster["future_service_description"],
                "source_theme_name": cluster["coarse_theme_name"],
                "coarse_theme_name": cluster["coarse_theme_name"],
                "intent_cluster_id": cluster["cluster_id"],
                "intent_name": cluster["intent_name"],
                "cluster_label": cluster["gap_type"],
                "gap_type": cluster["gap_type"],
                "domain": cluster["domain"],
                "segment_mix": cluster["segment_mix"],
                "owner_suggestion": cluster["owner_suggestion"],
                "explanation": cluster["explanation"],
                "volume": len(theme_requests),
                "answered_request_count": sum(1 for request in theme_requests if request.metadata.get("has_answer")),
                "distinct_agency_count": len({request.agency for request in theme_requests}),
                "median_response_days": round(float(median(response_days)), 1) if response_days else None,
                "latest_question_date": max(theme_requests, key=lambda request: sort_date_key(request.submitted_at)).submitted_at,
                "matched_service_count": len(matched_service_payload),
                "matched_services": matched_service_payload,
                "representative_requests": representative_requests,
                "representative_request_ids": tuple(request.request_id for request in theme_requests[:3]),
                "source_case_hashes": source_case_hashes,
                "source_channels": tuple(sorted({request.channel for request in theme_requests})),
                "top_terms": cluster["top_terms"],
                "decision_basis": (
                    "локальная модель сначала делит широкую тему на конкретные сценарии",
                    "ранжирование идет по числу обращений и сроку ответа",
                    "оценка не использует деньги, часы и proxy-коэффициенты",
                ),
                "read_only_notice": "Система только подсказывает и ничего не меняет в государственных системах.",
                "validation_requirements": (
                    "проверить сценарий на большем файле обращений",
                    "уточнить ведомство-владельца конкретного пути",
                    "проверить, можно ли закрыть сценарий доработкой существующей услуги",
                ),
                "source_trace": {"trace_type": "candidate_source", "candidate_id": cluster["cluster_id"], "representative_requests": [request["source_trace"] for request in representative_requests]},
                "source_manifest_refs": tuple(request.metadata.get("source_reference_id") for request in theme_requests if request.metadata.get("source_reference_id")),
                "service_source_refs": tuple(service["source_trace"].get("reference_id") for service in matched_service_payload if service["source_trace"].get("reference_id")),
                "list_type": "candidate",
                "min_support_met": False,
                "mixed_cluster_flag": bool(cluster["mixed_cluster_flag"]),
                "split_reason": cluster["split_reason"],
                "naming_evidence": cluster["naming_evidence"],
                "name_is_specific": bool(cluster["name_is_specific"]),
                "split_method": cluster["split_method"],
                "intent_model_version": cluster["intent_model_version"],
                "ai_reason": cluster["ai_reason"],
                "prototype_titles": cluster["prototype_titles"],
            }
        )
    return candidates


def _response_days(requests: tuple[RequestRecord, ...]) -> list[int]:
    values: list[int] = []
    for request in requests:
        question_date = parse_flexible_date(str(request.metadata.get("question_date") or request.submitted_at))
        answer_date = parse_flexible_date(str(request.metadata.get("answer_date") or ""))
        if question_date and answer_date:
            values.append((answer_date - question_date).days)
    return values
