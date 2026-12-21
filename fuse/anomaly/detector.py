"""Transaction-level anomaly detection with a robust (median/MAD) z-score.

For each department x category group we take log(amount), then

    robust_z = 0.6745 * (log_amount - median) / MAD

(Iglewicz & Hoaglin's modified z-score) and flag transactions with
robust_z > THRESHOLD. Only the upper tail is flagged: unusually large spend is
the financial risk; unusually small purchases are not. ARCHITECTURE.md explains
why this was chosen over a plain z-score, IQR fences or an isolation forest.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sqlalchemy import Engine

from fuse.db import write_frame
from fuse.scope import Scope, query_df

THRESHOLD = 3.5
MIN_GROUP_SIZE = 30

_SQL = """
SELECT txn_id, department_id, category_id, amount
FROM transactions
WHERE amount > 0
"""


def score(frame: pd.DataFrame, group_cols: list[str]) -> pd.DataFrame:
    """Add robust_z, group_median and ratio_to_median columns to a transactions frame."""
    out = frame.copy()
    out["log_amount"] = np.log(out["amount"].astype(float))
    grouped = out.groupby(group_cols)["log_amount"]
    median = grouped.transform("median")
    mad = grouped.transform(lambda s: float(np.median(np.abs(s - np.median(s)))))
    size = grouped.transform("size")
    with np.errstate(divide="ignore", invalid="ignore"):
        z = 0.6745 * (out["log_amount"] - median) / mad
    out["robust_z"] = np.where((mad > 0) & (size >= MIN_GROUP_SIZE), z, 0.0)
    out["group_median"] = np.exp(median)
    out["ratio_to_median"] = out["amount"].astype(float) / out["group_median"]
    return out.drop(columns="log_amount")


def detect(engine: Engine, threshold: float = THRESHOLD) -> pd.DataFrame:
    """Score every transaction and return the flagged ones."""
    txns = query_df(engine, _SQL)
    scored = score(txns, ["department_id", "category_id"])
    flagged = scored[scored["robust_z"] > threshold]
    return (
        flagged[["txn_id", "robust_z", "group_median", "ratio_to_median"]]
        .round({"robust_z": 3, "group_median": 2, "ratio_to_median": 2})
        .reset_index(drop=True)
    )


def run_detection(engine: Engine, threshold: float = THRESHOLD) -> pd.DataFrame:
    """Detect and persist to the anomaly_flags table."""
    flags = detect(engine, threshold)
    write_frame(engine, "anomaly_flags", flags)
    return flags


def flagged_transactions(engine: Engine, scope: Scope) -> pd.DataFrame:
    """Persisted anomaly flags in scope, joined to transaction details."""
    where, params = scope.where(period_col="v.period", dept_col="v.department")
    sql = f"""
    SELECT v.txn_id, v.txn_date, v.period, v.department, v.category, v.vendor,
           v.amount, f.group_median, f.ratio_to_median, f.robust_z
    FROM anomaly_flags f
    JOIN v_transactions v ON v.txn_id = f.txn_id
    WHERE {where}
    ORDER BY f.robust_z DESC
    """
    frame = query_df(engine, sql, params)
    for col in ("amount", "group_median", "ratio_to_median", "robust_z"):
        frame[col] = frame[col].astype(float)
    return frame
