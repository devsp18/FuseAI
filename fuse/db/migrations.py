"""Ordered schema migrations, tracked in the schema_version table.

Each migration runs once, in order, inside a transaction. Adding a schema
change means appending a new (version, description, function) entry.
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import Connection, Engine, inspect, select, text

from fuse.db import schema


def _m0001_core_tables(conn: Connection) -> None:
    tables = [
        schema.departments,
        schema.categories,
        schema.budget,
        schema.transactions,
        schema.ledger_entries,
        schema.label_anomalies,
        schema.label_reconciliation,
    ]
    schema.metadata.create_all(conn, tables=tables)


def _m0002_analysis_outputs(conn: Connection) -> None:
    schema.metadata.create_all(conn, tables=[schema.anomaly_flags, schema.reconciliation_results])


def _m0003_reporting_views(conn: Connection) -> None:
    conn.execute(text(schema.V_TRANSACTIONS_SQL))
    conn.execute(text(schema.V_BUDGET_SQL))


MIGRATIONS: list[tuple[int, str, Callable[[Connection], None]]] = [
    (1, "core tables: dimensions, budget, transactions, ledger, labels", _m0001_core_tables),
    (2, "analysis output tables: anomaly_flags, reconciliation_results", _m0002_analysis_outputs),
    (3, "reporting views: v_transactions, v_budget", _m0003_reporting_views),
]


def current_version(engine: Engine) -> int:
    if not inspect(engine).has_table("schema_version"):
        return 0
    with engine.connect() as conn:
        versions = conn.execute(select(schema.schema_version.c.version)).scalars().all()
    return max(versions, default=0)


def migrate(engine: Engine) -> list[int]:
    """Apply pending migrations. Returns the versions applied."""
    schema.metadata.create_all(engine, tables=[schema.schema_version])
    applied: list[int] = []
    start = current_version(engine)
    for version, description, fn in MIGRATIONS:
        if version <= start:
            continue
        with engine.begin() as conn:
            fn(conn)
            conn.execute(
                schema.schema_version.insert().values(version=version, description=description)
            )
        applied.append(version)
    return applied
