from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from .config import ROOT_DIR
from .types import RequestRecord, ServiceCatalogItem, SourceReference

PUBLIC_APPEALS_SNAPSHOT_PATH = ROOT_DIR / "samples" / "public_appeals_snapshot.json"
PUBLIC_SOURCES_MANIFEST_PATH = ROOT_DIR / "samples" / "public_sources_manifest.json"

SERVICE_CATALOG = (
    {
        "service_id": "svc-digital-eds",
        "name": "Получение электронной цифровой подписи",
        "audience": "B2C",
        "owner": "МЦРИАП / Gov4C",
        "domain": "digital",
        "description": "Оформление электронной подписи и доступ к цифровым госуслугам.",
        "keywords": ("эцп", "digital id", "цон", "госуслуги", "подпись"),
        "source_reference_id": "service-digital-eds",
    },
    {
        "service_id": "svc-health-clinic",
        "name": "Прикрепление к поликлинике и медицинские обращения",
        "audience": "B2C",
        "owner": "Министерство здравоохранения",
        "domain": "healthcare",
        "description": "Выбор поликлиники и решение типовых вопросов по получению медицинской помощи.",
        "keywords": ("поликлиника", "прикрепление", "врач", "медицинская помощь", "очередь"),
        "source_reference_id": "service-health-clinic",
    },
    {
        "service_id": "svc-education-kindergarten",
        "name": "Очередь и перевод в детский сад",
        "audience": "B2C",
        "owner": "Министерство просвещения / местные акиматы",
        "domain": "education",
        "description": "Постановка ребенка в очередь и решение типовых вопросов по детскому саду.",
        "keywords": ("детский сад", "очередь", "перевод", "ребенок", "образование"),
        "source_reference_id": "service-education-kindergarten",
    },
    {
        "service_id": "svc-social-support",
        "name": "Пособия, опека и социальная помощь",
        "audience": "B2C",
        "owner": "Министерство труда и социальной защиты населения",
        "domain": "social",
        "description": "Оформление пособий и получение ответов по опеке, пенсии и социальной поддержке.",
        "keywords": ("пособие", "опека", "пенсия", "социальная помощь", "инвалидность"),
        "source_reference_id": "service-social-support",
    },
    {
        "service_id": "svc-business-procurement",
        "name": "Госзакупки и регистрация обязательств",
        "audience": "B2B",
        "owner": "Министерство финансов / казначейство",
        "domain": "business",
        "description": "Вопросы по государственным закупкам, обеспечению договора и казначейскому сопровождению.",
        "keywords": ("госзакупки", "казначейство", "договор", "обеспечение", "бюджет"),
        "source_reference_id": "service-business-procurement",
    },
)


def _read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def load_public_sources_manifest() -> dict[str, SourceReference]:
    payload = _read_json(PUBLIC_SOURCES_MANIFEST_PATH)
    return {
        str(item["reference_id"]): SourceReference(
            reference_id=str(item["reference_id"]),
            reference_type=str(item["reference_type"]),
            title=str(item["title"]),
            url=str(item["url"]) if item.get("url") else None,
            archive_path=str(item["archive_path"]) if item.get("archive_path") else None,
            source_locator=str(item["source_locator"]) if item.get("source_locator") else None,
            published_at=str(item["published_at"]) if item.get("published_at") else None,
            captured_at=str(item["captured_at"]) if item.get("captured_at") else None,
            excerpt=str(item["excerpt"]) if item.get("excerpt") else None,
        )
        for item in payload
    }


def _service_source_trace(service: ServiceCatalogItem, reference: SourceReference) -> dict[str, object]:
    return {
        "reference_id": reference.reference_id,
        "reference_type": reference.reference_type,
        "title": reference.title,
        "url": reference.url,
        "archive_path": reference.archive_path,
        "source_locator": reference.source_locator,
        "published_at": reference.published_at,
        "captured_at": reference.captured_at,
        "excerpt": reference.excerpt,
        "service_id": service.service_id,
        "service_name": service.name,
        "owner": service.owner,
        "audience": service.audience,
        "domain": service.domain,
    }


def load_service_catalog() -> list[ServiceCatalogItem]:
    manifest = load_public_sources_manifest()
    catalog: list[ServiceCatalogItem] = []
    for item in SERVICE_CATALOG:
        service = ServiceCatalogItem(
            service_id=str(item["service_id"]),
            name=str(item["name"]),
            audience=str(item["audience"]),
            owner=str(item["owner"]),
            domain=str(item["domain"]),
            description=str(item["description"]),
            keywords=tuple(item["keywords"]),
        )
        reference = manifest[str(item["source_reference_id"])]
        catalog.append(
            replace(
                service,
                source_url=reference.url or "",
                source_trace=_service_source_trace(service, reference),
            )
        )
    return catalog


def load_seed_requests() -> list[RequestRecord]:
    payload = _read_json(PUBLIC_APPEALS_SNAPSHOT_PATH)
    records = payload.get("records") if isinstance(payload, dict) else payload
    if not isinstance(records, list):
        raise ValueError("public_appeals_snapshot.json должен содержать список records.")
    return [RequestRecord(**record) for record in records]
