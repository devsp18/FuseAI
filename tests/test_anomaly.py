from __future__ import annotations

import inspect

import numpy as np
import pandas as pd

import fuse.anomaly.detector as detector
from fuse.anomaly import THRESHOLD, detect, flagged_transactions, score
from fuse.scope import Scope, query_df

# Measured on the default seed: precision 0.857 (102/119), recall 0.810 (102/126).
# Floors sit a little below so a regression fails loudly without being brittle.
MIN_PRECISION = 0.80
MIN_RECALL = 0.75


def test_robust_z_flags_a_planted_outlier_and_ignores_normal_points():
    rng = np.random.default_rng(0)
    amounts = np.exp(rng.normal(5, 0.4, 200))
    amounts[17] = amounts.max() * 15
    frame = pd.DataFrame({"g": "a", "amount": amounts})
    scored = score(frame, ["g"])
    assert scored.loc[17, "robust_z"] > THRESHOLD
    assert (scored.drop(index=17)["robust_z"] <= THRESHOLD).mean() > 0.99


def test_small_groups_are_not_scored():
    frame = pd.DataFrame({"g": "a", "amount": [10.0] * 10 + [10_000.0]})
    assert (score(frame, ["g"])["robust_z"] == 0).all()


def test_detector_precision_and_recall_against_injected_labels(full_engine):
    flagged = set(detect(full_engine)["txn_id"])
    labels = set(query_df(full_engine, "SELECT txn_id FROM label_anomalies")["txn_id"])
    tp = len(flagged & labels)
    assert tp / len(flagged) >= MIN_PRECISION
    assert tp / len(labels) >= MIN_RECALL


def test_detector_never_reads_ground_truth_labels():
    assert "label_" not in inspect.getsource(detector)


def test_flagged_transactions_respect_scope(full_engine):
    frame = flagged_transactions(
        full_engine, Scope(start="2025-01", end="2025-03", departments=("Sales",))
    )
    assert not frame.empty
    assert set(frame["department"]) == {"Sales"}
    assert frame["period"].between("2025-01", "2025-03").all()
    assert (frame["robust_z"] > THRESHOLD).all()
    assert frame["robust_z"].is_monotonic_decreasing
