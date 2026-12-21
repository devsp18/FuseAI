from __future__ import annotations

import pandas as pd
import pytest

from fuse.reconciliation import STATUSES, exceptions, reconcile, summary
from fuse.scope import Scope, query_df


def test_every_injected_discrepancy_gets_the_right_status(full_engine):
    results = reconcile(full_engine)
    labels = query_df(
        full_engine, "SELECT reference_id, discrepancy_type FROM label_reconciliation"
    )
    merged = results.merge(labels, on="reference_id", how="left").fillna(
        {"discrepancy_type": "matched"}
    )
    confusion = pd.crosstab(merged["discrepancy_type"], merged["status"])
    off_diagonal = confusion.to_numpy().sum() - sum(
        confusion.at[s, s] for s in confusion.index if s in confusion.columns
    )
    assert off_diagonal == 0, confusion


def test_results_cover_every_transaction_once(full_engine, full_dataset):
    results = reconcile(full_engine)
    txn_side = results[results["status"] != "unmatched_ledger_entry"]
    assert len(txn_side) == len(full_dataset.transactions)
    assert results["reference_id"].is_unique
    assert set(results["status"]) == set(STATUSES)


def test_exposure_definitions(full_engine):
    r = reconcile(full_engine)
    assert (r.loc[r["status"] == "matched", "exposure"] == 0).all()
    miss = r[r["status"] == "missing_in_ledger"]
    assert (miss["exposure"] == miss["txn_amount"]).all()
    mm = r[r["status"] == "amount_mismatch"]
    assert (mm["exposure"] - mm["amount_diff"].abs()).abs().max() < 0.011
    dup = r[r["status"] == "duplicate_in_ledger"]
    assert ((dup["exposure"] - dup["txn_amount"]).abs() < 0.011).all()


def test_summary_and_exceptions_agree(full_engine):
    scope = Scope(start="2025-01", end="2025-06", departments=("Engineering",))
    s = summary(full_engine, scope).set_index("status")
    exc = exceptions(full_engine, scope)
    assert len(exc) == s.drop(index="matched", errors="ignore")["items"].sum()
    assert exc["exposure"].sum() == pytest.approx(s["exposure"].sum(), abs=0.05)
    assert set(exc["department"]) == {"Engineering"}
