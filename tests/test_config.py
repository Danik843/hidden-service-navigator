from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from hidden_service_miner.config import AppConfig, load_config, validate_config


class SettingsTests(unittest.TestCase):
    def test_internal_mode_requires_bearer_token(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(RuntimeError):
                validate_config(
                    AppConfig(
                        mode="internal_readonly",
                        artifact_dir=Path(temp_dir),
                        sqlite_path=Path(temp_dir) / "hidden_service_miner.db",
                        database_url=None,
                        storage_backend="sqlite",
                        api_base_url="http://localhost:8000",
                        api_bearer_token=None,
                        max_upload_bytes=1024,
                        public_demo_label="Demo",
                        public_demo_url=None,
                    )
                )

    def test_postgres_backend_requires_database_url(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(RuntimeError):
                validate_config(
                    AppConfig(
                        mode="internal_readonly",
                        artifact_dir=Path(temp_dir),
                        sqlite_path=Path(temp_dir) / "hidden_service_miner.db",
                        database_url=None,
                        storage_backend="postgres",
                        api_base_url="http://localhost:8000",
                        api_bearer_token="token",
                        max_upload_bytes=1024,
                        public_demo_label="Demo",
                        public_demo_url=None,
                    )
                )

    def test_load_config_accepts_hsm_prefixed_env_names(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            artifact_dir = Path(temp_dir) / "artifacts"
            original_values = {
                key: os.environ.get(key)
                for key in (
                    "HSM_APP_MODE",
                    "HSM_STORAGE_BACKEND",
                    "HSM_API_BEARER_TOKEN",
                    "HSM_ARTIFACTS_DIR",
                    "HSM_SQLITE_PATH",
                )
            }
            try:
                os.environ["HSM_APP_MODE"] = "internal_readonly"
                os.environ["HSM_STORAGE_BACKEND"] = "sqlite"
                os.environ["HSM_API_BEARER_TOKEN"] = "token"
                os.environ["HSM_ARTIFACTS_DIR"] = str(artifact_dir)
                os.environ["HSM_SQLITE_PATH"] = str(artifact_dir / "hidden_service_miner.db")

                config = load_config()

                self.assertEqual(config.mode, "internal_readonly")
                self.assertEqual(config.storage_backend, "sqlite")
                self.assertEqual(config.api_bearer_token, "token")
                self.assertEqual(config.artifact_dir, artifact_dir)
            finally:
                for key, value in original_values.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value

    def test_monitoring_api_mode_requires_url_but_both_mode_does_not(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base_kwargs = dict(
                mode="internal_readonly",
                artifact_dir=Path(temp_dir),
                sqlite_path=Path(temp_dir) / "hidden_service_miner.db",
                database_url=None,
                storage_backend="sqlite",
                api_base_url="http://localhost:8000",
                api_bearer_token="token",
                max_upload_bytes=1024,
                public_demo_label="Demo",
                public_demo_url=None,
            )

            validate_config(AppConfig(**base_kwargs, monitoring_input_mode="both", monitoring_api_url=None))

            with self.assertRaises(RuntimeError):
                validate_config(AppConfig(**base_kwargs, monitoring_input_mode="api", monitoring_api_url=None))

    def test_onnx_ai_backend_requires_local_model_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base_kwargs = dict(
                mode="internal_readonly",
                artifact_dir=Path(temp_dir),
                sqlite_path=Path(temp_dir) / "hidden_service_miner.db",
                database_url=None,
                storage_backend="sqlite",
                api_base_url="http://localhost:8000",
                api_bearer_token="token",
                max_upload_bytes=1024,
                public_demo_label="Demo",
                public_demo_url=None,
                ai_backend="onnx_local",
                model_dir=Path(temp_dir) / "models",
                embedding_model_path=Path(temp_dir) / "models" / "embeddings" / "missing.onnx",
                intent_model_path=Path(temp_dir) / "models" / "intent_split" / "missing.joblib",
                rule_fallback_enabled=True,
            )

            with self.assertRaises(RuntimeError):
                validate_config(AppConfig(**base_kwargs))


if __name__ == "__main__":
    unittest.main()
