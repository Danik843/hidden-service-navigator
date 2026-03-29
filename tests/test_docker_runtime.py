from __future__ import annotations

import unittest
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]


class DockerRuntimeTests(unittest.TestCase):
    def test_compose_uses_safe_profiles_and_runtime_bind_mounts(self) -> None:
        compose_text = (ROOT_DIR / "docker-compose.yml").read_text(encoding="utf-8")

        self.assertIn('profiles: ["demo"]', compose_text)
        self.assertIn('profiles: ["internal-lite"]', compose_text)
        self.assertIn('profiles: ["deploy"]', compose_text)
        self.assertIn("./.runtime/", compose_text)
        self.assertNotIn("demo_artifacts:", compose_text)
        self.assertNotIn("internal_artifacts:", compose_text)
        self.assertNotIn("postgres_data:", compose_text)

    def test_monitoring_watch_runner_is_not_in_default_local_profile(self) -> None:
        compose_text = (ROOT_DIR / "docker-compose.yml").read_text(encoding="utf-8")

        self.assertIn("monitoring-runner", compose_text)
        self.assertIn('profiles: ["deploy"]', compose_text)
        self.assertNotIn('profiles: ["internal"]', compose_text)

    def test_readme_marks_docker_as_manual_only_for_local_verification(self) -> None:
        readme_text = (ROOT_DIR / "README.md").read_text(encoding="utf-8")
        judges_text = (ROOT_DIR / "JUDGES.md").read_text(encoding="utf-8")

        self.assertIn("без Docker", readme_text)
        self.assertIn("Docker", readme_text)
        self.assertIn("ручной", readme_text.lower())
        self.assertIn("Docker", judges_text)


if __name__ == "__main__":
    unittest.main()
