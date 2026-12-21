from __future__ import annotations

import re

import pytest

from fuse.config import PROJECT_ROOT
from fuse.kpi import KPI_DEFINITIONS, compute_kpis, kpi_dict
from fuse.scope import Scope


def test_exactly_15_unique_kpis():
    keys = [k.key for k in KPI_DEFINITIONS]
    assert len(keys) == 15
    assert len(set(keys)) == 15


def test_spec_documents_the_same_15_kpis():
    spec = (PROJECT_ROOT / "SPEC.md").read_text()
    documented = re.findall(r"^\|\s*\d+\s*\|\s*`([a-z0-9_]+)`", spec, flags=re.M)
    assert documented == [k.key for k in KPI_DEFINITIONS]


def test_all_kpis_have_values_for_fy2025(full_engine):
    values = compute_kpis(full_engine, Scope(start="2025-01", end="2025-12"))
    assert len(values) == 15
    missing = [v.key for v in values if v.value is None]
    assert missing == []


def test_kpi_values_match_independent_pandas(full_engine, full_dataset):
    scope = Scope(start="2025-01", end="2025-12")
    k = kpi_dict(full_engine, scope)
    t = full_dataset.transactions
    b = full_dataset.budget
    actual = t[t["period"].between("2025-01", "2025-12")]["amount"].sum()
    prior = t[t["period"].between("2024-01", "2024-12")]["amount"].sum()
    budget = b[b["period"].between("2025-01", "2025-12")]["amount"].sum()
    assert k["total_actual_spend"].value == pytest.approx(actual, abs=0.01)
    assert k["total_budget"].value == pytest.approx(budget, abs=0.01)
    assert k["budget_variance_pct"].value == pytest.approx((actual - budget) / budget)
    assert k["avg_monthly_burn"].value == pytest.approx(actual / 12)
    assert k["yoy_growth"].value == pytest.approx(actual / prior - 1)
    dec = t[t["period"] == "2025-12"]["amount"].sum()
    nov = t[t["period"] == "2025-11"]["amount"].sum()
    assert k["mom_growth"].value == pytest.approx(dec / nov - 1)


def test_rates_are_fractions_and_driver_is_named(full_engine):
    k = kpi_dict(full_engine, Scope())
    for key in (
        "recon_match_rate",
        "anomaly_rate",
        "over_budget_cell_share",
        "top10_vendor_concentration",
    ):
        assert 0 <= k[key].value <= 1, key
    assert " / " in k["top_variance_driver"].detail
    assert k["yoy_growth"].value is None
    assert k["yoy_growth"].detail


def test_department_scope_changes_kpis(full_engine):
    all_depts = kpi_dict(full_engine, Scope())["total_actual_spend"].value
    eng = kpi_dict(full_engine, Scope(departments=("Engineering",)))["total_actual_spend"].value
    assert 0 < eng < all_depts
