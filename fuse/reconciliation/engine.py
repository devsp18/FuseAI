"""Automated reconciliation of transactions against the general ledger.

Matching key is reference_id. A transaction is MATCHED when exactly one ledger
entry carries its reference, the amounts agree to the cent and the ledger
posting date is within POSTING_WINDOW_DAYS of the transaction date. Every other
outcome is an exception with a specific status, so an analyst knows what to do.

Each result carries an `exposure`: the dollars that do not reconcile.
  missing_in_ledger       transaction amount (never posted)
  duplicate_in_ledger     the extra posted amount(s)
  amount_mismatch         |ledger amount - transaction amount|
  timing_difference       transaction amount (posted outside the window; cut-off risk)
  unmatched_ledger_entry  ledger amount (posting with no source transaction)
  matched                 0
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sqlalchemy import Engine

from fuse.db import write_frame
from fuse.scope import Scope, query_df

AMOUNT_TOLERANCE = 0.005  # dollars
POSTING_WINDOW_DAYS = 5

STATUSES = (
    "matched",
    "amount_mismatch",
    "timing_difference",
    "missing_in_ledger",
    "duplicate_in_ledger",
    "unmatched_ledger_entry",
)

_TXN_SIDE_SQL = """
WITH ledger_agg AS (
    SELECT reference_id,
           COUNT(*) AS ledger_count,
           MIN(amount) AS ledger_amount,
           SUM(amount) AS ledger_total,
           MIN(posting_date) AS posting_date
    FROM ledger_entries
    GROUP BY reference_id
)
SELECT t.reference_id, t.txn_date, t.period, t.department_id, t.category_id,
       t.amount AS txn_amount,
       l.ledger_count, l.ledger_amount, l.ledger_total, l.posting_date
FROM transactions t
LEFT JOIN ledger_agg l ON l.reference_id = t.reference_id
"""

_LEDGER_ONLY_SQL = """
SELECT l.reference_id, l.period, l.department_id, l.category_id, l.amount AS ledger_amount
FROM ledger_entries l
LEFT JOIN transactions t ON t.reference_id = l.reference_id
WHERE t.reference_id IS NULL
"""


def reconcile(engine: Engine) -> pd.DataFrame:
    """Classify every transaction and every orphan ledger entry."""
    txn = query_df(engine, _TXN_SIDE_SQL)
    txn_date = pd.to_datetime(txn["txn_date"])
    post_date = pd.to_datetime(txn["posting_date"])
    lag = (post_date - txn_date).dt.days
    diff = txn["ledger_amount"].astype(float) - txn["txn_amount"].astype(float)

    status = np.select(
        [
            txn["ledger_count"].isna(),
            txn["ledger_count"].fillna(0) > 1,
            diff.abs() > AMOUNT_TOLERANCE,
            lag.abs() > POSTING_WINDOW_DAYS,
        ],
        ["missing_in_ledger", "duplicate_in_ledger", "amount_mismatch", "timing_difference"],
        "matched",
    )
    txn_amount = txn["txn_amount"].astype(float)
    exposure = np.select(
        [
            status == "missing_in_ledger",
            status == "duplicate_in_ledger",
            status == "amount_mismatch",
            status == "timing_difference",
        ],
        [txn_amount, txn["ledger_total"].astype(float) - txn_amount, diff.abs(), txn_amount],
        0.0,
    )
    txn_side = pd.DataFrame(
        {
            "reference_id": txn["reference_id"],
            "status": status,
            "txn_amount": txn["txn_amount"].astype(float),
            "ledger_amount": txn["ledger_amount"].astype(float),
            "amount_diff": diff.round(2),
            "exposure": np.round(exposure, 2),
            "lag_days": lag.astype("Int64"),
            "department_id": txn["department_id"],
            "category_id": txn["category_id"],
            "period": txn["period"],
        }
    )

    orphans = query_df(engine, _LEDGER_ONLY_SQL)
    ledger_side = pd.DataFrame(
        {
            "reference_id": orphans["reference_id"],
            "status": "unmatched_ledger_entry",
            "txn_amount": np.nan,
            "ledger_amount": orphans["ledger_amount"].astype(float),
            "amount_diff": np.nan,
            "exposure": orphans["ledger_amount"].astype(float),
            "lag_days": pd.array([pd.NA] * len(orphans), dtype="Int64"),
            "department_id": orphans["department_id"],
            "category_id": orphans["category_id"],
            "period": orphans["period"],
        }
    )
    return pd.concat([txn_side, ledger_side], ignore_index=True)


def run_reconciliation(engine: Engine) -> pd.DataFrame:
    """Reconcile and persist results to the reconciliation_results table."""
    results = reconcile(engine)
    write_frame(engine, "reconciliation_results", results)
    return results


def exceptions(engine: Engine, scope: Scope) -> pd.DataFrame:
    """Persisted non-matched results in scope, with department/category names."""
    where, params = scope.where(period_col="r.period", dept_col="d.name")
    sql = f"""
    SELECT r.reference_id, r.status, d.name AS department, c.name AS category, r.period,
           r.txn_amount, r.ledger_amount, r.amount_diff, r.exposure, r.lag_days
    FROM reconciliation_results r
    JOIN departments d ON d.department_id = r.department_id
    JOIN categories c ON c.category_id = r.category_id
    WHERE r.status <> 'matched' AND {where}
    ORDER BY r.period, r.reference_id
    """
    frame = query_df(engine, sql, params)
    for col in ("txn_amount", "ledger_amount", "amount_diff", "exposure"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame["lag_days"] = pd.to_numeric(frame["lag_days"], errors="coerce").astype("Int64")
    return frame


def summary(engine: Engine, scope: Scope) -> pd.DataFrame:
    """Count and dollar exposure by status, within scope."""
    where, params = scope.where(period_col="r.period", dept_col="d.name")
    sql = f"""
    SELECT r.status,
           COUNT(*) AS items,
           SUM(r.exposure) AS exposure
    FROM reconciliation_results r
    JOIN departments d ON d.department_id = r.department_id
    WHERE {where}
    GROUP BY r.status
    """
    frame = query_df(engine, sql, params)
    frame["exposure"] = frame["exposure"].astype(float)
    order = {s: i for i, s in enumerate(STATUSES)}
    return frame.sort_values("status", key=lambda s: s.map(order)).reset_index(drop=True)
