from __future__ import annotations

import html
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable
from urllib.parse import urljoin

import requests

from .text import classify_segment
from .types import AppealIngestRecord

BASE_URL = "https://dialog.egov.kz"
HOME_URL = f"{BASE_URL}/"
BLOG_QUESTIONS_PATH = "/blogs/{blog_id}/questions"
ALL_QUESTIONS_LIST_PATH = "/blogs/all-questions"
QUESTION_PATH_PREFIX = "/blogs/all-questions/"
DEFAULT_USER_AGENT = "HiddenServiceMiner/1.0 (+https://dialog.egov.kz)"

BLOG_ID_RE = re.compile(r"/blogs/(\d+)/welcome")
QUESTION_URL_RE = re.compile(r"/blogs/all-questions/(\d+)")
QUESTION_BLOCK_RE = re.compile(r'<div class="b-question">(.*?)</div>\s*<div class="row" id="answers">', re.S)
QUESTION_BODY_RE = re.compile(r"<p>(.*?)</p>", re.S)
AGENCY_RE = re.compile(r"<h4><small><strong>(.*?)</strong></small></h4>", re.S)
AGENCY_PERSON_RE = re.compile(r"<h5><strong>(.*?)</strong></h5>", re.S)
ANSWER_COUNT_RE = re.compile(r"Жауаптар \((\d+)\)")
ANSWER_DATE_RE = re.compile(r'<div class="media-heading">\s*<p><strong>.*?</strong>\s*<span>\s*(.*?)</span>', re.S)
LI_FIELD_RE = {
    "author_name": re.compile(r'title="Өтініш қалдырушы"[^>]*>.*?</i>\s*(.*?)</li>', re.S),
    "category": re.compile(r'title="Өтініш санаты"[^>]*>.*?</i>\s*(.*?)</li>', re.S),
    "submitted_at": re.compile(r'title="Өтініш қалдыру күні"[^>]*>.*?</i>\s*(.*?)</li>', re.S),
    "question_number": re.compile(r'Өтініш нөмірі<strong>\s*(\d+)\s*</strong>', re.S),
}
TAG_RE = re.compile(r"<[^>]+>")
WHITESPACE_RE = re.compile(r"\s+")


def _clean_text(value: str | None) -> str:
    if not value:
        return ""
    without_tags = TAG_RE.sub(" ", value)
    normalized = html.unescape(without_tags).replace("\r", " ").replace("\n", " ")
    return WHITESPACE_RE.sub(" ", normalized).strip()


def extract_blog_ids_from_home_html(payload: str) -> list[str]:
    return sorted(set(BLOG_ID_RE.findall(payload)))


def collect_question_links_from_blog_html(payload: str, *, base_url: str = BASE_URL) -> list[str]:
    question_ids = []
    seen: set[str] = set()
    for question_id in QUESTION_URL_RE.findall(payload):
        if question_id in seen:
            continue
        seen.add(question_id)
        question_ids.append(urljoin(base_url, f"{QUESTION_PATH_PREFIX}{question_id}"))
    return question_ids


def _sort_question_urls(urls: Iterable[str]) -> list[str]:
    return sorted(
        urls,
        key=lambda value: int(QUESTION_URL_RE.search(value).group(1)) if QUESTION_URL_RE.search(value) else 0,
        reverse=True,
    )


def _derive_title(body: str) -> str:
    sentence = re.split(r"[.!?]\s+", body, maxsplit=1)[0].strip()
    if sentence:
        return sentence[:160]
    return body[:160] if body else "Обращение без заголовка"


def _extract_first(pattern: re.Pattern[str], payload: str) -> str | None:
    match = pattern.search(payload)
    if not match:
        return None
    return _clean_text(match.group(1))


def _extract_question_id(page_url: str, payload: str) -> str:
    url_match = QUESTION_URL_RE.search(page_url)
    if url_match:
        return url_match.group(1)
    number = _extract_first(LI_FIELD_RE["question_number"], payload)
    if number:
        return number
    raise ValueError("Не удалось определить номер обращения на странице.")


def parse_question_page(payload: str, *, page_url: str, captured_at: str | None = None) -> AppealIngestRecord:
    question_block_match = QUESTION_BLOCK_RE.search(payload)
    if not question_block_match:
        raise ValueError("На странице не найден основной блок обращения.")
    question_block = question_block_match.group(1)
    body = _extract_first(QUESTION_BODY_RE, question_block) or ""
    if not body:
        raise ValueError("На странице обращения не найден текст вопроса.")

    external_case_id = _extract_question_id(page_url, payload)
    agency_name = _extract_first(AGENCY_RE, payload) or "Неизвестный государственный орган"
    agency_person = _extract_first(AGENCY_PERSON_RE, payload)
    category = _extract_first(LI_FIELD_RE["category"], question_block)
    submitted_at = _extract_first(LI_FIELD_RE["submitted_at"], question_block) or ""
    answer_date = _extract_first(ANSWER_DATE_RE, payload)
    has_answer = bool(answer_date) or bool(ANSWER_COUNT_RE.search(payload))
    title = _derive_title(body)
    captured_at_value = captured_at or datetime.now(UTC).replace(microsecond=0).isoformat()

    metadata = {
        "source_url": page_url,
        "source_locator": f"dialog.egov.kz > вопрос {external_case_id}",
        "source_reference_id": f"appeal-{external_case_id}",
        "published_at": submitted_at or None,
        "captured_at": captured_at_value,
        "question_date": submitted_at or None,
        "answer_date": answer_date,
        "has_answer": has_answer,
        "category": category,
        "author_name": _extract_first(LI_FIELD_RE["author_name"], question_block),
        "agency_person": agency_person,
        "collector_source": "dialog_live",
    }

    return AppealIngestRecord(
        external_case_id=external_case_id,
        submitted_at=submitted_at,
        agency_code=f"DIALOG_{external_case_id}",
        agency_name=agency_name,
        applicant_type=classify_segment(f"{title} {body}"),
        channel="dialog.egov.kz",
        theme=category,
        status="resolved" if has_answer else "new",
        due_at=None,
        title=title,
        body=body,
        has_attachments=False,
        attachment_count=0,
        attachment_types=tuple(),
        source_system="dialog.egov.kz",
        metadata=metadata,
    )


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": DEFAULT_USER_AGENT})
    return session


def _fetch_text(session: requests.Session, url: str, *, timeout: int) -> str:
    response = session.get(url, timeout=timeout)
    response.raise_for_status()
    return response.text


def collect_dialog_question_urls(
    *,
    limit: int,
    base_url: str = BASE_URL,
    max_blogs: int = 400,
    timeout: int = 30,
) -> list[str]:
    session = _session()
    question_urls: list[str] = []
    seen_urls: set[str] = set()
    page = 1
    while len(question_urls) < limit:
        listing_url = urljoin(base_url, f"{ALL_QUESTIONS_LIST_PATH}?page={page}")
        try:
            listing_html = _fetch_text(session, listing_url, timeout=timeout)
        except requests.RequestException:
            break
        page_urls = collect_question_links_from_blog_html(listing_html, base_url=base_url)
        if not page_urls:
            break
        new_urls = 0
        for url in page_urls:
            if url in seen_urls:
                continue
            seen_urls.add(url)
            question_urls.append(url)
            new_urls += 1
            if len(question_urls) >= limit:
                break
        if new_urls == 0:
            break
        page += 1
    if len(question_urls) >= limit:
        return _sort_question_urls(question_urls)[:limit]

    home_html = _fetch_text(session, HOME_URL if base_url == BASE_URL else base_url, timeout=timeout)
    blog_ids = extract_blog_ids_from_home_html(home_html)[:max_blogs]
    for blog_id in blog_ids:
        questions_url = urljoin(base_url, BLOG_QUESTIONS_PATH.format(blog_id=blog_id))
        try:
            blog_html = _fetch_text(session, questions_url, timeout=timeout)
        except requests.RequestException:
            continue
        for url in collect_question_links_from_blog_html(blog_html, base_url=base_url):
            if url in seen_urls:
                continue
            seen_urls.add(url)
            question_urls.append(url)
            if len(question_urls) >= limit:
                return _sort_question_urls(question_urls)[:limit]
    return _sort_question_urls(question_urls)[:limit]


def _fetch_and_parse_question(url: str, *, timeout: int) -> AppealIngestRecord | None:
    session = _session()
    try:
        payload = _fetch_text(session, url, timeout=timeout)
        return parse_question_page(payload, page_url=url)
    except Exception:
        return None


def collect_dialog_appeals(
    *,
    limit: int,
    base_url: str = BASE_URL,
    max_blogs: int = 400,
    timeout: int = 30,
    max_workers: int = 8,
) -> list[AppealIngestRecord]:
    question_urls = collect_dialog_question_urls(limit=max(limit * 3, limit), base_url=base_url, max_blogs=max_blogs, timeout=timeout)
    if not question_urls:
        return []

    records: list[AppealIngestRecord] = []
    seen_ids: set[str] = set()
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(_fetch_and_parse_question, url, timeout=timeout) for url in question_urls]
        for future in as_completed(futures):
            record = future.result()
            if record is None or record.external_case_id in seen_ids:
                continue
            seen_ids.add(record.external_case_id)
            records.append(record)
            if len(records) >= limit:
                break
    return sorted(records, key=lambda item: int(item.external_case_id), reverse=True)


def write_dialog_batch(records: Iterable[AppealIngestRecord], *, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = [record.to_dict() for record in records]
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


def derive_bootstrap_count(*, has_existing_runs: bool, bootstrap_count: int, hourly_count: int) -> int:
    return hourly_count if has_existing_runs else bootstrap_count
