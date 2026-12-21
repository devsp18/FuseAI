"""Budget vs. actual variance analysis.

Sign convention (cost centres): variance = actual - budget. A positive variance
is spend over budget (unfavourable); negative is under budget (favourable).
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd
from sqlalchemy import Engine

from fuse.scope import Scope, query_df

Level = Literal[
    "department", "category", "department_category", "month", "department_month", "cell"
]

LEVEL_KEYS: dict[str, list[str]] = {
    "department": ["department"],
    "category": ["category"],
    "department_category": ["department", "category"],
    "month": ["period"],
    "department_month": ["department", "period"],
    "cell": ["department", "category", "period"],
}

# A variance is "material" (worth an analyst's attention) when it clears both bars.
MATERIAL_PCT = 0.10
MATERIAL_ABS = 10_000.0


def budget_vs_actual_cells(engine: Engine, scope: Scope) -> pd.DataFrame:
    """One row per department x category x month in scope, with budget and actual."""
    where, params = scope.where()
    where_b, _ = scope.where(period_col="b.period", dept_col="b.department")
    sql = f"""
    WITH actuals AS (
        SELECT department, category, period, SUM(amount) AS actual
        FROM v_transactions
        WHERE {where}
        GROUP BY department, category, period
    )
    SELECT b.department, b.category, b.period,
           b.amount AS budget,
           COALESCE(a.actual, 0) AS actual
    FROM v_budget b
    LEFT JOIN actuals a
      ON a.department = b.department AND a.category = b.category AND a.period = b.period
    WHERE {where_b}
    ORDER BY b.department, b.category, b.period
    """
    frame = query_df(engine, sql, params)
    frame["budget"] = frame["budget"].astype(float)
    frame["actual"] = frame["actual"].astype(float)
    return frame


def _add_variance_columns(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    frame["variance"] = frame["actual"] - frame["budget"]
    frame["variance_pct"] = np.where(
        frame["budget"] != 0, frame["variance"] / frame["budget"].replace(0, np.nan), np.nan
    )
    frame["status"] = np.select(
        [frame["variance"] > 0, frame["variance"] < 0], ["over budget", "under budget"], "on budget"
    )
    frame["material"] = (frame["variance_pct"].abs() >= MATERIAL_PCT) & (
        frame["variance"].abs() >= MATERIAL_ABS
    )
    return frame


def variance(engine: Engine, scope: Scope, level: Level = "department") -> pd.DataFrame:
    """Budget vs. actual aggregated to the requested level, sorted by |variance|."""
    cells = budget_vs_actual_cells(engine, scope)
    keys = LEVEL_KEYS[level]
    grouped = cells.groupby(keys, as_index=False)[["budget", "actual"]].sum()
    out = _add_variance_columns(grouped)
    return out.sort_values("variance", key=lambda s: s.abs(), ascending=False).reset_index(
        drop=True
    )


def top_drivers(engine: Engine, scope: Scope, n: int = 5) -> pd.DataFrame:
    """Department x category combinations with the largest absolute variance."""
    return variance(engine, scope, "department_category").head(n)


def flagged_variances(engine: Engine, scope: Scope, limit: int = 8) -> pd.DataFrame:
    """Material department-month variances, each with the category that drove it.

    The driver is the category whose variance has the same sign as the
    department-month total and the largest magnitude. These rows are the
    agent's input for narrative insights.
    """
    cells = _add_variance_columns(budget_vs_actual_cells(engine, scope))
    dm = _add_variance_columns(
        cells.groupby(["department", "period"], as_index=False)[["budget", "actual"]].sum()
    )
    dm = dm[dm["material"]].copy()
    if dm.empty:
        return dm.assign(
            driver_category=pd.Series(dtype=str), driver_variance=pd.Series(dtype=float)
        )
    totals = dm[["department", "period", "variance"]].rename(columns={"variance": "total"})
    parts = cells.merge(totals, on=["department", "period"])
    parts = parts[np.sign(parts["variance"]) == np.sign(parts["total"])]
    parts = parts.assign(abs_var=parts["variance"].abs()).sort_values("abs_var", ascending=False)
    top = parts.drop_duplicates(["department", "period"])[
        ["department", "period", "category", "variance"]
    ].rename(columns={"category": "driver_category", "variance": "driver_variance"})
    dm = dm.merge(top, on=["department", "period"], how="left")
    dm = dm.sort_values("variance", key=lambda s: s.abs(), ascending=False)
    return dm.head(limit).reset_index(drop=True)
