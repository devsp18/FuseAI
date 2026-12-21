"""Retrieval tools: structured, SQL-backed lookups the agent puts in front of the LLM.

The LLM never queries the database itself and never sees raw rows; it gets a
small JSON facts block built here, which keeps prompts short and makes every
figure it could cite traceable to a query.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import Engine

from fuse.anomaly import flagged_transactions
from fuse.scope import Scope, shift_period
from fuse.variance import budget_vs_actual_cells, flagged_variances
from fuse.verification.parsing import Vocabulary, find_periods, format_period

Metric = Literal["actual", "budget", "variance", "anomaly_count", "driver"]


class VarianceFinding(BaseModel):
    department: str
    period: str
    period_label: str
    budget: float
    actual: float
    variance: float
    variance_pct: float
    driver_category: str
    driver_variance: float
    mom_change: float | None
    anomaly_count: int


def _dept_month_actual(engine: Engine, department: str, period: str) -> float | None:
    cells = budget_vs_actual_cells(
        engine, Scope(start=period, end=period, departments=(department,))
    )
    return float(cells["actual"].sum()) if not cells.empty else None


def variance_findings(engine: Engine, scope: Scope, limit: int = 6) -> list[VarianceFinding]:
    """Material department-month variances in scope, enriched for narration."""
    flagged = flagged_variances(engine, scope, limit=limit)
    anomalies = flagged_transactions(engine, scope)
    findings = []
    for row in flagged.itertuples():
        dept, period = str(row.department), str(row.period)
        prev = _dept_month_actual(engine, dept, shift_period(period, -1))
        actual = float(row.actual)  # type: ignore[arg-type]
        n_anom = int(((anomalies["department"] == dept) & (anomalies["period"] == period)).sum())
        findings.append(
            VarianceFinding(
                department=dept,
                period=period,
                period_label=format_period(period, period),
                budget=float(row.budget),  # type: ignore[arg-type]
                actual=actual,
                variance=float(row.variance),  # type: ignore[arg-type]
                variance_pct=float(row.variance_pct),  # type: ignore[arg-type]
                driver_category=str(row.driver_category),
                driver_variance=float(row.driver_variance),  # type: ignore[arg-type]
                mom_change=(actual / prev - 1) if prev else None,
                anomaly_count=n_anom,
            )
        )
    return findings


class ParsedQuestion(BaseModel):
    metric: Metric | None
    department: str | None
    category: str | None
    start: str
    end: str


_METRIC_WORDS: list[tuple[Metric, re.Pattern[str]]] = [
    ("driver", re.compile(r"\b(why|driv|caus|explain)", re.I)),
    ("anomaly_count", re.compile(r"\b(anomal|outlier|unusual|suspicious)", re.I)),
    (
        "variance",
        re.compile(r"\b(variance|over budget|under budget|vs\.? budget|against budget)", re.I),
    ),
    ("budget", re.compile(r"\b(budget|plan)", re.I)),
    ("actual", re.compile(r"\b(spend|spent|cost|actual|expense)", re.I)),
]


def parse_question(question: str, vocab: Vocabulary, default: Scope) -> ParsedQuestion:
    metric = next((m for m, rx in _METRIC_WORDS if rx.search(question)), None)
    depts = [d for d, _ in vocab.departments_in(question)]
    cats = [c for c, _ in vocab.categories_in(question)]
    periods = find_periods(question)
    start, end = (periods[0].start, periods[-1].end) if periods else (default.start, default.end)
    if start > end:
        start, end = end, start
    return ParsedQuestion(
        metric=metric,
        department=depts[0] if len(depts) == 1 else None,
        category=cats[0] if len(cats) == 1 else None,
        start=start,
        end=end,
    )


def answer_facts(engine: Engine, q: ParsedQuestion) -> dict[str, Any]:
    scope = Scope(start=q.start, end=q.end, departments=(q.department,) if q.department else ())
    cells = budget_vs_actual_cells(engine, scope)
    if q.category:
        cells = cells[cells["category"] == q.category]
    actual, budget = float(cells["actual"].sum()), float(cells["budget"].sum())
    facts: dict[str, Any] = {
        "task": "answer",
        "metric": q.metric,
        "department": q.department,
        "category": q.category,
        "period_label": format_period(q.start, q.end),
        "actual": actual,
        "budget": budget,
        "variance": actual - budget,
        "variance_pct": (actual - budget) / budget if budget else 0.0,
    }
    if q.metric == "anomaly_count":
        anomalies = flagged_transactions(engine, scope)
        if q.category:
            anomalies = anomalies[anomalies["category"] == q.category]
        facts["anomaly_count"] = len(anomalies)
    if q.metric == "driver":
        by_cat = cells.groupby("category")[["actual", "budget"]].sum()
        var = by_cat["actual"] - by_cat["budget"]
        total = var.sum()
        same = var[(var > 0) == (total > 0)]
        facts["driver_category"] = str(same.abs().idxmax()) if not same.empty else None
    return facts
