"""Seeded generator for the synthetic company's budget, transactions and ledger.

The output is fully determined by the seed: the same seed always produces the
same rows, byte for byte. Methodology is documented in DATA.md.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from fuse.datagen.spec import (
    ANOMALY_MULTIPLIER,
    ANOMALY_RATE,
    DEFAULT_SEED,
    DEPARTMENTS,
    N_MONTHS,
    POSTING_LAG_DAYS,
    RECON_RATES,
    SHOCKS,
    START_YEAR,
    TIMING_LAG_DAYS,
    YEAR2_PLAN_GROWTH,
    CategorySpec,
)


@dataclass
class SyntheticDataset:
    departments: pd.DataFrame
    categories: pd.DataFrame
    budget: pd.DataFrame
    transactions: pd.DataFrame
    ledger: pd.DataFrame
    anomaly_labels: pd.DataFrame
    recon_labels: pd.DataFrame
    seed: int

    def tables(self) -> dict[str, pd.DataFrame]:
        return {
            "departments": self.departments,
            "categories": self.categories,
            "budget": self.budget,
            "transactions": self.transactions,
            "ledger_entries": self.ledger,
            "label_anomalies": self.anomaly_labels,
            "label_reconciliation": self.recon_labels,
        }


def month_periods(n_months: int = N_MONTHS, start_year: int = START_YEAR) -> list[tuple[int, int]]:
    return [(start_year + i // 12, i % 12 + 1) for i in range(n_months)]


def _shock_multiplier(department: str, category: str, period: str) -> float:
    mult = 1.0
    for shock in SHOCKS:
        if (
            shock.department == department
            and shock.category == category
            and period in shock.periods
        ):
            mult *= shock.multiplier
    return mult


def _vendor_weights(n: int) -> np.ndarray:
    ranks = np.arange(1, n + 1, dtype=float)
    w = 1.0 / ranks**1.1
    return w / w.sum()


def _cell_transactions(
    rng: np.random.Generator,
    cat: CategorySpec,
    dept_code: str,
    year: int,
    month: int,
    target: float,
    scale: float,
) -> tuple[list[date], list[str], np.ndarray]:
    last_day = calendar.monthrange(year, month)[1]
    if cat.payroll:
        n_emp = max(1, round(cat.n_vendors * scale))
        employees = [f"EMP-{dept_code}-{i:04d}" for i in range(1, n_emp + 1)]
        payees = employees * 2
        dates = [date(year, month, 15)] * n_emp + [date(year, month, last_day)] * n_emp
    else:
        season = cat.seasonality[month - 1]
        lam = max(1.0, cat.monthly_txn_count * scale * season**0.5)
        n = max(1, int(rng.poisson(lam)))
        days = rng.integers(1, last_day + 1, size=n)
        dates = [date(year, month, int(d)) for d in days]
        vendor_idx = rng.choice(cat.n_vendors, size=n, p=_vendor_weights(cat.n_vendors))
        payees = [f"{cat.vendor_label} {int(i) + 1:02d}" for i in vendor_idx]
    weights = rng.lognormal(mean=0.0, sigma=cat.amount_sigma, size=len(payees))
    amounts = np.round(target * weights / weights.sum(), 2)
    return dates, payees, amounts


def generate(
    seed: int = DEFAULT_SEED, n_months: int = N_MONTHS, scale: float = 1.0
) -> SyntheticDataset:
    """Generate the full synthetic dataset.

    `scale` shrinks transaction counts (not dollar amounts) so tests can build a
    small sample quickly; the default of 1.0 yields 50,000+ transactions.
    """
    rng = np.random.default_rng(seed)

    departments = pd.DataFrame(
        {
            "department_id": range(1, len(DEPARTMENTS) + 1),
            "name": [d.name for d in DEPARTMENTS],
            "code": [d.code for d in DEPARTMENTS],
        }
    )
    cat_names = sorted({c.name for d in DEPARTMENTS for c in d.categories})
    categories = pd.DataFrame({"category_id": range(1, len(cat_names) + 1), "name": cat_names})
    cat_id = dict(zip(categories["name"], categories["category_id"], strict=True))

    budget_rows: list[dict[str, object]] = []
    txn_parts: list[pd.DataFrame] = []
    for dept_id, dept in enumerate(DEPARTMENTS, start=1):
        for cat in dept.categories:
            for year, month in month_periods(n_months):
                period = f"{year}-{month:02d}"
                growth = YEAR2_PLAN_GROWTH ** (year - START_YEAR)
                plan = round(cat.monthly_budget * cat.seasonality[month - 1] * growth, -2)
                drift = dept.bias + rng.normal(0.0, cat.noise)
                target = plan * (1.0 + drift) * _shock_multiplier(dept.name, cat.name, period)
                budget_rows.append(
                    {
                        "department_id": dept_id,
                        "category_id": cat_id[cat.name],
                        "period": period,
                        "amount": float(plan),
                    }
                )
                dates, payees, amounts = _cell_transactions(
                    rng, cat, dept.code, year, month, target, scale
                )
                if cat.payroll:
                    desc = [f"Payroll run {d.isoformat()}" for d in dates]
                else:
                    desc = [f"{cat.name} - {p}" for p in payees]
                txn_parts.append(
                    pd.DataFrame(
                        {
                            "txn_date": dates,
                            "period": period,
                            "department_id": dept_id,
                            "category_id": cat_id[cat.name],
                            "vendor": payees,
                            "description": desc,
                            "amount": amounts,
                        }
                    )
                )

    budget = pd.DataFrame(budget_rows)
    txns = pd.concat(txn_parts, ignore_index=True)
    txns = txns.sort_values(
        ["txn_date", "department_id", "category_id", "vendor"], kind="stable"
    ).reset_index(drop=True)
    txns.insert(0, "txn_id", np.arange(1, len(txns) + 1))
    txns.insert(1, "reference_id", [f"TXN-{i:07d}" for i in txns["txn_id"]])

    # Inject large one-off outliers; the labels are kept apart from the
    # transactions and are only read by the evaluation tests.
    n_anom = max(1, round(len(txns) * ANOMALY_RATE))
    anom_idx = np.sort(rng.choice(len(txns), size=n_anom, replace=False))
    mult = np.round(rng.uniform(*ANOMALY_MULTIPLIER, size=n_anom), 2)
    amounts = txns["amount"].to_numpy(dtype=float, copy=True)
    amounts[anom_idx] = np.round(amounts[anom_idx] * mult, 2)
    txns["amount"] = amounts
    anomaly_labels = pd.DataFrame(
        {"txn_id": txns["txn_id"].to_numpy()[anom_idx], "multiplier": mult}
    )

    ledger, recon_labels = _build_ledger(rng, txns, n_months)
    return SyntheticDataset(
        departments=departments,
        categories=categories,
        budget=budget,
        transactions=txns,
        ledger=ledger,
        anomaly_labels=anomaly_labels,
        recon_labels=recon_labels,
        seed=seed,
    )


def _build_ledger(
    rng: np.random.Generator, txns: pd.DataFrame, n_months: int
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Post every transaction to the general ledger, then inject discrepancies."""
    n = len(txns)
    counts = {k: max(1, round(n * r)) for k, r in RECON_RATES.items()}
    in_txn_types = [
        "missing_in_ledger",
        "amount_mismatch",
        "duplicate_in_ledger",
        "timing_difference",
    ]
    order = rng.permutation(n)
    assigned: dict[str, np.ndarray] = {}
    pos = 0
    for kind in in_txn_types:
        assigned[kind] = np.sort(order[pos : pos + counts[kind]])
        pos += counts[kind]

    lag = rng.integers(POSTING_LAG_DAYS[0], POSTING_LAG_DAYS[1] + 1, size=n)
    timing_idx = assigned["timing_difference"]
    lag[timing_idx] = rng.integers(TIMING_LAG_DAYS[0], TIMING_LAG_DAYS[1] + 1, size=len(timing_idx))
    ledger = pd.DataFrame(
        {
            "reference_id": txns["reference_id"],
            "posting_date": [
                d + timedelta(days=int(k)) for d, k in zip(txns["txn_date"], lag, strict=True)
            ],
            "department_id": txns["department_id"],
            "category_id": txns["category_id"],
            "amount": txns["amount"].astype(float),
        }
    )
    mm = assigned["amount_mismatch"]
    sign = rng.choice([-1.0, 1.0], size=len(mm))
    pct = rng.uniform(0.01, 0.15, size=len(mm))
    ledger.loc[mm, "amount"] = np.round(ledger.loc[mm, "amount"].to_numpy() * (1 + sign * pct), 2)

    dup = ledger.loc[assigned["duplicate_in_ledger"]]
    ledger = ledger.drop(index=assigned["missing_in_ledger"].tolist())
    ledger = pd.concat([ledger, dup], ignore_index=True)

    k = counts["unmatched_ledger_entry"]
    src = txns.iloc[rng.choice(n, size=k, replace=False)]
    orphan_dates = [
        date(START_YEAR, 1, 1) + timedelta(days=int(x))
        for x in rng.integers(0, 365 * (n_months // 12 or 1), size=k)
    ]
    orphans = pd.DataFrame(
        {
            "reference_id": [f"JE-{i:06d}" for i in range(1, k + 1)],
            "posting_date": orphan_dates,
            "department_id": src["department_id"].to_numpy(),
            "category_id": src["category_id"].to_numpy(),
            "amount": src["amount"].to_numpy(),
        }
    )
    ledger = pd.concat([ledger, orphans], ignore_index=True)
    ledger = ledger.sort_values(["posting_date", "reference_id"], kind="stable").reset_index(
        drop=True
    )
    ledger.insert(0, "entry_id", np.arange(1, len(ledger) + 1))
    ledger.insert(3, "period", [d.strftime("%Y-%m") for d in ledger["posting_date"]])

    label_rows = [
        (txns.at[int(i), "reference_id"], kind) for kind in in_txn_types for i in assigned[kind]
    ]
    label_rows += [(r, "unmatched_ledger_entry") for r in orphans["reference_id"]]
    labels = pd.DataFrame(label_rows, columns=["reference_id", "discrepancy_type"])
    return ledger, labels
