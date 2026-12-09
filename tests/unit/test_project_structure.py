"""Tests de structure, syntaxe AST et cohérence de l'infrastructure VeriClaim."""

from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path

from vericlaim.agents.base import BlindArbiterAgent, ReasoningAgent, SpecialistAgent
from vericlaim.config import get_settings
from vericlaim.schemas.errors import AgentTelemetry, PipelineErrorCode

ROOT = Path(__file__).resolve().parents[2]


class ProjectStructureTest(unittest.TestCase):
    """Vérifie l'arborescence complète, la syntaxe Python et les fichiers Docker/CI."""

    def test_required_directories_and_infra_files_exist(self) -> None:
        expected_paths = [
            "pyproject.toml",
            "requirements.txt",
            "Dockerfile.backend",
            "docker-compose.yml",
            ".dockerignore",
            ".github/workflows/ci.yml",
            "sql/supabase_schema.sql",
            "frontend/Dockerfile",
            "frontend/package.json",
            "frontend/tsconfig.json",
            "frontend/next.config.mjs",
            "frontend/src/app/page.tsx",
            "frontend/src/app/review/page.tsx",
            "frontend/src/app/evaluation/page.tsx",
            "src/vericlaim/config.py",
            "src/vericlaim/schemas/errors.py",
            "src/vericlaim/validators/citation_validator.py",
            "src/vericlaim/storage/repository.py",
            "src/vericlaim/ingestion/loaders.py",
            "src/vericlaim/orchestrator/pipeline.py",
            "src/vericlaim/agents/arbiter.py",
            "src/vericlaim/evaluation/metrics.py",
            "src/vericlaim/api/main.py",
            "results/.gitkeep",
            "docs/.gitkeep",
        ]
        for rel_path in expected_paths:
            with self.subTest(path=rel_path):
                self.assertTrue((ROOT / rel_path).is_file(), f"Fichier manquant: {rel_path}")

    def test_all_python_files_parse_cleanly(self) -> None:
        py_files = list((ROOT / "src" / "vericlaim").rglob("*.py"))
        self.assertGreaterEqual(len(py_files), 25)
        for py_file in py_files:
            with self.subTest(file=str(py_file.relative_to(ROOT))):
                source = py_file.read_text(encoding="utf-8")
                ast.parse(source, filename=str(py_file))

    def test_json_configs_are_valid(self) -> None:
        for rel_path in [
            "contracts/evidence-store.schema.json",
            "frontend/package.json",
            "frontend/tsconfig.json",
        ]:
            with self.subTest(json_file=rel_path):
                data = json.loads((ROOT / rel_path).read_text(encoding="utf-8"))
                self.assertIsInstance(data, dict)

    def test_stdlib_core_modules_import_and_error_codes_complete(self) -> None:
        settings = get_settings()
        self.assertTrue(settings.evidence_schema_path.is_file())
        self.assertEqual(
            {code.value for code in PipelineErrorCode},
            {
                "invalid_input",
                "low_quality",
                "extraction_failed",
                "citation_invalid",
                "needs_human_review",
            },
        )
        telemetry = AgentTelemetry(agent_name="form", status="ok", latency_ms=12.5)
        self.assertEqual(telemetry.agent_name, "form")
        self.assertIsNotNone(SpecialistAgent)
        self.assertIsNotNone(ReasoningAgent)
        self.assertIsNotNone(BlindArbiterAgent)


if __name__ == "__main__":
    unittest.main()
