from __future__ import annotations

import csv
import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .seed_data import load_seed_requests
from .text import classify_segment, infer_manual_route
from .types import AppealIngestRecord, AuditEvent, SanitizedAppealRecord

CHANNEL_MAP = {
    "portal": "portal",
    "egov": "portal",
    "web": "portal",
    "mobile": "mobile_app",
    "app": "mobile_app",
    "callcenter": "call_center",
    "call_center": "call_center",
    "dialog.egov.kz": "open_dialog",
    "open_dialog": "open_dialog",
}

STATUS_MAP = {
    "new": "new",
    "новое": "new",
    "registered": "registered",
    "зарегистрировано": "registered",
    "in review": "in_review",
    "in_review": "in_review",
    "в работе": "in_review",
    "processing": "in_review",
    "resolved": "resolved",
    "исполнено": "resolved",
    "closed": "closed",
    "закрыто": "closed",
}

DOMAIN_MAP = {
    "education": "education",
    "healthcare": "healthcare",
    "health": "healthcare",
    "social": "social",
    "justice": "justice",
    "migration": "migration",
    "business": "business",
    "licensing": "licensing",
    "land": "land",
    "transport": "transport",
    "digital": "digital",
}

EMAIL_RE = re.compile(r"(?i)\b[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}\b")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?7|8)[\s\-()]*(?:\d[\s\-()]*){10,11}(?!\d)")
ID_RE = re.compile(r"\b\d{12}\b")
ADDRESS_RE = re.compile(
    r"(?iu)\b(?:ул\.?|улица|проспект|пр-т|микрорайон|мкр\.?)\s+[^,.;\n]+(?:\s+(?:дом|д\.)\s*\d+)?(?:\s*,?\s*(?:кв\.|квартира)\s*\d+)?"
)
NAME_CONTEXT_RE = re.compile(
    r"(?iu)\b(?:меня зовут|мое имя|моё имя|фио|заявитель)\s*[:\-]?\s*([А-ЯЁ][а-яё]+(?:\s+[А-ЯЁ][а-яё]+){1,2})"
)
PUBLIC_SOURCE_DOMAINS = {"dialog.egov.kz", "adilet.zan.kz", "data.egov.kz", "egov.kz"}


@dataclass(frozen=True)
class RejectedRecord:
    external_case_id: str | None
    reason: str

    def to_dict(self) -> dict[str, str | None]:
        return {"external_case_id": self.external_case_id, "reason": self.reason}


@dataclass(frozen=True)
class SanitizationResult:
    accepted_records: list[SanitizedAppealRecord]
    rejected_records: list[RejectedRecord]
    audit_events: list[AuditEvent]
    redacted_record_count: int


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def normalize_channel(value: str | None) -> str:
    normalized = (value or "portal").strip().lower()
    return CHANNEL_MAP.get(normalized, normalized or "portal")


def normalize_status(value: str | None) -> str:
    normalized = (value or "new").strip().lower()
    return STATUS_MAP.get(normalized, normalized.replace(" ", "_"))


def normalize_applicant_type(value: str | None, title: str, body: str) -> str:
    normalized = (value or "").strip().lower()
    if normalized in {"organization", "org", "company", "business", "b2b"}:
        return "B2B"
    if normalized in {"individual", "person", "citizen", "b2c"}:
        return "B2C"
    return classify_segment(f"{title} {body}")


def infer_domain(theme: str | None, title: str, body: str, metadata: dict[str, Any]) -> str:
    if metadata.get("domain"):
        return str(metadata["domain"])
    normalized_theme = (theme or "").strip().lower()
    if normalized_theme in DOMAIN_MAP:
        return DOMAIN_MAP[normalized_theme]
    combined = f"{title} {body}".lower()
    if any(token in combined for token in ("сад", "школ", "образован")):
        return "education"
    if any(token in combined for token in ("поликлин", "врач", "мед")):
        return "healthcare"
    if any(token in combined for token in ("пособ", "льгот", "выплат")):
        return "social"
    if any(token in combined for token in ("лиценз", "ип", "бизнес", "касса")):
        return "business"
    return "justice"


def hash_case_id(external_case_id: str) -> str:
    digest = hashlib.sha256(external_case_id.encode("utf-8")).hexdigest()[:16]
    return f"case-{digest}"


def is_safe_public_source_url(value: str | None) -> bool:
    if not value:
        return False
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"}:
        return False
    hostname = (parsed.hostname or "").lower()
    return any(hostname == domain or hostname.endswith(f".{domain}") for domain in PUBLIC_SOURCE_DOMAINS)


def sanitize_source_reference(
    *,
    source_system: str,
    external_case_hash: str,
    metadata: dict[str, Any],
) -> tuple[str, str, bool]:
    raw_source_url = (
        metadata.get("source_url")
        or metadata.get("record_url")
        or metadata.get("case_url")
    )
    if is_safe_public_source_url(str(raw_source_url) if raw_source_url else None):
        safe_url = str(raw_source_url)
        return safe_url, str(metadata.get("source_locator") or safe_url), True
    return (
        f"{source_system.lower()}://{external_case_hash}",
        f"{source_system} > {external_case_hash}",
        False,
    )


def redact_text(text: str) -> tuple[str, tuple[str, ...]]:
    redaction_flags: set[str] = set()
    redacted = text

    if EMAIL_RE.search(redacted):
        redacted = EMAIL_RE.sub("[EMAIL_REDACTED]", redacted)
        redaction_flags.add("email")
    if PHONE_RE.search(redacted):
        redacted = PHONE_RE.sub("[PHONE_REDACTED]", redacted)
        redaction_flags.add("phone")
    if ID_RE.search(redacted):
        redacted = ID_RE.sub("[ID_REDACTED]", redacted)
        redaction_flags.add("id_number")
    if ADDRESS_RE.search(redacted):
        redacted = ADDRESS_RE.sub("[ADDRESS_REDACTED]", redacted)
        redaction_flags.add("address")
    if NAME_CONTEXT_RE.search(redacted):
        redacted = NAME_CONTEXT_RE.sub(lambda match: redacted_name_prefix(match.group(0)), redacted)
        redaction_flags.add("person_name")

    return redacted, tuple(sorted(redaction_flags))


def redacted_name_prefix(text: str) -> str:
    prefix = text.split()[0:2]
    return " ".join(prefix) + " [PERSON_REDACTED]"


def _coerce_attachment_types(value: Any) -> tuple[str, ...]:
    if value is None:
        return tuple()
    if isinstance(value, str):
        cleaned = [item.strip() for item in value.split(",") if item.strip()]
        return tuple(cleaned)
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return tuple()


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _record_from_mapping(raw: dict[str, Any]) -> AppealIngestRecord:
    metadata = {
        **dict(raw.get("metadata") or {}),
    }
    for key in ("source_url", "record_url", "case_url", "source_locator", "process_steps", "processing_profile"):
        if raw.get(key) is not None and key not in metadata:
            metadata[key] = raw.get(key)
    attachment_types = _coerce_attachment_types(raw.get("attachment_types"))
    attachment_count = int(raw.get("attachment_count") or len(attachment_types))
    has_attachments = _to_bool(raw.get("has_attachments")) or attachment_count > 0
    return AppealIngestRecord(
        external_case_id=str(raw.get("external_case_id") or raw.get("case_id") or "").strip(),
        submitted_at=str(raw.get("submitted_at") or "").strip(),
        agency_code=str(raw.get("agency_code") or "").strip(),
        agency_name=str(raw.get("agency_name") or raw.get("agency") or "").strip(),
        applicant_type=normalize_applicant_type(raw.get("applicant_type"), str(raw.get("title") or ""), str(raw.get("body") or "")),
        channel=normalize_channel(raw.get("channel")),
        theme=str(raw.get("theme") or "").strip() or None,
        status=normalize_status(raw.get("status")),
        due_at=str(raw.get("due_at")).strip() if raw.get("due_at") else None,
        title=str(raw.get("title") or "").strip(),
        body=str(raw.get("body") or "").strip(),
        has_attachments=has_attachments,
        attachment_count=attachment_count,
        attachment_types=attachment_types,
        source_system=str(raw.get("source_system") or "eOtinish").strip(),
        metadata=metadata,
    )


def parse_batch_bytes(payload: bytes, filename: str) -> list[AppealIngestRecord]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".json":
        decoded = json.loads(payload.decode("utf-8"))
        if isinstance(decoded, dict):
            items = decoded.get("records") or decoded.get("items") or []
        else:
            items = decoded
        if not isinstance(items, list):
            raise ValueError("JSON-пакет должен содержать список записей.")
        return [_record_from_mapping(dict(item)) for item in items]
    if suffix == ".csv":
        text = payload.decode("utf-8-sig")
        reader = csv.DictReader(StringIO(text))
        return [_record_from_mapping(dict(row)) for row in reader]
    raise ValueError("Поддерживаются только файлы .json и .csv.")


def load_seed_demo_batch() -> list[AppealIngestRecord]:
    records: list[AppealIngestRecord] = []
    for request in load_seed_requests():
        records.append(
            AppealIngestRecord(
                external_case_id=request.request_id,
                submitted_at=request.submitted_at,
                agency_code=request.agency[:12].upper().replace(" ", "_"),
                agency_name=request.agency,
                applicant_type=request.segment,
                channel=request.channel,
                theme=request.theme_id or request.domain,
                status="resolved",
                due_at=None,
                title=request.title,
                body=request.body,
                has_attachments=False,
                attachment_count=0,
                attachment_types=tuple(),
                source_system="dialog.egov.kz",
                metadata={
                    "domain": request.domain,
                    "route_type": request.route_type,
                    "source_url": request.source_url,
                    "expected_label": request.expected_label,
                    "theme_id": request.theme_id,
                    "source_reference_id": request.metadata.get("source_reference_id"),
                    "archive_path": request.metadata.get("archive_path"),
                    "source_locator": request.metadata.get("source_locator"),
                    "published_at": request.metadata.get("published_at"),
                    "captured_at": request.metadata.get("captured_at"),
                    "theme_name": request.metadata.get("theme_name"),
                    "gap_type": request.metadata.get("gap_type"),
                    "owner_suggestion": request.metadata.get("owner_suggestion"),
                    "digital_service_concept": request.metadata.get("digital_service_concept"),
                    "explanation": request.metadata.get("explanation"),
                    "question_date": request.metadata.get("question_date"),
                    "answer_date": request.metadata.get("answer_date"),
                    "has_answer": request.metadata.get("has_answer"),
                    "agency_person": request.metadata.get("agency_person"),
                    "category": request.metadata.get("category"),
                },
            )
        )
    return records


def sanitize_records(
    records: list[AppealIngestRecord],
    actor: str,
    job_id: str | None = None,
) -> SanitizationResult:
    accepted: list[SanitizedAppealRecord] = []
    rejected: list[RejectedRecord] = []
    audit_events: list[AuditEvent] = [
        AuditEvent(
            event_id=str(uuid.uuid4()),
            job_id=job_id or "preview",
            event_type="intake_started",
            actor=actor,
            payload={"record_count": len(records)},
            created_at=utc_now(),
        )
    ]
    redacted_record_count = 0

    for raw in records:
        if not raw.external_case_id:
            rejected.append(RejectedRecord(external_case_id=None, reason="missing_external_case_id"))
            continue
        if not raw.title and not raw.body:
            rejected.append(RejectedRecord(external_case_id=raw.external_case_id, reason="missing_title_and_body"))
            continue

        title, title_flags = redact_text(raw.title)
        body, body_flags = redact_text(raw.body)
        redaction_flags = tuple(sorted(set(title_flags).union(body_flags)))
        if redaction_flags:
            redacted_record_count += 1

        external_case_hash = hash_case_id(raw.external_case_id)
        domain = infer_domain(raw.theme, title, body, raw.metadata)
        route_type = str(raw.metadata.get("route_type") or ("manual" if infer_manual_route(f"{title} {body}") else "existing"))
        source_url, source_locator, has_direct_source_link = sanitize_source_reference(
            source_system=raw.source_system,
            external_case_hash=external_case_hash,
            metadata=raw.metadata,
        )
        theme_id = str(raw.metadata.get("theme_id") or raw.theme or domain)
        expected_label = str(raw.metadata.get("expected_label")) if raw.metadata.get("expected_label") else None
        safe_metadata = {
            key: value
            for key, value in raw.metadata.items()
            if key not in {"source_url", "record_url", "case_url", "source_locator"}
        }

        accepted.append(
            SanitizedAppealRecord(
                request_id=external_case_hash,
                title=title,
                body=body,
                submitted_at=raw.submitted_at,
                agency=raw.agency_name,
                domain=domain,
                channel=raw.channel,
                segment=raw.applicant_type,
                route_type=route_type,
                source_url=source_url,
                theme_id=theme_id,
                expected_label=expected_label,
                external_case_hash=external_case_hash,
                agency_code=raw.agency_code,
                applicant_type=raw.applicant_type,
                status=raw.status,
                due_at=raw.due_at,
                has_attachments=raw.has_attachments,
                attachment_count=raw.attachment_count,
                attachment_types=raw.attachment_types,
                source_system=raw.source_system,
                ingest_source=raw.source_system,
                redaction_flags=redaction_flags,
                job_id=job_id,
                metadata={
                    "theme": raw.theme,
                    **safe_metadata,
                    "source_locator": source_locator,
                    "has_direct_source_link": has_direct_source_link,
                },
            )
        )

    audit_events.append(
        AuditEvent(
            event_id=str(uuid.uuid4()),
            job_id=job_id or "preview",
            event_type="intake_completed",
            actor=actor,
            payload={
                "accepted_records": len(accepted),
                "rejected_records": len(rejected),
                "redacted_records": redacted_record_count,
            },
            created_at=utc_now(),
        )
    )
    return SanitizationResult(
        accepted_records=accepted,
        rejected_records=rejected,
        audit_events=audit_events,
        redacted_record_count=redacted_record_count,
    )
