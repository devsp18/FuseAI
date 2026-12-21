"""Analysis scope (date range + departments) shared by every engine and the dashboard."""

from __future__ import annotations

import re
from typing import Any

import pandas as pd
from pydantic import BaseModel, ConfigDict, field_validator, model_validator
from sqlalchemy import Engine, bindparam, text

PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class Scope(BaseModel):
    """Inclusive month range plus an optional department subset (empty = all)."""

    model_config = ConfigDict(frozen=True)

    start: str = "2024-01"
    end: str = "2025-12"
    departments: tuple[str, ...] = ()

    @field_validator("start", "end")
    @classmethod
    def _valid_period(cls, v: str) -> str:
        if not PERIOD_RE.match(v):
            raise ValueError(f"period must be YYYY-MM, got {v!r}")
        return v

    @model_validator(mode="after")
    def _ordered(self) -> Scope:
        if self.start > self.end:
            raise ValueError("start period is after end period")
        return self

    def periods(self) -> list[str]:
        return period_range(self.start, self.end)

    def where(self, period_col: str = "period", dept_col: str = "department") -> tuple[str, dict]:
        """SQL predicate and bind params restricting rows to this scope."""
        clause = f"{period_col} BETWEEN :start AND :end"
        params: dict[str, Any] = {"start": self.start, "end": self.end}
        if self.departments:
            clause += f" AND {dept_col} IN :departments"
            params["departments"] = list(self.departments)
        return clause, params


def shift_period(period: str, months: int) -> str:
    year, month = int(period[:4]), int(period[5:7])
    idx = year * 12 + (month - 1) + months
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def period_range(start: str, end: str) -> list[str]:
    out = []
    p = start
    while p <= end:
        out.append(p)
        p = shift_period(p, 1)
    return out


def query_df(engine: Engine, sql: str, params: dict[str, Any] | None = None) -> pd.DataFrame:
    """Run a SQL query with named params; list/tuple params expand into IN (...) lists."""
    params = params or {}
    stmt = text(sql)
    expanding = [k for k, v in params.items() if isinstance(v, (list, tuple))]
    if expanding:
        stmt = stmt.bindparams(*[bindparam(k, expanding=True) for k in expanding])
    with engine.connect() as conn:
        result = conn.execute(stmt, params)
        return pd.DataFrame(result.fetchall(), columns=list(result.keys()))


def query_scalar(engine: Engine, sql: str, params: dict[str, Any] | None = None) -> Any:
    frame = query_df(engine, sql, params)
    if frame.empty:
        return None
    return frame.iat[0, 0]
