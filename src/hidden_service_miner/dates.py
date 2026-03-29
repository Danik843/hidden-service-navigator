from __future__ import annotations

from datetime import date, datetime


SUPPORTED_DATE_FORMATS = ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%Y, %H:%M")


def parse_flexible_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = str(value).strip()
    for fmt in SUPPORTED_DATE_FORMATS:
        try:
            length = len(datetime.now().strftime(fmt))
            return datetime.strptime(normalized[:length], fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(normalized[:19])
    except ValueError:
        return None


def parse_flexible_date(value: str | None) -> date | None:
    parsed = parse_flexible_datetime(value)
    return parsed.date() if parsed else None


def normalize_date_string(value: str | None) -> str | None:
    parsed = parse_flexible_date(value)
    return parsed.isoformat() if parsed else None


def sort_date_key(value: str | None) -> tuple[int, int, int]:
    parsed = parse_flexible_date(value)
    if parsed is None:
        return (0, 0, 0)
    return (parsed.year, parsed.month, parsed.day)
