from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import Iterable

from .types import RequestRecord

STOPWORDS = {
    "а", "без", "бы", "в", "во", "вы", "где", "для", "до", "его", "ее", "если",
    "есть", "же", "за", "и", "из", "или", "как", "когда", "ли", "мне", "мы", "на",
    "не", "но", "нужно", "о", "об", "он", "она", "они", "от", "по", "под", "при",
    "про", "с", "со", "так", "также", "то", "у", "уже", "через", "что", "это", "я",
    "өтінемін", "бойынша", "үшін", "және", "онлайн", "цифровой", "сценарий", "единый",
    "услуга", "услуги", "нужен", "нужна", "можно", "почему", "прошу", "сейчас",
    "после", "вместо", "личный", "кабинет",
}

BUSINESS_KEYWORDS = {
    "ип", "тоо", "компания", "бизнес", "предприним", "лиценз", "разрешени", "касса",
    "торгов", "работодатель", "поставщик", "киоск", "павильон", "объект",
}

MANUAL_ROUTE_KEYWORDS = {
    "лично", "цон", "бумаж", "письм", "вручную", "донести", "дослать", "обратиться в отдел",
    "посетить", "прикрепить заново", "нет услуги", "не предусмотрено", "как загрузить дополнительно",
}


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower().replace("ё", "е")
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    text = re.sub(r"[_\d]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def dedupe_signature(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).lower().replace("ё", "е")
    normalized = re.sub(r"[^\w\s]", " ", normalized, flags=re.UNICODE)
    return re.sub(r"\s+", " ", normalized).strip()


def tokenize(text: str) -> list[str]:
    return [token for token in normalize_text(text).split() if token and token not in STOPWORDS]


def classify_segment(text: str) -> str:
    normalized = normalize_text(text)
    return "B2B" if any(keyword in normalized for keyword in BUSINESS_KEYWORDS) else "B2C"


def infer_manual_route(text: str, route_type: str | None = None) -> bool:
    if route_type and route_type in {"manual", "partial"}:
        return True
    normalized = normalize_text(text)
    return any(keyword in normalized for keyword in MANUAL_ROUTE_KEYWORDS)


def dedupe_requests(requests: Iterable[RequestRecord]) -> list[RequestRecord]:
    seen: set[str] = set()
    unique: list[RequestRecord] = []
    for request in requests:
        signature = dedupe_signature(request.combined_text())
        if signature in seen:
            continue
        seen.add(signature)
        unique.append(request)
    return unique


def top_terms(texts: Iterable[str], limit: int = 6) -> tuple[str, ...]:
    counter: Counter[str] = Counter()
    for text in texts:
        counter.update(tokenize(text))
    return tuple(token for token, _ in counter.most_common(limit))


def cosine_similarity(left: dict[str, float], right: dict[str, float]) -> float:
    if not left or not right:
        return 0.0
    common = set(left).intersection(right)
    numerator = sum(left[key] * right[key] for key in common)
    left_norm = math.sqrt(sum(value * value for value in left.values()))
    right_norm = math.sqrt(sum(value * value for value in right.values()))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return numerator / (left_norm * right_norm)
