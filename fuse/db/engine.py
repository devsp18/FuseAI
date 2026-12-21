"""Engine construction and dataset loading."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import Engine, create_engine, delete, event

from fuse.config import database_url
from fuse.datagen import SyntheticDataset
from fuse.db import schema
from fuse.db.migrations import migrate

# Insert order respects foreign keys; delete order is the reverse.
LOAD_ORDER = [
    "departments",
    "categories",
    "budget",
    "transactions",
    "ledger_entries",
    "label_anomalies",
    "label_reconciliation",
]
OUTPUT_TABLES = ["anomaly_flags", "reconciliation_results"]


def get_engine(url: str | None = None) -> Engine:
    url = url or database_url()
    if url.startswith("sqlite:///"):
        path = url.removeprefix("sqlite:///")
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, future=True)
    if engine.dialect.name == "sqlite":
        # SQLite ignores foreign keys unless asked; enforce them like PostgreSQL does.
        event.listen(engine, "connect", _sqlite_fk_on)
    return engine


def _sqlite_fk_on(dbapi_conn: Any, _record: Any) -> None:
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def load_dataset(engine: Engine, dataset: SyntheticDataset) -> dict[str, int]:
    """Migrate the schema, clear existing rows and bulk-load a generated dataset."""
    migrate(engine)
    tables = dataset.tables()
    with engine.begin() as conn:
        # Outputs reference the loaded tables, so they are cleared first.
        for name in OUTPUT_TABLES + list(reversed(LOAD_ORDER)):
            conn.execute(delete(schema.metadata.tables[name]))
        for name in LOAD_ORDER:
            records = _records(tables[name])
            if records:
                conn.execute(schema.metadata.tables[name].insert(), records)
    return {name: len(tables[name]) for name in LOAD_ORDER}


def write_frame(engine: Engine, table: str, frame: pd.DataFrame) -> None:
    """Replace the contents of an analysis output table."""
    with engine.begin() as conn:
        conn.execute(delete(schema.metadata.tables[table]))
        records = _records(frame)
        if records:
            conn.execute(schema.metadata.tables[table].insert(), records)


def _records(frame: pd.DataFrame) -> list[dict[str, object]]:
    """Rows as plain Python values (DB drivers reject numpy scalar types)."""
    obj = frame.astype(object).where(frame.notna(), None)
    return [
        {str(k): (v.item() if hasattr(v, "item") else v) for k, v in row.items()}
        for row in obj.to_dict(orient="records")
    ]
