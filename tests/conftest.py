from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine

from fuse.datagen import SyntheticDataset, generate
from fuse.db import get_engine
from fuse.pipeline import build


@pytest.fixture(scope="session")
def full_dataset() -> SyntheticDataset:
    """The default seeded dataset (50,000+ transactions), generated once per session."""
    return generate()


@pytest.fixture(scope="session")
def full_engine(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Engine]:
    """The default dataset loaded and analysed.

    SQLite in a temp dir by default; set FUSE_TEST_DATABASE_URL to run the
    suite against another database (CI does this with PostgreSQL).
    """
    url = os.environ.get("FUSE_TEST_DATABASE_URL")
    if not url:
        url = f"sqlite:///{tmp_path_factory.mktemp('full') / 'fuse.db'}"
    engine = get_engine(url)
    build(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def small_engine(tmp_path) -> Iterator[Engine]:
    """A small (scale=0.05) pipeline run for fast per-test isolation."""
    engine = get_engine(f"sqlite:///{tmp_path / 'small.db'}")
    build(engine, scale=0.05, seed=7)
    yield engine
    engine.dispose()
