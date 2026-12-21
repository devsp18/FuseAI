from __future__ import annotations

import pandas as pd
import pytest

from fuse.scope import Scope
from fuse.variance import MATERIAL_ABS, MATERIAL_PCT, flagged_variances, top_drivers, variance


def _pandas_department_variance(ds, scope: Scope) -> pd.DataFrame:
    names = dict(zip(ds.departments["department_id"], ds.departments["name"], strict=True))
    t = ds.transactions[ds.transactions["period"].between(scope.start, scope.end)]
    b = ds.budget[ds.budget["period"].between(scope.start, scope.end)]
    actual = t.groupby("department_id")["amount"].sum()
    budget = b.groupby("department_id")["amount"].sum()
    out = pd.DataFrame({"actual": actual, "budget": budget}).rename(index=names)
    out["variance"] = out["actual"] - out["budget"]
    return out


@pytest.mark.parametrize("scope", [Scope(), Scope(start="2025-04", end="2025-06")])
def test_sql_variance_matches_independent_pandas_computation(full_engine, full_dataset, scope):
    sql = variance(full_engine, scope, "department").set_index("department")
    expected = _pandas_department_variance(full_dataset, scope)
    for dept, row in expected.iterrows():
        assert sql.loc[dept, "actual"] == pytest.approx(row["actual"], abs=0.01)
        assert sql.loc[dept, "budget"] == pytest.approx(row["budget"], abs=0.01)
        assert sql.loc[dept, "variance"] == pytest.approx(row["variance"], abs=0.01)


def test_levels_roll_up_to_same_total(full_engine):
    scope = Scope(start="2025-01", end="2025-12")
    totals = {
        level: variance(full_engine, scope, level)["variance"].sum()
        for level in ("department", "category", "department_category", "month", "cell")
    }
    first = next(iter(totals.values()))
    for level, total in totals.items():
        assert total == pytest.approx(first, abs=0.05), level


def test_sign_convention_and_status(full_engine):
    frame = variance(full_engine, Scope(), "cell")
    over = frame[frame["status"] == "over budget"]
    under = frame[frame["status"] == "under budget"]
    assert (over["actual"] > over["budget"]).all()
    assert (under["actual"] < under["budget"]).all()
    material = frame[frame["material"]]
    assert (material["variance_pct"].abs() >= MATERIAL_PCT).all()
    assert (material["variance"].abs() >= MATERIAL_ABS).all()


def test_department_filter_restricts_rows(full_engine):
    frame = variance(full_engine, Scope(departments=("Sales", "Operations")), "department_category")
    assert set(frame["department"]) == {"Sales", "Operations"}


def test_documented_shocks_surface_as_top_drivers(full_engine):
    q4 = top_drivers(
        full_engine, Scope(start="2025-10", end="2025-12", departments=("Marketing",)), n=1
    )
    assert q4.iloc[0]["category"] == "Paid Media"
    july = flagged_variances(full_engine, Scope(start="2025-07", end="2025-07"))
    ops = july[july["department"] == "Operations"].iloc[0]
    assert ops["driver_category"] == "Facilities"
    assert ops["variance"] > 0


def test_flagged_variance_driver_has_same_sign_as_total(full_engine):
    flagged = flagged_variances(full_engine, Scope(), limit=50)
    assert not flagged.empty
    assert ((flagged["variance"] > 0) == (flagged["driver_variance"] > 0)).all()
    assert flagged["material"].all()
