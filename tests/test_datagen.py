from __future__ import annotations

import hashlib

import pandas as pd

from fuse.datagen import generate
from fuse.datagen.spec import ANOMALY_RATE, DEPARTMENTS, RECON_RATES, SHOCKS


def _digest(frame: pd.DataFrame) -> str:
    return hashlib.sha256(
        pd.util.hash_pandas_object(frame, index=False).values.tobytes()
    ).hexdigest()


def test_default_dataset_has_50k_plus_transactions_across_4_departments(full_dataset):
    txns = full_dataset.transactions
    assert len(txns) >= 50_000
    assert len(full_dataset.departments) == 4
    assert set(txns["department_id"]) == {1, 2, 3, 4}
    assert txns["txn_id"].is_unique
    assert txns["reference_id"].is_unique


def test_same_seed_is_byte_identical_and_different_seed_is_not():
    a, b, c = (
        generate(seed=11, scale=0.05),
        generate(seed=11, scale=0.05),
        generate(seed=12, scale=0.05),
    )
    for name in a.tables():
        assert _digest(a.tables()[name]) == _digest(b.tables()[name]), name
    assert _digest(a.transactions) != _digest(c.transactions)


def test_budget_covers_every_department_category_month(full_dataset):
    expected_cells = sum(len(d.categories) for d in DEPARTMENTS) * 24
    budget = full_dataset.budget
    assert len(budget) == expected_cells
    assert not budget.duplicated(["department_id", "category_id", "period"]).any()
    assert (budget["amount"] > 0).all()


def test_transactions_are_positive_and_dates_match_period(full_dataset):
    txns = full_dataset.transactions
    assert (txns["amount"] > 0).all()
    periods = pd.to_datetime(txns["txn_date"]).dt.strftime("%Y-%m")
    assert (periods == txns["period"]).all()


def test_injected_anomaly_and_recon_rates_match_spec(full_dataset):
    n = len(full_dataset.transactions)
    assert len(full_dataset.anomaly_labels) == round(n * ANOMALY_RATE)
    counts = full_dataset.recon_labels["discrepancy_type"].value_counts().to_dict()
    for kind, rate in RECON_RATES.items():
        assert counts[kind] == max(1, round(n * rate)), kind
    assert full_dataset.recon_labels["reference_id"].is_unique


def test_shocks_move_actuals_in_the_documented_direction(full_dataset):
    txns = full_dataset.transactions
    depts = dict(
        zip(
            full_dataset.departments["name"], full_dataset.departments["department_id"], strict=True
        )
    )
    cats = dict(
        zip(full_dataset.categories["name"], full_dataset.categories["category_id"], strict=True)
    )
    budget = full_dataset.budget
    for shock in SHOCKS:
        mask = (txns["department_id"] == depts[shock.department]) & (
            txns["category_id"] == cats[shock.category]
        )
        actual = txns[mask & txns["period"].isin(shock.periods)]["amount"].sum()
        bmask = (budget["department_id"] == depts[shock.department]) & (
            budget["category_id"] == cats[shock.category]
        )
        plan = budget[bmask & budget["period"].isin(shock.periods)]["amount"].sum()
        if shock.multiplier > 1:
            assert actual > plan * 1.10, shock.note
        else:
            assert actual < plan * 0.90, shock.note


def test_vendors_are_numbered_placeholders(full_dataset):
    vendors = full_dataset.transactions["vendor"]
    assert vendors.str.match(r"^(EMP-[A-Z]{3}-\d{4}|[A-Za-z ]+ \d{2})$").all()
