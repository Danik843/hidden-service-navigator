from __future__ import annotations

from contextlib import asynccontextmanager
import uuid

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse

from .config import AppConfig, load_config
from .intake import parse_batch_bytes, sanitize_records
from .monitoring import run_monitoring_cycle
from .pipeline import build_top5_csv, process_sanitized_batch, run_pipeline
from .repository import SqlArtifactRepository


def create_app(config: AppConfig | None = None) -> FastAPI:
    config = config or load_config()
    repository = SqlArtifactRepository(config.sqlalchemy_database_url)
    repository.init_schema()

    if config.mode == "public_demo" and (
        repository.get_latest_summary() is None or repository.get_latest_monitoring_run() is None
    ):
        run_monitoring_cycle(config=config)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            repository.dispose()

    app = FastAPI(title="API навигатора скрытых услуг", version="1.0.0", lifespan=lifespan)

    def require_write_access(authorization: str | None) -> None:
        if config.mode == "public_demo":
            raise HTTPException(status_code=403, detail="Загрузка данных отключена в публичном демо-режиме.")
        expected = f"Bearer {config.api_bearer_token}"
        if authorization != expected:
            raise HTTPException(status_code=401, detail="Некорректный bearer-токен.")

    @app.get("/healthz")
    def healthz() -> dict:
        return {"success": True, "mode": config.mode, "status": "ok"}

    @app.get("/readyz")
    def readyz() -> dict:
        repository.ping()
        return {
            "success": True,
            "ready": True,
            "mode": config.mode,
            "has_summary": repository.get_latest_summary() is not None,
        }

    @app.post("/api/v1/intake/eotinish-batch")
    async def intake_eotinish_batch(
        file: UploadFile = File(...),
        actor: str = Form("integration-user"),
        authorization: str | None = Header(default=None),
    ) -> dict:
        require_write_access(authorization)
        payload = await file.read()
        if len(payload) > config.max_upload_bytes:
            raise HTTPException(status_code=413, detail="Размер пакета превышает MAX_UPLOAD_BYTES.")

        try:
            records = parse_batch_bytes(payload, file.filename or "batch.json")
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

        job_id = str(uuid.uuid4())
        sanitization = sanitize_records(records, actor=actor, job_id=job_id)
        if not sanitization.accepted_records:
            raise HTTPException(status_code=422, detail="Из пакета не было принято ни одной валидной записи.")

        summary = process_sanitized_batch(
            sanitization.accepted_records,
            config=config,
            job_id=job_id,
            actor=actor,
            source_system="eotinish_file_batch",
            audit_events=sanitization.audit_events,
            rejected_records=len(sanitization.rejected_records),
            redacted_records=sanitization.redacted_record_count,
            input_filename=file.filename,
        )
        return {"success": True, "job": summary["job"], "summary": summary["meta"]}

    @app.get("/api/v1/jobs/{job_id}")
    def get_job(job_id: str) -> dict:
        job = repository.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Задание не найдено.")
        return {
            "success": True,
            "job": job.to_dict(),
            "audit_events": [event.to_dict() for event in repository.list_audit_events(job_id)],
        }

    @app.get("/api/v1/recommendations")
    def get_recommendations() -> dict:
        summary = repository.get_latest_summary()
        if not summary:
            raise HTTPException(status_code=404, detail="Снимок рекомендаций пока недоступен.")
        items = summary.get("recommendations") or summary.get("fresh_signals") or summary.get("candidates") or []
        source_list = "stable_services" if summary.get("recommendations") else ("fresh_signals" if summary.get("fresh_signals") else "candidates")
        return {"success": True, "items": items, "job": summary["job"], "source_list": source_list}

    @app.get("/api/v1/fresh-signals")
    def get_fresh_signals() -> dict:
        summary = repository.get_latest_summary()
        if not summary:
            raise HTTPException(status_code=404, detail="Снимок рекомендаций пока недоступен.")
        return {"success": True, "items": summary.get("fresh_signals", []), "job": summary["job"]}

    @app.get("/api/v1/recommendations/{candidate_id}")
    def get_recommendation(candidate_id: str) -> dict:
        summary = repository.get_latest_summary()
        if not summary:
            raise HTTPException(status_code=404, detail="Снимок рекомендаций пока недоступен.")
        candidate = next((item for item in summary["candidates"] if item["candidate_id"] == candidate_id), None)
        if not candidate:
            raise HTTPException(status_code=404, detail="Кандидат не найден.")
        return {"success": True, "item": candidate, "job": summary["job"]}

    @app.get("/api/v1/exports/top5.csv")
    def export_top5_csv() -> PlainTextResponse:
        summary = repository.get_latest_summary()
        if not summary:
            raise HTTPException(status_code=404, detail="Снимок рекомендаций пока недоступен.")
        return PlainTextResponse(
            build_top5_csv(summary),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="top5.csv"'},
        )

    @app.get("/api/v1/monitoring/runs/latest")
    def get_latest_monitoring_run() -> dict:
        run = repository.get_latest_monitoring_run()
        if not run:
            raise HTTPException(status_code=404, detail="Снимок ежедневного мониторинга пока недоступен.")
        return {"success": True, "run": run.to_dict()}

    @app.get("/api/v1/monitoring/runs/{run_id}")
    def get_monitoring_run(run_id: str) -> dict:
        run = repository.get_monitoring_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Запуск ежедневного мониторинга не найден.")
        summary = repository.get_summary(run.job_id)
        return {"success": True, "run": run.to_dict(), "summary": summary}

    @app.get("/api/v1/monitoring/reports/latest")
    def get_latest_monitoring_report() -> dict:
        report = repository.get_latest_monitoring_report()
        if not report:
            raise HTTPException(status_code=404, detail="Ежедневный отчёт пока недоступен.")
        return {"success": True, "report": report.to_dict()}

    @app.get("/api/v1/monitoring/reports/{run_date}")
    def get_monitoring_report(run_date: str) -> dict:
        report = repository.get_monitoring_report(run_date)
        if not report:
            raise HTTPException(status_code=404, detail="Ежедневный отчёт не найден.")
        return {"success": True, "report": report.to_dict()}

    @app.get("/api/v1/monitoring/services/{candidate_id}/history")
    def get_monitoring_service_history(candidate_id: str) -> dict:
        history = repository.list_service_history(candidate_id)
        if not history:
            raise HTTPException(status_code=404, detail="История услуги не найдена.")
        return {"success": True, "items": history}

    return app


app = create_app()
