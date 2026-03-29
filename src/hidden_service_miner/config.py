from __future__ import annotations

import os
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]


class AppMode(StrEnum):
    PUBLIC_DEMO = "public_demo"
    INTERNAL_READONLY = "internal_readonly"


class StorageBackend(StrEnum):
    SQLITE = "sqlite"
    POSTGRES = "postgres"


@dataclass(frozen=True)
class AppConfig:
    mode: str
    artifact_dir: Path
    sqlite_path: Path
    database_url: str | None
    storage_backend: str
    api_base_url: str
    api_bearer_token: str | None
    max_upload_bytes: int
    public_demo_label: str
    public_demo_url: str | None
    sample_batch_path: Path | None = None
    monitoring_input_mode: str = "batch"
    monitoring_window_days: int = 30
    monitoring_daily_dir: Path = ROOT_DIR / "ingest" / "daily"
    monitoring_run_time: str = "06:00"
    monitoring_api_url: str | None = None
    monitoring_api_token: str | None = None
    ai_backend: str = "onnx_local"
    model_dir: Path = ROOT_DIR / "models"
    embedding_model_path: Path = ROOT_DIR / "models" / "embeddings" / "hsm_chargram_projector.onnx"
    intent_model_path: Path = ROOT_DIR / "models" / "intent_split" / "intent_classifier.joblib"
    rule_fallback_enabled: bool = True
    project_name: str = "Навигатор скрытых услуг"
    model_version: str = "hsm-secure-1"

    @property
    def app_mode(self) -> AppMode:
        return AppMode(str(self.mode))

    @property
    def artifacts_dir(self) -> Path:
        return self.artifact_dir

    @property
    def summary_path(self) -> Path:
        return self.artifact_dir / "analysis.json"

    def validate(self) -> "AppConfig":
        validate_config(self)
        return self

    @property
    def sqlalchemy_database_url(self) -> str:
        if self.storage_backend == StorageBackend.POSTGRES:
            if not self.database_url:
                raise RuntimeError("Для backend postgres требуется DATABASE_URL.")
            return self.database_url
        return f"sqlite+pysqlite:///{self.sqlite_path.as_posix()}"


Settings = AppConfig


def _env(name: str, fallback_name: str, default: str | None = None) -> str | None:
    return os.getenv(name) or os.getenv(fallback_name) or default


def load_config(mode_override: str | None = None, fail_fast: bool = True) -> AppConfig:
    load_dotenv()
    artifact_dir = Path(_env("HSM_ARTIFACTS_DIR", "ARTIFACT_DIR", str(ROOT_DIR / "artifacts")) or ROOT_DIR / "artifacts")
    sqlite_path = Path(_env("HSM_SQLITE_PATH", "SQLITE_PATH", str(artifact_dir / "hidden_service_miner.db")) or artifact_dir / "hidden_service_miner.db")
    mode = mode_override or _env("HSM_APP_MODE", "APP_MODE", AppMode.PUBLIC_DEMO.value) or AppMode.PUBLIC_DEMO.value
    storage_backend = (_env("HSM_STORAGE_BACKEND", "STORAGE_BACKEND", StorageBackend.SQLITE.value) or StorageBackend.SQLITE.value).lower()
    database_url = _env("HSM_DATABASE_URL", "DATABASE_URL")
    api_bearer_token = _env("HSM_API_BEARER_TOKEN", "API_BEARER_TOKEN")
    api_base_url = _env("HSM_API_BASE_URL", "API_BASE_URL", "http://localhost:8000") or "http://localhost:8000"
    max_upload_bytes = int(_env("HSM_MAX_UPLOAD_BYTES", "MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)) or str(5 * 1024 * 1024))
    public_demo_label = _env("HSM_PUBLIC_DEMO_LABEL", "PUBLIC_DEMO_LABEL", "Только демонстрационные данные") or "Только демонстрационные данные"
    public_demo_url = _env("HSM_PUBLIC_DEMO_URL", "PUBLIC_DEMO_URL")
    sample_batch_path = Path(
        _env("HSM_SAMPLE_BATCH_PATH", "SAMPLE_BATCH_PATH", str(ROOT_DIR / "samples" / "sample_sanitized_eotinish_batch.json"))
        or ROOT_DIR / "samples" / "sample_sanitized_eotinish_batch.json"
    )
    monitoring_input_mode = (_env("HSM_MONITORING_INPUT_MODE", "MONITORING_INPUT_MODE", "batch") or "batch").lower()
    monitoring_window_days = int(_env("HSM_MONITORING_WINDOW_DAYS", "MONITORING_WINDOW_DAYS", "30") or "30")
    monitoring_daily_dir = Path(
        _env("HSM_MONITORING_DAILY_DIR", "MONITORING_DAILY_DIR", str(ROOT_DIR / "ingest" / "daily"))
        or ROOT_DIR / "ingest" / "daily"
    )
    monitoring_run_time = _env("HSM_MONITORING_RUN_TIME", "MONITORING_RUN_TIME", "06:00") or "06:00"
    monitoring_api_url = _env("HSM_MONITORING_API_URL", "MONITORING_API_URL")
    monitoring_api_token = _env("HSM_MONITORING_API_TOKEN", "MONITORING_API_TOKEN")
    ai_backend = (_env("HSM_AI_BACKEND", "AI_BACKEND", "onnx_local") or "onnx_local").lower()
    model_dir = Path(_env("HSM_MODEL_DIR", "MODEL_DIR", str(ROOT_DIR / "models")) or ROOT_DIR / "models")
    embedding_model_path = Path(
        _env("HSM_EMBEDDING_MODEL_PATH", "EMBEDDING_MODEL_PATH", str(model_dir / "embeddings" / "hsm_chargram_projector.onnx"))
        or model_dir / "embeddings" / "hsm_chargram_projector.onnx"
    )
    intent_model_path = Path(
        _env("HSM_INTENT_MODEL_PATH", "INTENT_MODEL_PATH", str(model_dir / "intent_split" / "intent_classifier.joblib"))
        or model_dir / "intent_split" / "intent_classifier.joblib"
    )
    rule_fallback_enabled = (_env("HSM_RULE_FALLBACK_ENABLED", "RULE_FALLBACK_ENABLED", "true") or "true").lower() in {"1", "true", "yes", "y"}

    config = AppConfig(
        mode=mode,
        artifact_dir=artifact_dir,
        sqlite_path=sqlite_path,
        database_url=database_url,
        storage_backend=storage_backend,
        api_base_url=api_base_url.rstrip("/"),
        api_bearer_token=api_bearer_token,
        max_upload_bytes=max_upload_bytes,
        public_demo_label=public_demo_label,
        public_demo_url=public_demo_url,
        sample_batch_path=sample_batch_path,
        monitoring_input_mode=monitoring_input_mode,
        monitoring_window_days=monitoring_window_days,
        monitoring_daily_dir=monitoring_daily_dir,
        monitoring_run_time=monitoring_run_time,
        monitoring_api_url=monitoring_api_url,
        monitoring_api_token=monitoring_api_token,
        ai_backend=ai_backend,
        model_dir=model_dir,
        embedding_model_path=embedding_model_path,
        intent_model_path=intent_model_path,
        rule_fallback_enabled=rule_fallback_enabled,
    )

    if fail_fast:
        validate_config(config)
    return config


@lru_cache(maxsize=1)
def get_settings() -> AppConfig:
    return load_config()


def validate_config(config: AppConfig) -> None:
    if str(config.mode) not in {AppMode.PUBLIC_DEMO.value, AppMode.INTERNAL_READONLY.value}:
        raise RuntimeError("APP_MODE должен быть либо 'public_demo', либо 'internal_readonly'.")
    if str(config.storage_backend) not in {StorageBackend.SQLITE.value, StorageBackend.POSTGRES.value}:
        raise RuntimeError("STORAGE_BACKEND должен быть либо 'sqlite', либо 'postgres'.")
    if str(config.mode) == AppMode.INTERNAL_READONLY.value and not config.api_bearer_token:
        raise RuntimeError("В режиме internal_readonly требуется API_BEARER_TOKEN.")
    if str(config.storage_backend) == StorageBackend.POSTGRES.value and not config.database_url:
        raise RuntimeError("При STORAGE_BACKEND=postgres требуется DATABASE_URL.")
    if str(config.monitoring_input_mode) not in {"batch", "api", "both"}:
        raise RuntimeError("MONITORING_INPUT_MODE должен быть batch, api или both.")
    if int(config.monitoring_window_days) <= 0:
        raise RuntimeError("MONITORING_WINDOW_DAYS должен быть положительным числом.")
    if str(config.monitoring_input_mode) == "api" and not config.monitoring_api_url:
        raise RuntimeError("Для MONITORING_INPUT_MODE=api требуется MONITORING_API_URL.")
    if str(config.ai_backend) != "onnx_local":
        raise RuntimeError("AI_BACKEND должен быть onnx_local.")
    if not config.embedding_model_path.exists():
        raise RuntimeError("Локальная embedding-модель не найдена по EMBEDDING_MODEL_PATH.")
    if not config.intent_model_path.exists():
        raise RuntimeError("Локальная intent-модель не найдена по INTENT_MODEL_PATH.")
