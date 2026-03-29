from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class SourceReference:
    reference_id: str
    reference_type: str
    title: str
    url: str | None = None
    archive_path: str | None = None
    source_locator: str | None = None
    published_at: str | None = None
    captured_at: str | None = None
    excerpt: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class IntentPrototype:
    title: str
    source_theme_name: str | None = None
    request_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class IntentPrediction:
    intent_id: str
    intent_name: str
    predicted_service_name: str
    description: str
    split_reason: str
    split_method: str
    intent_model_version: str
    ai_reason: str
    prototype_titles: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EmbeddingBackend:
    backend_name: str
    model_path: str
    embedding_dim: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class IntentClassifierArtifact:
    model_version: str
    model_path: str
    embedding_backend: str
    label_count: int
    lexical_feature_count: int
    confidence_threshold: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class NumericSourceInput:
    label: str
    value: float | int | str
    unit: str
    source_refs: tuple[SourceReference, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "value": self.value,
            "unit": self.unit,
            "source_refs": [item.to_dict() for item in self.source_refs],
        }


@dataclass(frozen=True)
class NumericTrace:
    trace_id: str
    title: str
    value: float | int | str
    display_value: str
    formula: str
    substitution: str
    explanation: str
    source_inputs: tuple[NumericSourceInput, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "title": self.title,
            "value": self.value,
            "display_value": self.display_value,
            "formula": self.formula,
            "substitution": self.substitution,
            "explanation": self.explanation,
            "source_inputs": [item.to_dict() for item in self.source_inputs],
        }


@dataclass(frozen=True)
class SourceManifestRecord:
    reference_id: str
    reference_type: str
    title: str
    url: str | None = None
    archive_path: str | None = None
    source_locator: str | None = None
    published_at: str | None = None
    captured_at: str | None = None
    excerpt: str | None = None

    def to_source_reference(self) -> SourceReference:
        return SourceReference(
            reference_id=self.reference_id,
            reference_type=self.reference_type,
            title=self.title,
            url=self.url,
            archive_path=self.archive_path,
            source_locator=self.source_locator,
            published_at=self.published_at,
            captured_at=self.captured_at,
            excerpt=self.excerpt,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AppealIngestRecord:
    external_case_id: str
    submitted_at: str
    agency_code: str
    agency_name: str
    applicant_type: str
    channel: str
    theme: str | None
    status: str
    due_at: str | None
    title: str
    body: str
    has_attachments: bool
    attachment_count: int = 0
    attachment_types: tuple[str, ...] = field(default_factory=tuple)
    source_system: str = "eOtinish"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SanitizedAppealRecord:
    request_id: str
    title: str
    body: str
    submitted_at: str
    agency: str
    domain: str
    channel: str
    segment: str
    route_type: str
    source_url: str
    theme_id: str | None = None
    expected_label: str | None = None
    external_case_hash: str | None = None
    agency_code: str | None = None
    applicant_type: str | None = None
    status: str | None = None
    due_at: str | None = None
    has_attachments: bool = False
    attachment_count: int = 0
    attachment_types: tuple[str, ...] = field(default_factory=tuple)
    source_system: str = "seed_demo"
    ingest_source: str = "seed_demo"
    redaction_flags: tuple[str, ...] = field(default_factory=tuple)
    job_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def case_hash(self) -> str:
        return self.request_id

    @property
    def agency_name(self) -> str:
        return self.agency

    def combined_text(self) -> str:
        return f"{self.title}. {self.body}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RequestRecord(SanitizedAppealRecord):
    pass


@dataclass(frozen=True)
class ServiceCatalogItem:
    service_id: str
    name: str
    audience: str
    owner: str
    domain: str
    description: str
    keywords: tuple[str, ...]
    source_url: str = ""
    source_trace: dict[str, Any] = field(default_factory=dict)

    def search_text(self) -> str:
        return f"{self.name}. {self.description}. {' '.join(self.keywords)}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RecommendationExport:
    candidate_id: str
    cluster_name: str
    owner_suggestion: str
    volume: int
    median_response_days: int
    matched_service_count: int
    source_case_hashes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class IntegrationJob:
    job_id: str
    mode: str
    source_system: str
    actor: str
    status: str
    total_records: int
    accepted_records: int
    rejected_records: int
    redacted_records: int
    deduped_records: int
    artifact_version: str
    input_filename: str | None = None
    error_message: str | None = None
    created_at: str | None = None
    completed_at: str | None = None

    @property
    def requested_by(self) -> str:
        return self.actor

    @property
    def input_record_count(self) -> int:
        return self.total_records

    @property
    def accepted_count(self) -> int:
        return self.accepted_records

    @property
    def rejected_count(self) -> int:
        return self.rejected_records

    @property
    def redaction_count(self) -> int:
        return self.redacted_records

    @property
    def summary_version(self) -> str:
        return self.artifact_version

    @property
    def error_messages(self) -> tuple[str, ...]:
        return (self.error_message,) if self.error_message else ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "IntegrationJob":
        return cls(
            job_id=str(payload["job_id"]),
            mode=str(payload["mode"]),
            source_system=str(payload["source_system"]),
            actor=str(payload.get("actor") or payload.get("requested_by") or "system"),
            status=str(payload["status"]),
            total_records=int(payload.get("total_records") or payload.get("input_record_count") or 0),
            accepted_records=int(payload.get("accepted_records") or payload.get("accepted_count") or 0),
            rejected_records=int(payload.get("rejected_records") or payload.get("rejected_count") or 0),
            redacted_records=int(payload.get("redacted_records") or payload.get("redaction_count") or 0),
            deduped_records=int(payload.get("deduped_records") or payload.get("accepted_records") or payload.get("accepted_count") or 0),
            artifact_version=str(payload.get("artifact_version") or payload.get("summary_version") or "unknown"),
            input_filename=str(payload["input_filename"]) if payload.get("input_filename") else None,
            error_message=str(payload["error_message"]) if payload.get("error_message") else None,
            created_at=str(payload["created_at"]) if payload.get("created_at") else None,
            completed_at=str(payload["completed_at"]) if payload.get("completed_at") else None,
        )


@dataclass(frozen=True)
class AuditEvent:
    event_id: str
    job_id: str
    event_type: str
    actor: str
    payload: dict[str, Any]
    created_at: str

    @property
    def details(self) -> dict[str, Any]:
        return self.payload

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "AuditEvent":
        return cls(
            event_id=str(payload["event_id"]),
            job_id=str(payload["job_id"]),
            event_type=str(payload["event_type"]),
            actor=str(payload["actor"]),
            payload=dict(payload.get("payload") or payload.get("details") or {}),
            created_at=str(payload["created_at"]),
        )


@dataclass(frozen=True)
class DailyInputSource:
    source_type: str
    source_id: str
    location: str
    record_count: int = 0
    collected_for_date: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "DailyInputSource":
        return cls(
            source_type=str(payload["source_type"]),
            source_id=str(payload["source_id"]),
            location=str(payload["location"]),
            record_count=int(payload.get("record_count") or 0),
            collected_for_date=str(payload["collected_for_date"]) if payload.get("collected_for_date") else None,
            metadata=dict(payload.get("metadata") or {}),
        )


@dataclass(frozen=True)
class MonitoringRun:
    run_id: str
    job_id: str
    run_date: str
    window_start: str
    window_end: str
    input_mode: str
    source_count: int
    new_record_count: int
    window_record_count: int
    status: str
    created_at: str
    completed_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "MonitoringRun":
        return cls(
            run_id=str(payload["run_id"]),
            job_id=str(payload["job_id"]),
            run_date=str(payload["run_date"]),
            window_start=str(payload["window_start"]),
            window_end=str(payload["window_end"]),
            input_mode=str(payload["input_mode"]),
            source_count=int(payload.get("source_count") or 0),
            new_record_count=int(payload.get("new_record_count") or 0),
            window_record_count=int(payload.get("window_record_count") or 0),
            status=str(payload["status"]),
            created_at=str(payload["created_at"]),
            completed_at=str(payload["completed_at"]) if payload.get("completed_at") else None,
        )


@dataclass(frozen=True)
class DailyServiceSignal:
    candidate_id: str
    future_service_name: str
    list_type: str
    change_status: str
    previous_rank: int | None
    current_rank: int | None
    first_seen_at: str | None
    last_seen_at: str | None
    volume: int
    answered_request_count: int
    distinct_agency_count: int
    median_response_days: float | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "DailyServiceSignal":
        return cls(
            candidate_id=str(payload["candidate_id"]),
            future_service_name=str(payload["future_service_name"]),
            list_type=str(payload.get("list_type") or "stable_service"),
            change_status=str(payload["change_status"]),
            previous_rank=int(payload["previous_rank"]) if payload.get("previous_rank") is not None else None,
            current_rank=int(payload["current_rank"]) if payload.get("current_rank") is not None else None,
            first_seen_at=str(payload["first_seen_at"]) if payload.get("first_seen_at") else None,
            last_seen_at=str(payload["last_seen_at"]) if payload.get("last_seen_at") else None,
            volume=int(payload.get("volume") or 0),
            answered_request_count=int(payload.get("answered_request_count") or 0),
            distinct_agency_count=int(payload.get("distinct_agency_count") or 0),
            median_response_days=float(payload["median_response_days"]) if payload.get("median_response_days") is not None else None,
        )


@dataclass(frozen=True)
class DailyMonitoringReport:
    run_id: str
    run_date: str
    window_start: str
    window_end: str
    new_record_count: int
    window_record_count: int
    new_services: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    changed_services: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    resolved_or_faded: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    services: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    input_sources: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    created_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "DailyMonitoringReport":
        return cls(
            run_id=str(payload["run_id"]),
            run_date=str(payload["run_date"]),
            window_start=str(payload["window_start"]),
            window_end=str(payload["window_end"]),
            new_record_count=int(payload.get("new_record_count") or 0),
            window_record_count=int(payload.get("window_record_count") or 0),
            new_services=tuple(dict(item) for item in payload.get("new_services") or ()),
            changed_services=tuple(dict(item) for item in payload.get("changed_services") or ()),
            resolved_or_faded=tuple(dict(item) for item in payload.get("resolved_or_faded") or ()),
            services=tuple(dict(item) for item in payload.get("services") or ()),
            input_sources=tuple(dict(item) for item in payload.get("input_sources") or ()),
            created_at=str(payload["created_at"]) if payload.get("created_at") else None,
        )
