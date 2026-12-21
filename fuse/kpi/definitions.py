"""The 15 tracked KPIs: identity, unit, formula and purpose.

SPEC.md mirrors this table; tests/test_kpi.py fails if the two drift apart.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

Unit = Literal["usd", "pct", "count"]


class KPIDefinition(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    name: str
    unit: Unit
    formula: str
    purpose: str


KPI_DEFINITIONS: tuple[KPIDefinition, ...] = (
    KPIDefinition(
        key="total_actual_spend",
        name="Total actual spend",
        unit="usd",
        formula="SUM(transactions.amount) in scope",
        purpose="Headline spend for the selected departments and months.",
    ),
    KPIDefinition(
        key="total_budget",
        name="Total budget",
        unit="usd",
        formula="SUM(budget.amount) in scope",
        purpose="The plan the spend is measured against.",
    ),
    KPIDefinition(
        key="budget_variance_usd",
        name="Budget variance ($)",
        unit="usd",
        formula="total_actual_spend - total_budget",
        purpose="Dollar over (+) or under (-) plan; positive is unfavourable.",
    ),
    KPIDefinition(
        key="budget_variance_pct",
        name="Budget variance (%)",
        unit="pct",
        formula="(total_actual_spend - total_budget) / total_budget",
        purpose="Variance normalised by plan size, comparable across departments.",
    ),
    KPIDefinition(
        key="avg_monthly_burn",
        name="Average monthly burn",
        unit="usd",
        formula="total_actual_spend / number of months in scope",
        purpose="Run-rate of spend, used for runway and forecast conversations.",
    ),
    KPIDefinition(
        key="spend_trend_3m",
        name="3-month spend trend",
        unit="pct",
        formula="SUM(actual, last 3 months to scope end) / SUM(actual, 3 months before) - 1",
        purpose="Whether burn is accelerating or slowing, smoothing single-month noise.",
    ),
    KPIDefinition(
        key="mom_growth",
        name="Month-over-month growth",
        unit="pct",
        formula="actual(scope end month) / actual(previous month) - 1",
        purpose="Most recent change in spend.",
    ),
    KPIDefinition(
        key="yoy_growth",
        name="Year-over-year growth",
        unit="pct",
        formula="SUM(actual in scope) / SUM(actual, same months one year earlier) - 1",
        purpose="Growth net of seasonality; empty when the prior-year months are not in the data.",
    ),
    KPIDefinition(
        key="recon_match_rate",
        name="Reconciliation match rate",
        unit="pct",
        formula="transactions with status 'matched' / all transactions in scope",
        purpose="Share of the subledger that ties cleanly to the general ledger.",
    ),
    KPIDefinition(
        key="unreconciled_exposure",
        name="Unreconciled exposure",
        unit="usd",
        formula="SUM(reconciliation_results.exposure) for non-matched items in scope",
        purpose="Dollars that need investigation before close.",
    ),
    KPIDefinition(
        key="anomaly_count",
        name="Anomalous transactions",
        unit="count",
        formula="COUNT(anomaly_flags) in scope (robust z > 3.5)",
        purpose="Number of transactions an analyst should review.",
    ),
    KPIDefinition(
        key="anomaly_rate",
        name="Anomaly rate",
        unit="pct",
        formula="anomaly_count / COUNT(transactions) in scope",
        purpose="Review load normalised by volume.",
    ),
    KPIDefinition(
        key="over_budget_cell_share",
        name="Over-budget line share",
        unit="pct",
        formula="share of department x category x month cells with variance_pct > +5%",
        purpose="How widespread overspend is, as opposed to one large miss.",
    ),
    KPIDefinition(
        key="top_variance_driver",
        name="Top variance driver",
        unit="usd",
        formula="department x category with the largest |actual - budget| in scope",
        purpose="Where to look first; the detail names the department and category.",
    ),
    KPIDefinition(
        key="top10_vendor_concentration",
        name="Top-10 vendor concentration",
        unit="pct",
        formula="SUM(spend with top 10 vendors) / SUM(spend), excluding Payroll and Commissions",
        purpose="Supplier concentration risk and negotiating leverage.",
    ),
)

KPI_BY_KEY = {k.key: k for k in KPI_DEFINITIONS}
