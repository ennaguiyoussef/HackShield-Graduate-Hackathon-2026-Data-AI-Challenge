"""Configuration centralisée VeriClaim (chargée depuis les variables d'environnement)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _default_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _load_dotenv_if_available(project_root: Path) -> None:
    """Charge `.env` sans écraser les variables déjà présentes dans `os.environ`."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    env_file = project_root / ".env"
    if env_file.is_file():
        load_dotenv(dotenv_path=env_file, override=False)


@dataclass(frozen=True)
class Settings:
    """Paramètres d'exécution sans aucun secret codé en dur."""

    project_root: Path = field(default_factory=_default_root)
    contracts_dir: Path = field(init=False)
    evidence_schema_path: Path = field(init=False)
    sample_claim_dir: Path = field(init=False)
    synthetic_dataset_dir: Path = field(init=False)
    results_dir: Path = field(init=False)

    llm_api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", ""), repr=False)
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", ""))
    llm_base_url: str = field(default_factory=lambda: os.getenv("LLM_BASE_URL", ""))
    supabase_url: str = field(default_factory=lambda: os.getenv("SUPABASE_URL", ""))
    supabase_anon_key: str = field(
        default_factory=lambda: os.getenv("SUPABASE_ANON_KEY", ""),
        repr=False,
    )
    langfuse_public_key: str = field(default_factory=lambda: os.getenv("LANGFUSE_PUBLIC_KEY", ""))
    langfuse_secret_key: str = field(
        default_factory=lambda: os.getenv("LANGFUSE_SECRET_KEY", ""),
        repr=False,
    )
    langfuse_host: str = field(default_factory=lambda: os.getenv("LANGFUSE_HOST", ""))
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            origin.strip()
            for origin in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
            if origin.strip()
        )
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "contracts_dir", self.project_root / "contracts")
        object.__setattr__(
            self,
            "evidence_schema_path",
            self.project_root / "contracts" / "evidence-store.schema.json",
        )
        object.__setattr__(self, "sample_claim_dir", self.project_root / "data" / "sample-claim")
        object.__setattr__(
            self,
            "synthetic_dataset_dir",
            self.project_root / "data" / "synthetic-dataset",
        )
        object.__setattr__(self, "results_dir", self.project_root / "results")

    @property
    def has_llm(self) -> bool:
        return bool(self.llm_api_key and self.llm_model)

    @property
    def has_supabase(self) -> bool:
        return bool(self.supabase_url and self.supabase_anon_key)


def get_settings() -> Settings:
    """Charge `.env` si disponible puis retourne une instance fraîche de configuration."""
    _load_dotenv_if_available(_default_root())
    return Settings()
