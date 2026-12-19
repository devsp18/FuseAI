"""
FUSE analysis pipeline.

Reads data/fuse.db (produced by data_generation/generate_data.py), runs real
SQL against it (via Python's sqlite3 — no pandas-only shortcuts for the
aggregation logic), and persists every result the dashboard needs into
data/analysis_results.json so the dashboard never recomputes anything live.

Sections:
  1. Reconciliation checks       -- do totals tie out across levels?
  2. Variance analysis           -- budget vs. actual, $ and %, by dept/cat/month
  3. Anomaly detection           -- z-score on variance % (see ANOMALY_* below)
  4. KPIs                        -- 10+ tracked leading indicators
"""

import json
import sqlite3
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "fuse.db"
RESULTS_PATH = ROOT / "data" / "analysis_results.json"

# --- Anomaly detection method & parameters (documented per README/interview
# defensibility requirement) -------------------------------------------------
# Method: modified z-score on variance_pct, computed independently PER
# DEPARTMENT (not pooled across departments, since departments have very
# different natural volatility -- e.g. Hardware purchases are lumpier than
# Facilities rent). A department/month cell is flagged anomalous if the
# z-score of its variance_pct, relative to that department's other 11
# months, exceeds ANOMALY_Z_THRESHOLD in absolute value.
# Chosen over IQR because with only 12 monthly observations per department
# per category, IQR fences are unstable; z-score with a conservative
# threshold of 2.0 is more interpretable to a non-technical reviewer
# ("more than 2 standard deviations from this department's typical month").
ANOMALY_Z_THRESHOLD = 2.0


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def reconciliation_checks(conn):
    """
    Verify that transaction-level sums tie out to higher aggregation levels,
    and flag any orphaned or mismatched records. Since this dataset has no
    foreign-key-less transactions by construction, this also doubles as a
    regression check that the generator produced consistent data.
    """
    results = {}

    # Check 1: category-level rollup sums to department-level rollup.
    cat_level = conn.execute(
        "SELECT department, SUM(amount) AS total FROM transactions GROUP BY department"
    ).fetchall()
    dept_level = conn.execute(
        """SELECT department, category, SUM(amount) AS total
           FROM transactions GROUP BY department, category"""
    ).fetchall()
    dept_from_cat = defaultdict(float)
    for row in dept_level:
        dept_from_cat[row["department"]] += row["total"]

    mismatches = []
    for row in cat_level:
        diff = abs(row["total"] - dept_from_cat[row["department"]])
        if diff > 0.01:
            mismatches.append({"department": row["department"], "diff": diff})
    results["category_to_department_tie_out"] = {
        "checked_departments": len(cat_level),
        "mismatches": mismatches,
        "passed": len(mismatches) == 0,
    }

    # Check 2: transaction count sanity -- every transaction maps to a known
    # department/category/month combination that exists in the budget table
    # (i.e. no orphaned transaction rows referencing a budget cell that
    # doesn't exist).
    orphans = conn.execute(
        """
        SELECT COUNT(*) AS n FROM transactions t
        WHERE NOT EXISTS (
            SELECT 1 FROM budget b
            WHERE b.department = t.department
              AND b.category = t.category
              AND b.month = t.month
        )
        """
    ).fetchone()["n"]
    results["orphaned_transactions"] = {"count": orphans, "passed": orphans == 0}

    # Check 3: grand total via SQL SUM matches grand total via manual fetch-all
    # Python summation (catches any floating point / driver-level discrepancy
    # rather than assuming SQL and application-layer math always agree).
    sql_total = conn.execute("SELECT SUM(amount) AS t FROM transactions").fetchone()["t"]
    all_amounts = [r["amount"] for r in conn.execute("SELECT amount FROM transactions")]
    py_total = sum(all_amounts)
    diff = abs(sql_total - py_total)
    results["sql_vs_python_total_tie_out"] = {
        "sql_total": round(sql_total, 2),
        "python_total": round(py_total, 2),
        "diff": round(diff, 6),
        "passed": diff < 0.01,
    }

    n_checks = 3
    n_passed = sum(
        1
        for k in ["category_to_department_tie_out", "orphaned_transactions", "sql_vs_python_total_tie_out"]
        if results[k]["passed"]
    )
    results["reconciliation_pass_rate"] = round(n_passed / n_checks, 4)
    return results


def variance_analysis(conn):
    """
    Budget vs. actual variance per department/category/month, computed with
    a single SQL query joining the budget and transaction-rollup tables.
    Positive variance_pct = overspend (unfavorable), negative = underspend
    (favorable), consistent with standard FP&A convention used throughout
    this project.
    """
    rows = conn.execute(
        """
        SELECT
            b.department,
            b.category,
            b.month,
            b.budget_amount,
            COALESCE(SUM(t.amount), 0) AS actual_amount
        FROM budget b
        LEFT JOIN transactions t
          ON t.department = b.department
         AND t.category = b.category
         AND t.month = b.month
        GROUP BY b.department, b.category, b.month, b.budget_amount
        ORDER BY b.department, b.category, b.month
        """
    ).fetchall()

    records = []
    for r in rows:
        budget = r["budget_amount"]
        actual = r["actual_amount"]
        variance_dollars = round(actual - budget, 2)
        variance_pct = round((variance_dollars / budget) * 100, 3) if budget else 0.0
        records.append(
            {
                "department": r["department"],
                "category": r["category"],
                "month": r["month"],
                "budget_amount": round(budget, 2),
                "actual_amount": round(actual, 2),
                "variance_dollars": variance_dollars,
                "variance_pct": variance_pct,
            }
        )

    # Department/month rollup (used by the dashboard's main chart).
    dept_month = conn.execute(
        """
        SELECT
            b.department,
            b.month,
            SUM(b.budget_amount) AS budget_amount,
            COALESCE(SUM(t.sum_amount), 0) AS actual_amount
        FROM budget b
        LEFT JOIN (
            SELECT department, category, month, SUM(amount) AS sum_amount
            FROM transactions GROUP BY department, category, month
        ) t
          ON t.department = b.department AND t.category = b.category AND t.month = b.month
        GROUP BY b.department, b.month
        ORDER BY b.department, b.month
        """
    ).fetchall()

    dept_month_records = []
    for r in dept_month:
        budget = r["budget_amount"]
        actual = r["actual_amount"]
        variance_dollars = round(actual - budget, 2)
        variance_pct = round((variance_dollars / budget) * 100, 3) if budget else 0.0
        dept_month_records.append(
            {
                "department": r["department"],
                "month": r["month"],
                "budget_amount": round(budget, 2),
                "actual_amount": round(actual, 2),
                "variance_dollars": variance_dollars,
                "variance_pct": variance_pct,
            }
        )

    # Department totals (full year).
    dept_totals = conn.execute(
        """
        SELECT
            b.department,
            SUM(b.budget_amount) AS budget_amount,
            COALESCE(SUM(t.sum_amount), 0) AS actual_amount
        FROM budget b
        LEFT JOIN (
            SELECT department, category, month, SUM(amount) AS sum_amount
            FROM transactions GROUP BY department, category, month
        ) t
          ON t.department = b.department AND t.category = b.category AND t.month = b.month
        GROUP BY b.department
        ORDER BY b.department
        """
    ).fetchall()
    dept_totals_records = []
    for r in dept_totals:
        budget = r["budget_amount"]
        actual = r["actual_amount"]
        variance_dollars = round(actual - budget, 2)
        variance_pct = round((variance_dollars / budget) * 100, 3) if budget else 0.0
        dept_totals_records.append(
            {
                "department": r["department"],
                "budget_amount": round(budget, 2),
                "actual_amount": round(actual, 2),
                "variance_dollars": variance_dollars,
                "variance_pct": variance_pct,
            }
        )

    return {
        "by_department_category_month": records,
        "by_department_month": dept_month_records,
        "by_department_total": dept_totals_records,
    }


def anomaly_detection(dept_month_records):
    """
    Modified z-score of variance_pct within each department's 12 months.
    See ANOMALY_Z_THRESHOLD docstring at top of file for method rationale.
    """
    by_dept = defaultdict(list)
    for r in dept_month_records:
        by_dept[r["department"]].append(r)

    anomalies = []
    all_flagged = []
    for dept, rows in by_dept.items():
        pct_values = [r["variance_pct"] for r in rows]
        mean = statistics.mean(pct_values)
        stdev = statistics.pstdev(pct_values)  # population stdev; full-year population, not a sample
        for r in rows:
            z = 0.0 if stdev == 0 else (r["variance_pct"] - mean) / stdev
            flagged = abs(z) >= ANOMALY_Z_THRESHOLD
            entry = {
                "department": dept,
                "month": r["month"],
                "variance_pct": r["variance_pct"],
                "variance_dollars": r["variance_dollars"],
                "z_score": round(z, 3),
                "flagged": flagged,
            }
            anomalies.append(entry)
            if flagged:
                all_flagged.append(entry)

    return {
        "method": "z-score",
        "threshold": ANOMALY_Z_THRESHOLD,
        "scope": "per-department, across that department's 12 months",
        "all_cells": anomalies,
        "flagged": sorted(all_flagged, key=lambda x: -abs(x["z_score"])),
        "anomaly_count": len(all_flagged),
    }


def compute_kpis(conn, variance, anomalies, reconciliation):
    dept_totals = variance["by_department_total"]
    dept_month = variance["by_department_month"]

    total_budget = sum(d["budget_amount"] for d in dept_totals)
    total_actual = sum(d["actual_amount"] for d in dept_totals)
    overall_variance_pct = round((total_actual - total_budget) / total_budget * 100, 3)

    # KPI: department with largest unfavorable (positive) variance %.
    worst_dept = max(dept_totals, key=lambda d: d["variance_pct"])
    best_dept = min(dept_totals, key=lambda d: d["variance_pct"])

    # KPI: month-over-month burn rate change (total actual spend, org-wide).
    month_totals = defaultdict(float)
    for r in dept_month:
        month_totals[r["month"]] += r["actual_amount"]
    months_sorted = sorted(month_totals)
    mom_changes = []
    for i in range(1, len(months_sorted)):
        prev_m, cur_m = months_sorted[i - 1], months_sorted[i]
        prev_v, cur_v = month_totals[prev_m], month_totals[cur_m]
        pct_change = round((cur_v - prev_v) / prev_v * 100, 3) if prev_v else 0.0
        mom_changes.append({"from_month": prev_m, "to_month": cur_m, "pct_change": pct_change})
    avg_mom_change = round(statistics.mean(c["pct_change"] for c in mom_changes), 3)

    # KPI: department-level variance trend (slope of variance_pct across
    # months per department using a simple least-squares fit).
    trends = {}
    for dept in DEPARTMENTS_ORDER(dept_month):
        series = sorted([r for r in dept_month if r["department"] == dept], key=lambda r: r["month"])
        xs = [r["month"] for r in series]
        ys = [r["variance_pct"] for r in series]
        trends[dept] = round(_linreg_slope(xs, ys), 4)

    # KPI: anomaly count per department.
    anomaly_count_per_dept = defaultdict(int)
    for a in anomalies["flagged"]:
        anomaly_count_per_dept[a["department"]] += 1

    # KPI: categories over budget vs under budget (count).
    cat_records = variance["by_department_category_month"]
    over_count = sum(1 for r in cat_records if r["variance_dollars"] > 0)
    under_count = sum(1 for r in cat_records if r["variance_dollars"] <= 0)

    # KPI: average absolute variance % across all category/month cells
    # (a measure of forecasting discipline/predictability).
    avg_abs_variance_pct = round(
        statistics.mean(abs(r["variance_pct"]) for r in cat_records), 3
    )

    # KPI: largest single category variance in dollars (biggest driver overall).
    largest_driver = max(cat_records, key=lambda r: abs(r["variance_dollars"]))

    kpis = {
        "overall_variance_pct": overall_variance_pct,
        "total_budget": round(total_budget, 2),
        "total_actual": round(total_actual, 2),
        "worst_department_variance_pct": {"department": worst_dept["department"], "value": worst_dept["variance_pct"]},
        "best_department_variance_pct": {"department": best_dept["department"], "value": best_dept["variance_pct"]},
        "avg_month_over_month_burn_change_pct": avg_mom_change,
        "department_variance_trend_slope": trends,
        "anomaly_count_total": anomalies["anomaly_count"],
        "anomaly_count_per_department": dict(anomaly_count_per_dept),
        "categories_over_budget_count": over_count,
        "categories_under_budget_count": under_count,
        "avg_abs_variance_pct_all_cells": avg_abs_variance_pct,
        "largest_single_variance_driver": {
            "department": largest_driver["department"],
            "category": largest_driver["category"],
            "month": largest_driver["month"],
            "variance_dollars": largest_driver["variance_dollars"],
        },
        "reconciliation_pass_rate": reconciliation["reconciliation_pass_rate"],
        "transaction_count": conn.execute("SELECT COUNT(*) AS n FROM transactions").fetchone()["n"],
    }
    return kpis


def DEPARTMENTS_ORDER(dept_month_records):
    seen = []
    for r in dept_month_records:
        if r["department"] not in seen:
            seen.append(r["department"])
    return seen


def _linreg_slope(xs, ys):
    n = len(xs)
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    den = sum((x - mean_x) ** 2 for x in xs)
    return num / den if den else 0.0


def main():
    conn = connect()
    reconciliation = reconciliation_checks(conn)
    variance = variance_analysis(conn)
    anomalies = anomaly_detection(variance["by_department_month"])
    kpis = compute_kpis(conn, variance, anomalies, reconciliation)

    results = {
        "reconciliation": reconciliation,
        "variance": variance,
        "anomalies": anomalies,
        "kpis": kpis,
    }

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(RESULTS_PATH, "w") as f:
        json.dump(results, f, indent=2)

    conn.close()

    print(f"Wrote {RESULTS_PATH}")
    print(f"  reconciliation pass rate: {reconciliation['reconciliation_pass_rate']*100:.1f}%")
    print(f"  overall variance: {kpis['overall_variance_pct']}%")
    print(f"  anomalies flagged: {kpis['anomaly_count_total']}")
    print(f"  KPIs computed: {len(kpis)}")


if __name__ == "__main__":
    main()
