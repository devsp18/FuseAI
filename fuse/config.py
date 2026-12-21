"""Runtime configuration, read from environment variables only."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SQLITE_PATH = PROJECT_ROOT / "data" / "fuse.db"


def database_url() -> str:
    """Database URL. Defaults to a local SQLite file; set FUSE_DATABASE_URL for Postgres."""
    url = os.environ.get("FUSE_DATABASE_URL", "").strip()
    return url or f"sqlite:///{DEFAULT_SQLITE_PATH}"


def llm_provider_name() -> str:
    """Which LLM provider the agent uses: 'fake' (default) or 'openai'."""
    return os.environ.get("FUSE_LLM_PROVIDER", "fake").strip().lower() or "fake"


def openai_model() -> str:
    return os.environ.get("FUSE_OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
