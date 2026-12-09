"""Couche de persistance VeriClaim (Supabase PostgreSQL / fallback SQLite local)."""

from vericlaim.storage.repository import ClaimRepository

__all__ = ["ClaimRepository"]
