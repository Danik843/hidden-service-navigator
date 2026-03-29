from __future__ import annotations

import html
import json
import mimetypes
import sys
import uuid
from pathlib import Path
from urllib.parse import quote

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from hidden_service_miner.config import load_config  # noqa: E402
from hidden_service_miner.intake import parse_batch_bytes, sanitize_records  # noqa: E402
from hidden_service_miner.monitoring import run_monitoring_cycle  # noqa: E402
from hidden_service_miner.pipeline import process_sanitized_batch, run_pipeline, summary_has_calculation_traces, upgrade_summary_snapshot  # noqa: E402


st.set_page_config(page_title="Навигатор типовых услуг", page_icon="🏛️", layout="wide")

SECTIONS = (
    "Ежедневный мониторинг",
    "Будущие услуги",
    "Обращения по услуге",
    "Что видно сразу",
    "Откуда взяты данные",
    "Скачать",
    "Как проверить",
)


def load_summary():
    config = load_config(fail_fast=False)
    summary_path = config.summary_path
    if summary_path.exists():
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        if not summary_has_calculation_traces(summary):
            summary = upgrade_summary_snapshot(summary, mode_override=config.mode)
            summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        if "monitoring" not in summary and config.mode == "public_demo":
            summary = run_monitoring_cycle(config=config)
            summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        return config, summary
    if config.mode == "public_demo":
        return config, run_monitoring_cycle(config=config)
    return config, run_pipeline(config=config)


def normalize_source_ref(source_ref: dict[str, object] | None) -> dict[str, object]:
    payload = dict(source_ref or {})
    return {
        "reference_id": payload.get("reference_id") or payload.get("source_reference_id") or payload.get("request_id") or payload.get("service_id"),
        "reference_type": payload.get("reference_type") or ("public_url" if str(payload.get("url") or payload.get("source_url") or "").startswith("http") else "internal_trace"),
        "title": payload.get("title") or payload.get("service_name") or payload.get("label") or "Источник",
        "url": payload.get("url") or payload.get("source_url"),
        "archive_path": payload.get("archive_path"),
        "source_locator": payload.get("source_locator"),
        "published_at": payload.get("published_at"),
        "captured_at": payload.get("captured_at"),
        "excerpt": payload.get("excerpt") or payload.get("archive_excerpt"),
    }


def resolve_archive_path(path_value: str | None) -> Path | None:
    if not path_value:
        return None
    path = Path(path_value)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path if path.exists() else None


def load_latest_monitoring_report(config) -> dict[str, object] | None:
    report_path = config.artifact_dir / "daily-report-latest.json"
    if not report_path.exists():
        return None
    return json.loads(report_path.read_text(encoding="utf-8"))


def source_href(source_ref: dict[str, object]) -> str | None:
    normalized = normalize_source_ref(source_ref)
    url = str(normalized.get("url") or "").strip()
    if url.startswith(("http://", "https://")):
        return url
    archive_file = resolve_archive_path(str(normalized.get("archive_path") or ""))
    if archive_file is None:
        return None
    mime = mimetypes.guess_type(str(archive_file))[0] or "text/plain"
    content = archive_file.read_text(encoding="utf-8")
    return f"data:{mime};charset=utf-8,{quote(content)}"


def queue_calculation_dialog(trace: dict[str, object], token: str) -> None:
    if st.session_state.get("calculation_dialog_token") == token:
        return
    st.session_state["calculation_dialog_token"] = token
    st.session_state["calculation_dialog_trace"] = trace
    st.session_state.pop("source_dialog_trace", None)


def queue_source_dialog(source_ref: dict[str, object], token: str) -> None:
    if st.session_state.get("source_dialog_token") == token:
        return
    st.session_state["source_dialog_token"] = token
    st.session_state["source_dialog_trace"] = normalize_source_ref(source_ref)
    st.session_state.pop("calculation_dialog_trace", None)


def select_candidate(candidate_id: str) -> None:
    st.session_state["selected_candidate_id"] = candidate_id


def metric_button(label: str, trace: dict[str, object], key: str) -> None:
    st.caption(label)
    if st.button(str(trace.get("display_value", "нет данных")), key=key, use_container_width=True):
        queue_calculation_dialog(trace, key)


def metric_or_value(label: str, trace: dict[str, object] | None, value: object, key: str) -> None:
    if isinstance(trace, dict) and trace.get("display_value") is not None:
        metric_button(label, trace, key)
        return
    st.caption(label)
    st.write(value)


def render_open_source_action(source_ref: dict[str, object], *, label: str, key: str) -> None:
    href = source_href(source_ref)
    if href and href.startswith(("http://", "https://")):
        st.link_button(label, href, use_container_width=True)
        return
    if href:
        st.markdown(
            (
                f'<a href="{html.escape(href, quote=True)}" target="_blank" '
                'style="display:block;padding:0.5rem 0.75rem;border:1px solid #d0d7de;'
                'border-radius:0.5rem;text-align:center;text-decoration:none;">'
                f"{html.escape(label)}</a>"
            ),
            unsafe_allow_html=True,
        )
        return
    st.caption("Нет открываемой ссылки")


def render_source_actions(source_ref: dict[str, object], *, key_prefix: str, open_label: str = "Открыть источник") -> None:
    normalized = normalize_source_ref(source_ref)
    cols = st.columns(2)
    with cols[0]:
        render_open_source_action(normalized, label=open_label, key=f"{key_prefix}-open")
    with cols[1]:
        if st.button("О источнике", key=f"{key_prefix}-info", use_container_width=True):
            queue_source_dialog(normalized, f"{key_prefix}-info")


def ensure_selected_candidate(summary: dict[str, object]) -> dict[str, object]:
    candidates = summary["candidates"]
    lookup = {candidate["candidate_id"]: candidate for candidate in candidates}
    selected_id = st.session_state.get("selected_candidate_id")
    if selected_id not in lookup:
        selected_id = candidates[0]["candidate_id"]
        st.session_state["selected_candidate_id"] = selected_id
    return lookup[selected_id]


@st.dialog("Как посчитано")
def calculation_dialog() -> None:
    trace = st.session_state.get("calculation_dialog_trace")
    if not trace:
        st.write("Выберите число на странице.")
        return
    st.subheader(str(trace.get("title", "Расчёт")))
    st.write(str(trace.get("formula", "")))
    st.info(str(trace.get("numeric_formula", "")))
    st.write(str(trace.get("explanation", "")))
    st.markdown("**Из каких чисел это собрано**")
    for index, item in enumerate(trace.get("source_inputs", []), start=1):
        st.write(f"{index}. {item['label']} = {item['display_value']}")
        for ref_index, raw_source_ref in enumerate(item.get("source_refs", []), start=1):
            source_ref = normalize_source_ref(raw_source_ref)
            render_source_actions(
                source_ref,
                key_prefix=f"trace-source-{trace['trace_id']}-{index}-{ref_index}",
                open_label=f"Открыть источник {index}.{ref_index}",
            )


@st.dialog("Что это за источник")
def source_dialog() -> None:
    source_ref = st.session_state.get("source_dialog_trace")
    if not source_ref:
        st.write("Выберите источник на странице.")
        return
    source_ref = normalize_source_ref(source_ref)
    st.subheader(str(source_ref.get("title") or "Источник"))
    if source_ref.get("source_locator"):
        st.write(f"Где искать: {source_ref['source_locator']}")
    if source_ref.get("published_at"):
        st.write(f"Дата публикации: {source_ref['published_at']}")
    if source_ref.get("captured_at"):
        st.write(f"Когда зафиксировано в демо: {source_ref['captured_at']}")
    if source_ref.get("excerpt"):
        st.markdown("**Кратко о содержимом**")
        st.write(str(source_ref["excerpt"]))
    render_source_actions(source_ref, key_prefix=f"dialog-source-{source_ref.get('reference_id')}")
    if source_ref.get("archive_path"):
        st.caption(f"Архивная копия: {source_ref['archive_path']}")


def render_overview(summary: dict[str, object]) -> None:
    st.subheader("Что видно по открытому примеру")
    overview = summary.get("calculation_traces", {}).get("overview", {})
    metrics = summary.get("observable_metrics", {})
    columns = st.columns(3)
    items = [
        ("Сколько обращений вошло в пример", overview.get("accepted_records"), metrics.get("accepted_records", 0), "overview-accepted"),
        ("Сколько обращений уже получили ответ", overview.get("answered_records"), metrics.get("answered_records", 0), "overview-answered"),
        ("Сколько будущих услуг выделено", overview.get("theme_count"), metrics.get("theme_count", 0), "overview-theme-count"),
    ]
    for column, (label, trace, value, key) in zip(columns, items, strict=True):
        with column:
            metric_or_value(label, trace, value, key)


def render_service_card(recommendation: dict[str, object], index: int) -> None:
    with st.container(border=True):
        st.caption(f"Широкая тема-источник: {recommendation['source_theme_name']}")
        st.subheader(str(recommendation["future_service_name"]))
        st.write(str(recommendation["future_service_description"]))
        if recommendation.get("intent_name"):
            st.write(f"Конкретный сценарий: {recommendation['intent_name']}")
        if recommendation.get("change_status"):
            st.write(f"Статус за день: {recommendation['change_status']}")
        if recommendation.get("split_reason"):
            st.write(f"Почему это отдельная услуга: {recommendation['split_reason']}")
        if recommendation.get("naming_evidence"):
            st.write("На чём построено название: " + "; ".join(str(item) for item in recommendation["naming_evidence"]))
        if recommendation.get("ai_reason"):
            st.write(f"Как это понял AI: {recommendation['ai_reason']}")
        if recommendation.get("prototype_titles"):
            st.write("Самые типичные обращения в этой услуге: " + "; ".join(str(item) for item in recommendation["prototype_titles"]))
        st.write(f"Кто, скорее всего, должен владеть решением: {recommendation['owner_suggestion']}")
        columns = st.columns(5)
        metric_specs = [
            ("Сколько обращений под услугой", recommendation["calculation_traces"]["volume"], f"rec-{index}-volume"),
            ("Сколько уже получили ответ", recommendation["calculation_traces"]["answered_request_count"], f"rec-{index}-answered"),
            ("Сколько ведомств встречается", recommendation["calculation_traces"]["distinct_agency_count"], f"rec-{index}-agencies"),
            ("Типичный срок ответа", recommendation["calculation_traces"]["median_response_days"], f"rec-{index}-days"),
            ("Сколько похожих услуг найдено", recommendation["calculation_traces"]["matched_service_count"], f"rec-{index}-services"),
        ]
        for column, (label, trace, key) in zip(columns, metric_specs, strict=True):
            with column:
                metric_button(label, trace, key)
        st.markdown("**Почему услуга попала в верх списка**")
        for item in recommendation["why_in_top"]:
            st.write(f"• {item}")
        cols = st.columns([2, 1])
        with cols[0]:
            if st.button("Посмотреть обращения по услуге", key=f"service-open-{recommendation['candidate_id']}", use_container_width=True):
                select_candidate(recommendation["candidate_id"])
                st.rerun()
        with cols[1]:
            st.caption(f"Место в списке: {recommendation['rank']}")


def render_services(summary: dict[str, object]) -> None:
    st.subheader("Будущие типовые услуги")
    st.write("Система сначала показывает устойчивые будущие услуги, а ниже — свежие сигналы, которые ещё не доросли до полноценной типовой услуги.")
    stable_services = summary.get("stable_services", [])
    fresh_signals = summary.get("fresh_signals", [])
    st.markdown("### Устойчивые будущие услуги")
    if not stable_services:
        st.info("Пока нет устойчивых услуг с достаточным объёмом обращений.")
    for index, recommendation in enumerate(stable_services, start=1):
        render_service_card(recommendation, index)
    st.markdown("### Свежие сигналы")
    if not fresh_signals:
        st.caption("Свежих сигналов сейчас нет.")
    for index, recommendation in enumerate(fresh_signals, start=1):
        render_service_card(recommendation, index)
    st.markdown("---")
    render_selected_service(summary, embedded=True)


def render_selected_service(summary: dict[str, object], *, embedded: bool = False) -> None:
    if embedded:
        st.subheader("Какие обращения лежат под выбранной услугой")
    else:
        st.subheader("Обращения по услуге")
    candidates = summary.get("candidates", [])
    if not candidates:
        st.info("Пока нет услуги, по которой можно показать обращения. Сначала загрузите данные или дождитесь ежедневного пересчёта.")
        return
    selected = ensure_selected_candidate(summary)
    lookup = {candidate["candidate_id"]: candidate for candidate in candidates}
    selected_id = st.selectbox(
        "Выберите будущую услугу",
        options=list(lookup),
        index=list(lookup).index(selected["candidate_id"]),
        format_func=lambda candidate_id: str(lookup[candidate_id]["future_service_name"]),
    )
    if selected_id != selected["candidate_id"]:
        select_candidate(selected_id)
        selected = lookup[selected_id]

    st.caption(f"Широкая тема-источник: {selected['source_theme_name']}")
    st.subheader(str(selected["future_service_name"]))
    st.write(str(selected["future_service_description"]))
    if selected.get("intent_name"):
        st.write(f"Конкретный сценарий: {selected['intent_name']}")
    st.write(str(selected["explanation"]))
    if selected.get("split_reason"):
        st.write(f"Почему обращения отделены в эту услугу: {selected['split_reason']}")
    if selected.get("naming_evidence"):
        st.write("Из каких обращений и слов собрано название: " + "; ".join(str(item) for item in selected["naming_evidence"]))
    if selected.get("ai_reason"):
        st.write(f"Как это понял AI: {selected['ai_reason']}")
    if selected.get("prototype_titles"):
        st.write("Самые типичные обращения для этого сценария: " + "; ".join(str(item) for item in selected["prototype_titles"]))
    if selected.get("split_method"):
        split_method_label = "Локальная модель" if selected["split_method"] == "ml_primary" else "Запасное правило"
        st.write(f"Чем разделено: {split_method_label}")
    if selected.get("intent_model_version"):
        st.caption(f"Версия локальной модели: {selected['intent_model_version']}")
    if selected.get("change_status"):
        st.write(f"Статус за день: {selected['change_status']}")
    if selected.get("previous_rank") is not None:
        st.write(f"Было в списке: {selected['previous_rank']} → стало: {selected.get('current_rank')}")

    columns = st.columns(5)
    metric_specs = [
        ("Сколько обращений под услугой", selected["calculation_traces"]["volume"], f"detail-{selected['candidate_id']}-volume"),
        ("Сколько уже получили ответ", selected["calculation_traces"]["answered_request_count"], f"detail-{selected['candidate_id']}-answered"),
        ("Сколько ведомств встречается", selected["calculation_traces"]["distinct_agency_count"], f"detail-{selected['candidate_id']}-agencies"),
        ("Типичный срок ответа", selected["calculation_traces"]["median_response_days"], f"detail-{selected['candidate_id']}-days"),
        ("Сколько похожих услуг найдено", selected["calculation_traces"]["matched_service_count"], f"detail-{selected['candidate_id']}-services"),
    ]
    for column, (label, trace, key) in zip(columns, metric_specs, strict=True):
        with column:
            metric_button(label, trace, key)

    st.markdown("**Какие официальные услуги система нашла рядом**")
    if not selected["matched_services"]:
        st.write("Система не нашла открываемую официальную услугу рядом с этой будущей услугой.")
    for index, service in enumerate(selected["matched_services"], start=1):
        cols = st.columns([4, 2])
        with cols[0]:
            st.write(f"{index}. {service['name']}")
        with cols[1]:
            render_source_actions(
                service["source_trace"],
                key_prefix=f"service-{selected['candidate_id']}-{index}",
                open_label="Открыть источник услуги",
            )

    st.markdown("**Какие реальные обращения лежат под услугой**")
    for index, request in enumerate(selected["representative_requests"], start=1):
        with st.container(border=True):
            st.write(f"{index}. {request['title']}")
            st.write(f"Куда обращались: {request['agency']}")
            st.write(request["snippet"])
            render_source_actions(
                request["source_trace"],
                key_prefix=f"request-{selected['candidate_id']}-{index}",
                open_label="Открыть источник обращения",
            )


def render_sources(summary: dict[str, object]) -> None:
    st.subheader("Откуда взяты данные")
    st.write("Ниже показаны публичные источники, которые использует demo.")
    for index, raw_source_ref in enumerate(summary["source_manifest"], start=1):
        source_ref = normalize_source_ref(raw_source_ref)
        with st.container(border=True):
            st.write(f"{index}. {source_ref['title']}")
            if source_ref.get("source_locator"):
                st.caption(str(source_ref["source_locator"]))
            render_source_actions(source_ref, key_prefix=f"manifest-{index}", open_label="Открыть источник")


def render_monitoring(summary: dict[str, object], config) -> None:
    st.subheader("Ежедневный мониторинг")
    monitoring = summary.get("monitoring") or {}
    report = load_latest_monitoring_report(config) or monitoring.get("report_preview") or {}
    cols = st.columns(5)
    with cols[0]:
        st.write(f"Последний пересчёт: {monitoring.get('run_date', 'нет данных')}")
    with cols[1]:
        st.write(f"Новых услуг сегодня: {monitoring.get('new_service_count', 0)}")
    with cols[2]:
        st.write(f"Изменившихся услуг: {monitoring.get('changed_service_count', 0)}")
    with cols[3]:
        st.write(f"Устойчивых услуг: {monitoring.get('stable_service_count', 0)}")
    with cols[4]:
        st.write(f"Свежих сигналов: {monitoring.get('fresh_signal_count', 0)}")
    extra_cols = st.columns(2)
    with extra_cols[0]:
        st.write(f"Новых обращений за день: {monitoring.get('new_record_count', 0)}")
    with extra_cols[1]:
        st.write(f"Разобрано обращений: {monitoring.get('analysis_record_count', monitoring.get('window_record_count', 0))}")

    if monitoring.get("analysis_scope") == "bootstrap_batch":
        st.caption("Сейчас показан стартовый разбор первого пакета обращений. После него система перейдёт на обычное окно последних 30 дней.")
    else:
        st.caption(
            f"Окно анализа: {monitoring.get('window_start', 'нет данных')} - {monitoring.get('window_end', 'нет данных')}"
        )
    st.markdown("**Что изменилось по сравнению со вчера**")
    for title, key in (
        ("Новые типовые услуги", "new_services"),
        ("Услуги, которые усилились или ослабли", "changed_services"),
        ("Услуги, которые выпали из окна", "resolved_or_faded"),
    ):
        st.write(title)
        items = report.get(key) or []
        if not items:
            st.caption("Нет изменений")
            continue
        for item in items:
            st.write(f"• {item.get('future_service_name')} ({item.get('change_status')})")

    st.markdown("---")
    render_services(summary)


def render_downloads(config) -> None:
    st.subheader("Скачать файлы demo")
    top5_path = config.artifact_dir / "top5.csv"
    recommendations_path = config.artifact_dir / "recommendations.json"
    summary_path = config.summary_path
    daily_report_json = config.artifact_dir / "daily-report-latest.json"
    daily_report_csv = config.artifact_dir / "daily-report-latest.csv"
    cols = st.columns(5)
    files = [
        (top5_path, "CSV со списком услуг", "text/csv"),
        (recommendations_path, "JSON с услугами и trace", "application/json"),
        (summary_path, "Полный analysis.json", "application/json"),
        (daily_report_json, "Ежедневный отчёт JSON", "application/json"),
        (daily_report_csv, "Ежедневный отчёт CSV", "text/csv"),
    ]
    for column, (path, label, mime) in zip(cols, files, strict=True):
        with column:
            if path.exists():
                st.download_button(label, data=path.read_bytes(), file_name=path.name, mime=mime, use_container_width=True)


def render_how_to_verify() -> None:
    st.subheader("Как быстро проверить prototype")
    steps = (
        "Сразу откройте любую будущую услугу на главном экране.",
        "Нажмите на число и посмотрите обычную формулу словами.",
        "Откройте одно из обращений под услугой и проверьте живую ссылку или архивную копию.",
        "Откройте источник официальной услуги рядом и проверьте, что это публичная страница.",
        "Скачайте CSV или JSON и убедитесь, что в файлах нет ROI, денег, часов и proxy-полей.",
    )
    for step in steps:
        st.write(f"• {step}")


def render_internal_ingest(config) -> dict[str, object] | None:
    if config.mode != "internal_readonly":
        return None
    st.subheader("Загрузка своего файла")
    actor = st.text_input("Кто загружает файл", value="analyst")
    uploaded_file = st.file_uploader("Файл JSON или CSV", type=["json", "csv"])
    if uploaded_file is None or not st.button("Обработать файл", use_container_width=True):
        return None
    try:
        parsed = parse_batch_bytes(uploaded_file.getvalue(), uploaded_file.name)
        job_id = str(uuid.uuid4())
        sanitized = sanitize_records(parsed, actor=actor, job_id=job_id)
        summary = process_sanitized_batch(
            sanitized.accepted_records,
            config=config,
            job_id=job_id,
            actor=actor,
            source_system="eotinish_file_batch",
            audit_events=sanitized.audit_events,
            rejected_records=len(sanitized.rejected_records),
            redacted_records=sanitized.redacted_record_count,
            input_filename=uploaded_file.name,
        )
    except ValueError as error:
        st.error(f"Не удалось обработать файл: {error}")
        return None
    except Exception as error:  # noqa: BLE001
        st.error(f"Во время обработки файла произошла ошибка: {error}")
        return None
    st.success("Файл обработан.")
    return summary


def main() -> None:
    config, summary = load_summary()
    internal_summary = render_internal_ingest(config)
    if internal_summary is not None:
        summary = internal_summary

    st.title("Навигатор типовых услуг")
    st.write("Система показывает будущие типовые услуги, которые можно собрать из повторяющихся обращений граждан и бизнеса.")
    if config.mode == "public_demo":
        st.info("Режим показа примера: здесь только заранее сохранённые публичные данные.")

    render_overview(summary)

    if "current_section" not in st.session_state:
        st.session_state["current_section"] = "Ежедневный мониторинг"
    section = st.radio(
        "Раздел",
        options=SECTIONS,
        key="current_section",
        horizontal=True,
        label_visibility="collapsed",
    )

    if section == "Ежедневный мониторинг":
        render_monitoring(summary, config)
    elif section == "Будущие услуги":
        render_services(summary)
    elif section == "Обращения по услуге":
        render_selected_service(summary)
    elif section == "Что видно сразу":
        render_overview(summary)
    elif section == "Откуда взяты данные":
        render_sources(summary)
    elif section == "Скачать":
        render_downloads(config)
    elif section == "Как проверить":
        render_how_to_verify()

    if st.session_state.get("calculation_dialog_trace"):
        calculation_dialog()
    if st.session_state.get("source_dialog_trace"):
        source_dialog()


if __name__ == "__main__":
    main()
