from __future__ import annotations

from sqlalchemy import inspect

from fuse.db import current_version, get_engine, migrate
from fuse.db.migrations import MIGRATIONS
from fuse.scope import query_scalar


def test_migrations_apply_once_and_are_idempotent(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path / 'm.db'}")
    assert current_version(engine) == 0
    applied = migrate(engine)
    assert applied == [v for v, _, _ in MIGRATIONS]
    assert migrate(engine) == []
    assert current_version(engine) == MIGRATIONS[-1][0]
    names = set(inspect(engine).get_table_names())
    assert {
        "transactions",
        "budget",
        "ledger_entries",
        "anomaly_flags",
        "reconciliation_results",
    } <= names
    assert {"v_transactions", "v_budget"} <= set(inspect(engine).get_view_names())


def test_loaded_row_counts_match_generated(full_engine, full_dataset):
    for table, frame in full_dataset.tables().items():
        assert query_scalar(full_engine, f"SELECT COUNT(*) FROM {table}") == len(frame), table


def test_sql_total_matches_generated_total(full_engine, full_dataset):
    sql_total = query_scalar(full_engine, "SELECT SUM(amount) FROM v_transactions")
    assert abs(sql_total - full_dataset.transactions["amount"].sum()) < 0.01


def test_reload_replaces_rather_than_appends(small_engine):
    from fuse.pipeline import build

    before = query_scalar(small_engine, "SELECT COUNT(*) FROM transactions")
    build(small_engine, scale=0.05, seed=7)
    assert query_scalar(small_engine, "SELECT COUNT(*) FROM transactions") == before
