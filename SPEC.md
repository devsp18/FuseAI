# FUSE specification

## Purpose

Help a finance team get from raw transactions to reviewed, explained variances faster, without letting an AI-drafted sentence put a wrong number in front of leadership.

## Acceptance criteria

The project exists to back these two statements. Each is mapped to what proves it.

> Engineered an AI-powered finance agent using Python and SQL to streamline financial data retrieval and budget variance analysis across 50,000+ synthetic transaction records and 4 departments, tracking 15 financial KPIs and automating reconciliation and anomaly detection.

| Claim | Evidence |
|---|---|
| AI-powered finance agent, Python and SQL | `fuse/agent/` (provider interface, SQL-backed retrieval tools, narrator); all analysis is SQL via SQLAlchemy |
| Financial data retrieval | `fuse/agent/retrieval.py`; `fuse ask` and the dashboard Ask tab answer scoped questions from SQL |
| Budget variance analysis | `fuse/variance/`; `tests/test_variance.py` cross-checks against independent pandas |
| 50,000+ synthetic transactions | 62,824 at the default seed; `tests/test_datagen.py::test_default_dataset_has_50k_plus_transactions_across_4_departments` |
| 4 departments | Engineering, Sales, Marketing, Operations; same test |
| 15 financial KPIs | `fuse/kpi/definitions.py`; `tests/test_kpi.py` asserts exactly 15 and that this file lists the same 15 |
| Automated reconciliation | `fuse/reconciliation/`; `tests/test_reconciliation.py` checks every injected discrepancy gets the right status |
| Automated anomaly detection | `fuse/anomaly/`; `tests/test_anomaly.py` checks precision and recall against injected labels |

> Designed a source-grounded verification framework to validate AI-generated financial insights against underlying data, successfully detecting 4/4 deliberately injected false claims, and built an interactive dashboard to support financial reporting and strategic decision-making.

| Claim | Evidence |
|---|---|
| Source-grounded verification of AI insights | `fuse/verification/`; every claim is checked against `FactStore`, which queries the database directly |
| 4/4 deliberately injected false claims detected | `tests/test_verification_eval.py`; results in `docs/evaluation/verification-results.md` |
| Interactive dashboard | `fuse/dashboard/app.py`; `tests/test_dashboard.py` |

## Functional requirements

1. Generate 50,000+ transactions across exactly 4 departments with a fixed, documented seed; the same seed must reproduce identical data.
2. Store data in a SQL database through a versioned schema; SQLite by default, PostgreSQL by setting `FUSE_DATABASE_URL`.
3. Compute the 15 KPIs below for any month range and department subset.
4. Compute budget vs. actual variance by department, category, month and their combinations, and flag material variances.
5. Reconcile every transaction to the general ledger and classify each exception.
6. Detect anomalous transactions and list them with context.
7. Generate plain-English commentary on flagged variances through a pluggable LLM provider.
8. Verify every factual claim in that commentary against the database before display; suppress or flag anything contradicted or unverifiable, with the reason.
9. Pass an evaluation with exactly 4 deliberately false claims and a set of true claims: all false claims caught, no true claim flagged.
10. Serve all of the above in an interactive Streamlit dashboard with date-range and department filters.

## Non-functional requirements

- **Deterministic by default.** The default LLM provider is a deterministic fake; tests and CI never call a paid or external service.
- **No secrets in the repository.** The optional OpenAI key is read from the environment only (see SECURITY.md).
- **Portable SQL.** No dialect-specific date functions; months are stored as `YYYY-MM` strings. The full suite runs on SQLite and PostgreSQL in CI.
- **Fail closed.** Any claim the verifier cannot check is treated as unverified, never passed through.
- **Fast.** A full build (generate, load, reconcile, detect) takes a few seconds on a laptop; the test suite runs in under a minute.

## The 15 KPIs

All KPIs are computed for a scope: an inclusive month range plus optional departments. Monetary values are USD. Positive variance means over budget (unfavourable).

| # | Key | Name | Formula | Purpose |
|---|---|---|---|---|
| 1 | `total_actual_spend` | Total actual spend | SUM(transactions.amount) in scope | Headline spend for the selected departments and months |
| 2 | `total_budget` | Total budget | SUM(budget.amount) in scope | The plan spend is measured against |
| 3 | `budget_variance_usd` | Budget variance ($) | total_actual_spend - total_budget | Dollar over (+) or under (-) plan |
| 4 | `budget_variance_pct` | Budget variance (%) | (total_actual_spend - total_budget) / total_budget | Variance normalised by plan size, comparable across departments |
| 5 | `avg_monthly_burn` | Average monthly burn | total_actual_spend / months in scope | Run-rate of spend |
| 6 | `spend_trend_3m` | 3-month spend trend | SUM(actual, last 3 months to scope end) / SUM(actual, 3 months before) - 1 | Whether burn is accelerating, smoothing single-month noise |
| 7 | `mom_growth` | Month-over-month growth | actual(scope end month) / actual(previous month) - 1 | Most recent change in spend |
| 8 | `yoy_growth` | Year-over-year growth | SUM(actual in scope) / SUM(actual, same months one year earlier) - 1 | Growth net of seasonality; empty when prior-year months are not in the data |
| 9 | `recon_match_rate` | Reconciliation match rate | matched transactions / all transactions in scope | Share of the subledger that ties to the general ledger |
| 10 | `unreconciled_exposure` | Unreconciled exposure | SUM(exposure) over non-matched reconciliation results in scope | Dollars needing investigation before close |
| 11 | `anomaly_count` | Anomalous transactions | COUNT(anomaly_flags) in scope (robust z > 3.5) | Review workload |
| 12 | `anomaly_rate` | Anomaly rate | anomaly_count / COUNT(transactions) in scope | Review load normalised by volume |
| 13 | `over_budget_cell_share` | Over-budget line share | share of department x category x month lines with variance_pct > +5% | How widespread overspend is, versus one large miss |
| 14 | `top_variance_driver` | Top variance driver | department x category with the largest abs(actual - budget) in scope | Where to look first (value is the variance, label names the line) |
| 15 | `top10_vendor_concentration` | Top-10 vendor concentration | SUM(spend with top 10 vendors) / SUM(spend), excluding Payroll and Commissions | Supplier concentration risk and leverage |

Notes:
- KPIs 6 to 8 are anchored at the scope's end month and may read months before the scope start (for example, MoM for January compares against December).
- "Exposure" per reconciliation status is defined in `fuse/reconciliation/engine.py`: the missing amount, the extra duplicated posting, the absolute amount difference, the full amount for timing differences, or the orphan ledger amount.
- Material variance (used to pick what the agent narrates): abs(variance) >= 10% of budget and >= $10,000.

## Scope

In scope: synthetic data generation, SQL storage, variance, reconciliation, anomaly detection, KPIs, LLM narrative through a provider interface, claim verification, CLI and dashboard, tests and CI.

## Non-goals

- Ingesting real ERP or bank data, or any real company's data.
- Forecasting, budgeting workflows or approvals.
- Authentication, multi-user access or hosted deployment.
- Proving accuracy of a production LLM; the evaluation demonstrates detection of known error types, not a benchmark score.
- Infrastructure beyond a single Docker image (no Kubernetes or Terraform).

## Current limitations

- Data patterns are designed (seasonality, four documented shocks, injected outliers and reconciliation breaks), so analysis results are cleaner than real-world data would give.
- The verification evaluation is 14 hand-labelled claims (4 false, 10 true). It shows each false-claim type is caught; it does not estimate performance on real model output.
- Claim extraction is rule-based and matches the phrasings the system prompt requests. Other phrasings are withheld as unverifiable (safe, but more conservative than a semantic parser).
- Causal claims are verifiable only as "driven by <category>", checked against the largest same-direction category variance. Any other stated cause is withheld.
- The OpenAI provider is implemented but has not been run against the live API in this repository.
- Anomaly detection measures 85.7% precision and 81.0% recall against injected outliers at the default seed.
