"""Couche de persistance VeriClaim (Supabase PostgreSQL / fallback SQLite local)."""

from vericlaim.storage.repository import (
    ClaimRepository,
    SQLiteClaimRepository,
    StorageError,
    SupabaseClaimRepository,
    get_repository,
)

__all__ = [
    "ClaimRepository",
    "SQLiteClaimRepository",
    "StorageError",
    "SupabaseClaimRepository",
    "get_repository",
]
