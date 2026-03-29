from __future__ import annotations

from typing import Any

from .text import normalize_text
from .types import IntentPrediction, RequestRecord

ACTION_WORDS = ("проверка", "восстановление", "перевод", "участие", "реструктуризация", "оформление", "жалоба", "регистрация", "возврат")
INTENT_SCHEMAS: tuple[dict[str, Any], ...] = (
    {"id": "mortgage_program", "family": "mortgage", "scope": ("ипотек", "отбасы", "жилищ", "жиль"), "keys": ("программ", "участ", "покуп", "квартир"), "name": "Покупка жилья и участие в программе", "service": ("Участие в жилищной программе через {institution}", "Покупка жилья по ипотечной программе"), "desc": "Похожие обращения про вход в программу и покупку жилья.", "reason": "Система отделила покупку жилья от просрочки и обслуживания займа."},
    {"id": "mortgage_queue", "family": "mortgage", "scope": ("ипотек", "отбасы", "жиль"), "keys": ("очеред", "постанов", "восстанов"), "name": "Очередь на жильё", "service": ("Проверка и восстановление очереди на жильё", "Проверка статуса очереди на жильё"), "desc": "Похожие обращения про очередь на жильё.", "reason": "Система отделила очередь на жильё от заявок на ипотечную программу и от просрочек."},
    {"id": "mortgage_restructure", "family": "mortgage", "scope": ("ипотек", "отбасы", "займ", "кредит"), "keys": ("реструктур", "отсроч", "просроч", "финансов", "тяжел", "тяжёл", "доход"), "name": "Реструктуризация займа", "service": ("Реструктуризация ипотечного займа в {institution}", "Реструктуризация ипотечного займа"), "desc": "Похожие обращения про просрочку, отсрочку и тяжёлое финансовое положение.", "reason": "Система отделила реструктуризацию займа от покупки жилья."},
    {"id": "mortgage_servicing", "family": "mortgage", "scope": ("ипотек", "отбасы", "банк", "займ"), "keys": ("услов", "начисл", "счет", "счёт", "процент", "договор"), "name": "Условия и обслуживание займа", "service": ("Уточнение условий ипотечного займа в {institution}", "Уточнение условий ипотечного займа"), "desc": "Похожие обращения про условия займа, начисления и документы.", "reason": "Система отделила обслуживание займа от покупки жилья и реструктуризации."},
    {"id": "kindergarten_queue", "family": "kindergarten", "scope": ("детск", "сад"), "keys": ("очеред", "статус", "место", "продвига", "постав"), "name": "Очередь в детский сад", "service": ("Проверка и восстановление очереди в детский сад", "Проверка статуса очереди в детский сад"), "desc": "Похожие обращения про очередь, статус и исчезновение записи.", "reason": "Система отделила очередь и статус места от переводов между детскими садами."},
    {"id": "kindergarten_transfer", "family": "kindergarten", "scope": ("детск", "сад"), "keys": ("перевод", "перевест", "в другой"), "name": "Перевод между детскими садами", "service": ("Перевод ребёнка между детскими садами", "Перевод между детскими садами"), "desc": "Похожие обращения про перевод ребёнка между садами.", "reason": "Система отделила переводы между детскими садами от вопросов по очереди."},
    {"id": "clinic_attachment", "family": "healthcare", "scope": ("поликлиник", "мед", "врач"), "keys": ("прикреп", "прикрепл", "медорганизац"), "name": "Прикрепление к поликлинике", "service": ("Прикрепление к поликлинике и смена медорганизации", "Прикрепление к поликлинике"), "desc": "Похожие обращения про прикрепление и смену поликлиники.", "reason": "Система отделила прикрепление к поликлинике от жалоб на очереди."},
    {"id": "clinic_queue", "family": "healthcare", "scope": ("поликлиник", "мед", "врач"), "keys": ("очеред", "запис", "талон", "жалоб"), "name": "Очередь и запись к врачу", "service": ("Жалоба на очередь и запись к врачу", "Запись к врачу и очередь в поликлинике"), "desc": "Похожие обращения про запись к врачу и очереди.", "reason": "Система отделила жалобы на очередь от прикрепления к поликлинике."},
    {"id": "digital_signature", "family": "digital", "scope": ("эцп", "подпис", "egov", "электрон"), "keys": ("эцп", "подпис", "войти", "доступ"), "name": "Доступ к ЭЦП и электронным услугам", "service": ("Восстановление доступа к ЭЦП и электронным услугам", "Доступ к ЭЦП и электронным услугам"), "desc": "Похожие обращения про ЭЦП и вход в электронные сервисы.", "reason": "Система собрала в один сценарий только обращения про ЭЦП и доступ."},
    {"id": "social_guardianship", "family": "social", "scope": ("опек", "пособ", "социаль", "пенси"), "keys": ("опек", "попеч", "недееспособ", "инвалид"), "name": "Опека и связанные выплаты", "service": ("Оформление опеки и связанных выплат", "Оформление опеки"), "desc": "Похожие обращения про оформление опеки и выплат.", "reason": "Система отделила оформление опеки от общих вопросов по пособиям."},
    {"id": "social_benefit", "family": "social", "scope": ("пособ", "социаль", "пенси", "выплат"), "keys": ("пособ", "пенси", "выплат", "льгот", "удерж", "начисл"), "name": "Пособия и начисления", "service": ("Оформление пособия и разбор начислений", "Пособия и начисления"), "desc": "Похожие обращения про выплаты, удержания и пособия.", "reason": "Система отделила начисления и пособия от оформления опеки."},
    {"id": "procurement_registration", "family": "business", "scope": ("госзакуп", "казнач", "договор", "обязатель"), "keys": ("регистрац", "обязатель", "казнач", "договор"), "name": "Регистрация обязательств и договоров", "service": ("Регистрация обязательств и договоров в казначействе", "Регистрация обязательств и договоров"), "desc": "Похожие обращения про регистрацию договоров и обязательств.", "reason": "Система отделила регистрацию обязательств от вопросов по обеспечению договора."},
    {"id": "procurement_security", "family": "business", "scope": ("госзакуп", "казнач", "договор", "обеспеч"), "keys": ("обеспеч", "возврат", "удерж"), "name": "Обеспечение по договору", "service": ("Возврат и проверка обеспечения по договору госзакупок", "Обеспечение по договору госзакупок"), "desc": "Похожие обращения про возврат и удержание обеспечения.", "reason": "Система отделила обеспечение по договору от регистрации обязательств."},
)
GENERIC_FALLBACKS: dict[str, dict[str, str]] = {
    "mortgage": {"intent_name": "Ипотечные вопросы", "service_name": "Разбор ипотечного обращения"},
    "kindergarten": {"intent_name": "Вопросы по детскому саду", "service_name": "Разбор обращения по детскому саду"},
    "healthcare": {"intent_name": "Вопросы по поликлинике", "service_name": "Разбор обращения по поликлинике"},
    "social": {"intent_name": "Социальные вопросы", "service_name": "Разбор социального обращения"},
    "business": {"intent_name": "Вопросы по госзакупкам", "service_name": "Разбор обращения по госзакупкам"},
    "digital": {"intent_name": "Цифровые услуги", "service_name": "Разбор обращения по цифровым услугам"},
}
INTENT_BY_ID = {schema["id"]: schema for schema in INTENT_SCHEMAS}
INTENT_IDS = tuple(schema["id"] for schema in INTENT_SCHEMAS)


def request_context_text(request: RequestRecord, coarse_theme_name: str) -> str:
    return normalize_text(f"{request.title} {request.body} {request.agency} {request.metadata.get('theme_name') or coarse_theme_name}")


def coarse_theme_family(request: RequestRecord, coarse_theme_name: str) -> str:
    text = request_context_text(request, coarse_theme_name)
    if any(token in text for token in ("ипотек", "отбасы", "жилищ", "жиль")):
        return "mortgage"
    if "детск" in text and "сад" in text:
        return "kindergarten"
    if any(token in text for token in ("поликлин", "врач", "мед")):
        return "healthcare"
    if any(token in text for token in ("пособ", "опек", "социаль", "пенси")):
        return "social"
    if any(token in text for token in ("госзакуп", "казнач", "договор", "обеспеч")):
        return "business"
    if any(token in text for token in ("эцп", "электрон", "egov", "подпис", "цифров")):
        return "digital"
    return request.domain


def request_institution(request: RequestRecord, coarse_theme_name: str) -> str | None:
    text = request_context_text(request, coarse_theme_name)
    if "отбасы" in text:
        return "Отбасы Банке"
    if "цон" in text:
        return "ЦОНе"
    return None


def build_service_name(intent_id: str, request: RequestRecord, coarse_theme_name: str) -> str:
    schema = INTENT_BY_ID.get(intent_id)
    if schema is None:
        fallback = GENERIC_FALLBACKS.get(coarse_theme_family(request, coarse_theme_name), {"service_name": f"Разбор обращения по теме {coarse_theme_name}"})
        return fallback["service_name"]
    institution = request_institution(request, coarse_theme_name)
    primary, fallback = schema["service"]
    return primary.format(institution=institution) if institution else fallback


def fallback_prediction(request: RequestRecord, coarse_theme_name: str, *, model_version: str, reason_prefix: str = "Сработал запасной контур.") -> IntentPrediction:
    family = coarse_theme_family(request, coarse_theme_name)
    fallback = GENERIC_FALLBACKS.get(family, {"intent_name": coarse_theme_name, "service_name": f"Разбор обращения по теме {coarse_theme_name}"})
    return IntentPrediction(
        intent_id=f"{family}_general",
        intent_name=fallback["intent_name"],
        predicted_service_name=fallback["service_name"],
        description="Повторяющиеся обращения без одного узкого сценария.",
        split_reason="Тема пока слишком широкая, поэтому система не считает её готовой типовой услугой.",
        split_method="rule_fallback",
        intent_model_version=model_version,
        ai_reason=f"{reason_prefix} Система не увидела уверенный ML-сценарий и оставила широкую тему как запасной вариант.",
        prototype_titles=(),
    )


def prediction_from_schema(schema: dict[str, Any], request: RequestRecord, coarse_theme_name: str, *, split_method: str, model_version: str, ai_reason: str, prototype_titles: tuple[str, ...] = ()) -> IntentPrediction:
    return IntentPrediction(
        intent_id=schema["id"],
        intent_name=schema["name"],
        predicted_service_name=build_service_name(schema["id"], request, coarse_theme_name),
        description=schema["desc"],
        split_reason=schema["reason"],
        split_method=split_method,
        intent_model_version=model_version,
        ai_reason=ai_reason,
        prototype_titles=prototype_titles,
    )


def is_specific_service_name(name: str, coarse_theme_name: str) -> bool:
    normalized_name = normalize_text(name)
    return bool(normalized_name and normalized_name != normalize_text(coarse_theme_name) and any(word in normalized_name for word in ACTION_WORDS))
