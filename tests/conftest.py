"""Configuration partagée des fixtures pytest pour VeriClaim."""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = PROJECT_ROOT / "contracts"
SAMPLE_CLAIM_DIR = PROJECT_ROOT / "data" / "sample-claim"
SYNTHETIC_DATASET_DIR = PROJECT_ROOT / "data" / "synthetic-dataset"
