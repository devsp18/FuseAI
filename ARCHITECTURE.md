# Architecture

## Data flow

```mermaid
flowchart TD
    subgraph Build["fuse build (pipeline.py)"]
        G["datagen.generate(seed)"] --> L["db.load_dataset<br/>migrations + bulk insert"]
        L --> REC["reconciliation.run_reconciliation"]
        L --> AN["anomaly.run_detection"]
    end
    REC --> T1[("reconciliation_results")]
    AN --> T2[("anomaly_flags")]
    L --> T0[("departments, categories, budget,<br/>transactions, ledger_entries")]

    subgraph Analyse["per request, for a Scope (months + departments)"]
        T0 --> VAR[variance]
        T0 --> KPI[kpi]
        T1 --> KPI
        T2 --> KPI
        VAR --> RET["agent.retrieval<br/>facts JSON"]
        T2 --> RET
        RET --> P["LLMProvider.complete(system, prompt)"]
        P --> EX["verification.extractor<br/>claims per sentence"]
        T0 --> FS["verification.facts.FactStore<br/>independent SQL"]
        T2 --> FS
        EX --> CH[verification.checker]
        FS --> CH
    end
    CH --> OUT["VerificationReport<br/>shown: supported sentences<br/>withheld: the rest + reason"]
    KPI --> UI["dashboard / CLI"]
    VAR --> UI
    OUT --> UI
```

Generation, loading and the two batch analyses (reconciliation and anomaly scoring) run once per build and persist their results. Variance, KPIs, narrative and verification run on demand for whatever scope the user selects, so filters are always computed from the database rather than precomputed.

## Module boundaries

| Module | Responsibility | Depends on |
|---|---|---|
| `fuse/datagen` | Seeded generation of departments, categories, budget, transactions, ledger, ground-truth labels. Pure pandas/numpy; knows nothing about storage. | - |
| `fuse/db` | SQLAlchemy Core schema, ordered migrations (`schema_version` table), reporting views, engine creation, bulk load. | datagen (types only) |
| `fuse/scope.py` | The `Scope` filter model and the SQL helper that every engine uses. | - |
| `fuse/variance` | Budget vs. actual at six levels, materiality, flagged department-months with their driver category. | scope |
| `fuse/reconciliation` | Transaction-to-ledger matching, exception classification, exposure. | db, scope |
| `fuse/anomaly` | Robust z-score scoring and persisted flags. | db, scope |
| `fuse/kpi` | The 15 KPI definitions and their SQL computation. | variance, scope |
| `fuse/agent` | `LLMProvider` interface, `FakeLLMProvider`, optional `OpenAIProvider`, retrieval tools, prompt, `FinanceAgent`. | variance, anomaly, verification |
| `fuse/verification` | Claim models, parsing, extraction, fact store, checker, evaluation harness. | scope (SQL helper only) |
| `fuse/dashboard` | Streamlit UI. Presentation only; calls the modules above. | everything |

`verification` deliberately does not import `variance`, `kpi` or `agent`. The numbers it checks against come from its own SQL in `facts.py`. If the variance engine had a bug, the agent's facts and the verifier's ground truth would disagree and the sentence would be withheld, instead of the bug confirming itself.

## Database

- Dimension tables `departments` and `categories`; fact tables `budget` (department x category x month), `transactions`, `ledger_entries`.
- Label tables `label_anomalies` and `label_reconciliation` hold the generator's ground truth. Only tests read them; `tests/test_anomaly.py` asserts the detector source never references them.
- Output tables `anomaly_flags` and `reconciliation_results`.
- Views `v_transactions` and `v_budget` join the dimensions so analytical queries read naturally.
- Months are stored as `YYYY-MM` strings, so grouping and range filters need no dialect-specific date functions. The full test suite runs against SQLite and PostgreSQL in CI.
- SQLite connections enable `PRAGMA foreign_keys=ON` so referential integrity behaves the same as on PostgreSQL. This caught a real bug: reloading deleted parent tables before the outputs that reference them.
- Migrations are an ordered list of Python functions recorded in `schema_version`; `migrate()` applies only pending ones. Alembic would be the next step if the schema started changing often.

## Variance

`variance(engine, scope, level)` aggregates a single SQL query, budget LEFT JOIN actuals at department x category x month, to any of six levels. Every level sums to the same total (tested). A variance is **material** when abs(variance) >= 10% of budget and >= $10,000; both bars are needed so that neither a 40% miss on a $2,000 line nor a 1% miss on payroll reaches the agent. For each material department-month, the **driver** is the category with the largest variance in the same direction as the total.

## Reconciliation

Each transaction is matched to the ledger on `reference_id`. Classification, in priority order:

1. `missing_in_ledger`: no ledger entry with that reference.
2. `duplicate_in_ledger`: more than one entry.
3. `amount_mismatch`: amounts differ by more than half a cent.
4. `timing_difference`: posted more than 5 days from the transaction date (a cut-off risk at month end).
5. `matched`: otherwise.

Ledger entries with no source transaction are `unmatched_ledger_entry`. The join runs in SQL; date arithmetic runs in pandas to keep the SQL portable. Against the generator's labels, every injected discrepancy (1,256 at the default seed) is classified correctly and no clean transaction is flagged.

## Anomaly detection: method and why

**Method.** Robust (modified) z-score on log(amount), within each department x category group:

```
robust_z = 0.6745 * (log(amount) - median) / MAD
```

A transaction is flagged when robust_z > 3.5 (the Iglewicz and Hoaglin cut-off). Groups with fewer than 30 transactions are not scored.

**Why this method:**

- **Log scale.** Spend amounts are right-skewed (lognormal-like). On the raw scale, a few large legitimate invoices dominate the spread; on the log scale the bulk is roughly symmetric and a 10x outlier stands out clearly.
- **Median and MAD instead of mean and standard deviation.** A plain z-score is computed from statistics the outliers themselves inflate, which masks them. Median/MAD has a 50% breakdown point.
- **Per department x category.** "Large" means different things for an office-supplies receipt and a payroll run. Pooling would flag every payroll entry and miss every inflated stationery order.
- **Upper tail only.** Unusually large spend is the financial risk worth an analyst's time; unusually small purchases are not.
- **Not IQR.** IQR fences are coarser in the tails and harder to set consistently across groups of very different size.
- **Not isolation forest.** It adds a model dependency and randomness, needs tuning, and its scores are hard to explain to a reviewer. "This payment is 18x the usual payroll amount for this team, z = 12.9" is something a controller can act on.

**Measured performance** against the 126 injected outliers at the default seed: 119 flagged, 102 true positives, so **precision 0.857, recall 0.810**. All 24 misses fall in the four categories with the widest natural spread (Paid Media, Office Supplies, Cloud Infrastructure, Travel & Entertainment, lognormal sigma 0.55 to 0.60). There even a 10x transaction can sit below the 3.5 cut-off: missed outliers have a median multiplier of 9.7x, against 13.3x for caught ones. The 17 false positives are ordinary tail values of the generated distributions, spread across six categories. `tests/test_anomaly.py` asserts floors of 0.80 precision and 0.75 recall so regressions fail.

## The agent

1. **Retrieve.** `variance_findings()` selects material department-months in scope and enriches each with its driver category, month-over-month change and anomaly count, all from SQL.
2. **Prompt.** The facts are serialised into a `<facts>` JSON block. The system prompt requires using only those figures, naming the department and month in every sentence, exact formats, and no speculation about causes not in the facts.
3. **Complete.** `LLMProvider.complete(system, prompt)` is the only model call.
   - `FakeLLMProvider` (default, all tests) parses the facts block and writes from templates. It is deterministic and offline. Its `inject` option appends extra sentences, which is how the evaluation simulates a hallucinating model.
   - `OpenAIProvider` calls the chat completions API at temperature 0. It is only constructed when `OPENAI_API_KEY` is set; otherwise construction raises and the dashboard falls back to the fake provider with a visible notice.
4. **Verify.** Each paragraph goes through the verifier; only supported sentences are shown.

Questions (`fuse ask`, dashboard Ask tab) follow the same path: a deterministic parser finds the metric, department, category and period; `answer_facts()` retrieves the figures; the provider phrases the answer; the verifier checks it.

## Verification framework

```mermaid
flowchart LR
    T[draft text] --> S[split into sentences]
    S --> E["extract claims<br/>(per sentence)"]
    E --> C1[actual / budget]
    E --> C2[variance: direction, $, %]
    E --> C3[trend: MoM / YoY]
    E --> C4[anomaly count]
    E --> C5[ranking]
    E --> C6["driver / cause"]
    E --> C7[unparsed number]
    C1 & C2 & C3 & C4 & C5 & C6 --> K{"check vs FactStore SQL"}
    C7 --> U[unverifiable]
    K --> SUP[supported]
    K --> CON[contradicted]
    K --> U
    SUP & CON & U --> R{all supported?}
    R -->|yes| SHOW[sentence shown]
    R -->|no| HOLD[sentence withheld + reasons]
```

**Extraction.** Each sentence is resolved against the vocabulary actually in the database (department and category names) and against period expressions ("July 2025", "2025-07", "Q4 2025", "FY2025", "March 2025 through May 2025"). Claim patterns then match amounts, budgets, over/under-budget statements (with or without figures), month-over-month and year-over-year trends, anomaly counts, "largest ... of any department" rankings, and causal phrases ("driven by", "due to", "because of", ...).

**Fail-closed rules:**

- Any number in a sentence that is not consumed by a claim or a period becomes an `unparsed_number` claim, which is always unverifiable. A model cannot slip in a figure the framework does not understand.
- A claim with no period, two periods, two departments, or a period outside the data is unverifiable.
- A causal claim is checkable only if the cause names a category; that category must be the largest same-direction contributor to the variance. Any other cause ("a new office lease", "a hiring push") is unverifiable, because nothing in the ledger can support it.

**Tolerances** follow the precision the sentence displays: "$1.2M" is checked to +/- $50K and "$190,564.50" to +/- half a cent. On top of that is a 0.1% materiality floor for money (so "$2,270,000" for $2,270,786.34 passes and "$2,260,000" fails) and 0.05 percentage points for percentages. Rounding the way a person would is accepted; being wrong is not.

**Display rule.** A sentence is shown only if every claim in it is supported. Contradicted and unverifiable sentences are withheld, listed with their reasons, and counted. Sentences with no factual claims (for example "Suggested next step: review Facilities commitments") pass.

**Evaluation.** `fuse/verification/evaluation.py` runs a labelled fixture through the verifier. `tests/test_verification_eval.py` asserts that all 4 injected false claims are caught, each for the expected reason, that no true claim is flagged, and that an end-to-end agent run with the false sentences injected withholds exactly those sentences.

## Dashboard

Streamlit with Plotly. Theme, fonts and chart colours are set in `.streamlit/config.toml` using Streamlit's native `[theme.light]` and `[theme.dark]` sections, not injected CSS. Departments own fixed categorical colour slots, so a department keeps its colour whatever the filter. That palette was checked with a colour-vision-deficiency validator in both modes (worst adjacent CVD delta E 9.1 light, 8.4 dark). Variance uses a blue/red diverging scale with a grey midpoint, with the red arm computed to mirror the blue arm's lightness. Every chart has a table view. Data functions are cached per scope with `st.cache_data`.
