"""Ground truth for verification, read straight from the database with plain SQL.

This module intentionally does not reuse the variance engine or the agent's
retrieval layer: the numbers a claim is checked against come from an
independent query path, so a bug upstream cannot quietly confirm itself.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine

from fuse.scope import period_range, query_df


class FactStore:
    def __init__(self, engine: Engine):
        self.engine = engine
        self._cache: dict[tuple[Any, ...], Any] = {}
        self._available = self._periods()

    def _periods(self) -> set[str]:
        frame = query_df(self.engine, "SELECT DISTINCT period FROM transactions")
        return set(frame["period"].astype(str))

    def has_periods(self, start: str, end: str) -> bool:
        return all(p in self._available for p in period_range(start, end))

    @staticmethod
    def _filters(department: str | None, category: str | None) -> tuple[str, dict[str, Any]]:
        clause, params = "", {}
        if department:
            clause += " AND d.name = :department"
            params["department"] = department
        if category:
            clause += " AND c.name = :category"
            params["category"] = category
        return clause, params

    def _sum(
        self, table: str, department: str | None, category: str | None, start: str, end: str
    ) -> float:
        key = (table, department, category, start, end)
        if key not in self._cache:
            extra, params = self._filters(department, category)
            sql = f"""
                SELECT COALESCE(SUM(x.amount), 0) AS total
                FROM {table} x
                JOIN departments d ON d.department_id = x.department_id
                JOIN categories c ON c.category_id = x.category_id
                WHERE x.period BETWEEN :start AND :end {extra}
            """
            frame = query_df(self.engine, sql, {"start": start, "end": end, **params})
            self._cache[key] = float(frame["total"].iloc[0])
        return float(self._cache[key])

    def actual(self, department: str | None, category: str | None, start: str, end: str) -> float:
        return self._sum("transactions", department, category, start, end)

    def budget(self, department: str | None, category: str | None, start: str, end: str) -> float:
        return self._sum("budget", department, category, start, end)

    def anomaly_count(
        self, department: str | None, category: str | None, start: str, end: str
    ) -> int:
        extra, params = self._filters(department, category)
        sql = f"""
            SELECT COUNT(*) AS n FROM anomaly_flags f
            JOIN transactions x ON x.txn_id = f.txn_id
            JOIN departments d ON d.department_id = x.department_id
            JOIN categories c ON c.category_id = x.category_id
            WHERE x.period BETWEEN :start AND :end {extra}
        """
        frame = query_df(self.engine, sql, {"start": start, "end": end, **params})
        return int(frame["n"].iloc[0])

    def category_variances(self, department: str | None, start: str, end: str) -> dict[str, float]:
        """actual - budget per category, for one department (or all) over a period."""
        extra, params = self._filters(department, None)
        sql = f"""
            SELECT c.name AS category, SUM(b.amount) AS budget
            FROM budget b
            JOIN departments d ON d.department_id = b.department_id
            JOIN categories c ON c.category_id = b.category_id
            WHERE b.period BETWEEN :start AND :end {extra}
            GROUP BY c.name
        """
        budgets = query_df(self.engine, sql, {"start": start, "end": end, **params})
        return {
            str(cat): self.actual(department, str(cat), start, end) - float(bud)
            for cat, bud in zip(budgets["category"], budgets["budget"], strict=True)
        }

    def department_measures(self, start: str, end: str) -> dict[str, dict[str, float]]:
        names = query_df(self.engine, "SELECT name FROM departments")["name"]
        out = {}
        for name in names:
            actual = self.actual(str(name), None, start, end)
            budget = self.budget(str(name), None, start, end)
            out[str(name)] = {"spend": actual, "variance": actual - budget}
        return out
