"""End-to-end build: generate -> load -> reconcile -> detect anomalies."""

from __future__ import annotations

from pydantic import BaseModel
from sqlalchemy import Engine

from fuse.anomaly import run_detection
from fuse.datagen import generate
from fuse.datagen.spec import DEFAULT_SEED
from fuse.db import load_dataset
from fuse.reconciliation import run_reconciliation


class BuildReport(BaseModel):
    seed: int
    rows: dict[str, int]
    reconciliation_exceptions: int
    anomalies_flagged: int


def build(engine: Engine, seed: int = DEFAULT_SEED, scale: float = 1.0) -> BuildReport:
    dataset = generate(seed=seed, scale=scale)
    rows = load_dataset(engine, dataset)
    recon = run_reconciliation(engine)
    flags = run_detection(engine)
    return BuildReport(
        seed=seed,
        rows=rows,
        reconciliation_exceptions=int((recon["status"] != "matched").sum()),
        anomalies_flagged=len(flags),
    )
