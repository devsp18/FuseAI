from __future__ import annotations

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
    """A SQLite database with the default dataset loaded and the analysis stage run."""
    path = tmp_path_factory.mktemp("full") / "fuse.db"
    engine = get_engine(f"sqlite:///{path}")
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
