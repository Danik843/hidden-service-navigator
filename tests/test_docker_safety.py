from __future__ import annotations

import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class DockerSafetyTests(unittest.TestCase):
    def test_compose_uses_runtime_bind_mounts_for_local_profiles(self) -> None:
        compose = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")

        self.assertIn(".runtime/demo/artifacts:/app/artifacts", compose)
        self.assertIn(".runtime/internal-lite/artifacts:/app/artifacts", compose)
        self.assertIn('profiles: ["demo"]', compose)
        self.assertIn('profiles: ["internal-lite"]', compose)
        self.assertIn('profiles: ["deploy"]', compose)
        self.assertNotIn("demo_artifacts:", compose)
        self.assertNotIn("internal_artifacts:", compose)

    def test_compose_does_not_watch_monitoring_runner_in_local_profiles(self) -> None:
        compose = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")

        self.assertNotIn("--watch", compose)
        self.assertIn("docker compose run --rm monitoring-runner", (PROJECT_ROOT / "README.md").read_text(encoding="utf-8"))

    def test_dockerignore_excludes_runtime_and_large_local_outputs(self) -> None:
        dockerignore = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")

        self.assertIn(".runtime/", dockerignore)
        self.assertIn("artifacts/", dockerignore)
        self.assertIn("ingest/", dockerignore)
        self.assertIn("models/intent_split/training_runs/", dockerignore)


if __name__ == "__main__":
    unittest.main()
