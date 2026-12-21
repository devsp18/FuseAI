"""Compute the 15 KPIs for a scope, using SQL against the loaded data."""

from __future__ import annotations

from pydantic import BaseModel
from sqlalchemy import Engine

from fuse.kpi.definitions import KPI_BY_KEY, KPI_DEFINITIONS, Unit
from fuse.scope import Scope, query_df, query_scalar, shift_period
from fuse.variance import budget_vs_actual_cells, top_drivers

OVER_BUDGET_LINE_THRESHOLD = 0.05


class KPIValue(BaseModel):
    key: str
    name: str
    unit: Unit
    value: float | None
    detail: str | None = None


def _ratio(num: float | None, den: float | None) -> float | None:
    if num is None or not den:
        return None
    return num / den


def _monthly_actuals(engine: Engine, scope: Scope) -> dict[str, float]:
    """Actual spend per month for the scope's departments, across all loaded months."""
    full = Scope(start="0001-01", end="9999-12", departments=scope.departments)
    where, params = full.where()
    frame = query_df(
        engine,
        f"SELECT period, SUM(amount) AS actual FROM v_transactions WHERE {where} GROUP BY period",
        params,
    )
    return {str(p): float(a) for p, a in zip(frame["period"], frame["actual"], strict=True)}


def _window_sum(monthly: dict[str, float], end: str, months: int) -> float | None:
    periods = [shift_period(end, -i) for i in range(months)]
    if not all(p in monthly for p in periods):
        return None
    return sum(monthly[p] for p in periods)


def compute_kpis(engine: Engine, scope: Scope) -> list[KPIValue]:
    where, params = scope.where()
    values: dict[str, float | None] = {}
    details: dict[str, str] = {}

    cells = budget_vs_actual_cells(engine, scope)
    actual = float(cells["actual"].sum())
    budget = float(cells["budget"].sum())
    n_months = len(scope.periods())
    values["total_actual_spend"] = actual
    values["total_budget"] = budget
    values["budget_variance_usd"] = actual - budget
    values["budget_variance_pct"] = _ratio(actual - budget, budget)
    values["avg_monthly_burn"] = actual / n_months if n_months else None

    monthly = _monthly_actuals(engine, scope)
    last3 = _window_sum(monthly, scope.end, 3)
    prior3 = _window_sum(monthly, shift_period(scope.end, -3), 3)
    values["spend_trend_3m"] = last3 / prior3 - 1 if last3 is not None and prior3 else None
    prev = monthly.get(shift_period(scope.end, -1))
    cur = monthly.get(scope.end)
    values["mom_growth"] = cur / prev - 1 if cur is not None and prev else None
    prior_year = [monthly.get(shift_period(p, -12)) for p in scope.periods()]
    if all(v is not None for v in prior_year):
        prior_total = sum(v for v in prior_year if v is not None)
        values["yoy_growth"] = actual / prior_total - 1 if prior_total else None
    else:
        values["yoy_growth"] = None
        details["yoy_growth"] = "prior-year months not in dataset"

    rwhere, rparams = scope.where(period_col="r.period", dept_col="d.name")
    recon = query_df(
        engine,
        f"""
        SELECT
          SUM(CASE WHEN r.status = 'matched' THEN 1 ELSE 0 END) AS matched,
          SUM(CASE WHEN r.status <> 'unmatched_ledger_entry' THEN 1 ELSE 0 END) AS txn_items,
          SUM(r.exposure) AS exposure
        FROM reconciliation_results r
        JOIN departments d ON d.department_id = r.department_id
        WHERE {rwhere}
        """,
        rparams,
    ).iloc[0]
    matched = float(recon["matched"] or 0)
    txn_items = float(recon["txn_items"] or 0)
    values["recon_match_rate"] = _ratio(matched, txn_items)
    values["unreconciled_exposure"] = float(recon["exposure"] or 0.0)

    n_txn = float(
        query_scalar(engine, f"SELECT COUNT(*) FROM v_transactions WHERE {where}", params)
    )
    awhere, aparams = scope.where(period_col="v.period", dept_col="v.department")
    n_anom = float(
        query_scalar(
            engine,
            f"""SELECT COUNT(*) FROM anomaly_flags f
                JOIN v_transactions v ON v.txn_id = f.txn_id WHERE {awhere}""",
            aparams,
        )
    )
    values["anomaly_count"] = n_anom
    values["anomaly_rate"] = _ratio(n_anom, n_txn)

    with_budget = cells[cells["budget"] > 0]
    over = ((with_budget["actual"] - with_budget["budget"]) / with_budget["budget"]) > (
        OVER_BUDGET_LINE_THRESHOLD
    )
    values["over_budget_cell_share"] = float(over.mean()) if len(with_budget) else None

    drivers = top_drivers(engine, scope, n=1)
    if drivers.empty:
        values["top_variance_driver"] = None
    else:
        top = drivers.iloc[0]
        values["top_variance_driver"] = float(top["variance"])
        details["top_variance_driver"] = f"{top['department']} / {top['category']}"

    vendors = query_df(
        engine,
        f"""
        SELECT vendor, SUM(amount) AS spend FROM v_transactions
        WHERE {where} AND category <> 'Payroll' AND category <> 'Commissions'
        GROUP BY vendor ORDER BY spend DESC
        """,
        params,
    )
    total_np = float(vendors["spend"].sum()) if not vendors.empty else 0.0
    values["top10_vendor_concentration"] = (
        float(vendors["spend"].head(10).sum()) / total_np if total_np else None
    )

    return [
        KPIValue(
            key=d.key, name=d.name, unit=d.unit, value=values[d.key], detail=details.get(d.key)
        )
        for d in KPI_DEFINITIONS
    ]


def kpi_dict(engine: Engine, scope: Scope) -> dict[str, KPIValue]:
    return {k.key: k for k in compute_kpis(engine, scope)}


__all__ = ["KPI_BY_KEY", "KPIValue", "compute_kpis", "kpi_dict"]
