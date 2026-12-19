# FUSE — Finance & Strategy Agent

FUSE is a working, end-to-end demo of an AI-powered finance analysis
pipeline: it generates synthetic financial transactions, runs real SQL
variance analysis against them, drafts plain-English commentary on the
results, and then **independently re-checks every factual claim that
commentary makes** before showing it to anyone. It was built as a portfolio
project for FP&A / finance-and-strategy roles — specifically to demonstrate
*"applying AI tools for financial analysis and process improvement,
including verifying the accuracy of AI-generated outputs,"* which several
finance-and-strategy job postings (including rotational-program postings)
list as a requirement.

**All data in this project is synthetic.** `data_generation/generate_data.py`
produces a fictional 12-month, 4-department dataset with a fixed random seed.
No real company, vendor, employee, or financial figure appears anywhere in
this repository, and the dashboard says so in a banner on every page.

## The business problem

A finance team closing the books each month has to answer "where did we
miss the plan, and why?" across every department and category. That means:
pulling actuals, comparing them to budget, finding the handful of numbers
that actually matter (large or unusual variances) out of hundreds of
line items, and writing commentary that explains them — today, almost
entirely by hand in spreadsheets. It's slow, and it's exactly the kind of
repetitive-but-judgment-adjacent work that AI tools are now being pointed
at. The catch is that an LLM asked to "explain this variance" will
confidently generate a plausible-sounding number that is simply wrong, and a
finance team cannot afford to put a hallucinated figure in front of
leadership. FUSE's answer to that is the verification layer described below:
treat AI commentary as a draft from a junior analyst, not as ground truth.

## Architecture / data flow

```
data_generation/   →   analysis/        →   insights/           →   verification/        →   dashboard/
(synthetic txns)       (SQL variance,       (plain-English          (re-derive every           (reads the three
                        reconciliation,      commentary per          claim from ground          JSON outputs,
                        z-score anomaly      department/month,       truth; label VERIFIED       bundled into
                        detection, 15        rule-based by           / UNVERIFIED)               data.js)
                        KPIs)                default, optional
                                             OpenAI)
```

Run the whole thing with:

```bash
./run_pipeline.sh
```

which regenerates every file under `data/` from scratch (data generation →
analysis → insights → verification → verification self-test → dashboard data
bundle), in order, so every number on the dashboard traces back to a script
that was actually executed. Then open `dashboard/index.html` directly in a
browser (no server needed — all data is inlined at build time), or serve the
`dashboard/` folder (e.g. via GitHub Pages).

### 1. Data generation (`data_generation/generate_data.py`)

Builds a SQLite database (`data/fuse.db`, gitignored — regenerate it with
`run_pipeline.sh`) with two tables:

- `budget`: a planned dollar figure per department × category × month (4
  departments, 4 categories each, 12 months = 192 cells), with mild
  seasonality (e.g. a Q4 marketing/sales push, a January dip).
- `transactions`: 50,000+ individual transaction rows (53,961 in the
  committed run), each with a vendor, description, dollar amount, and a
  day-of-month, that roll up exactly to the budget cells above. A handful of
  department/months are deliberately pushed into unusual variance (see
  `INJECTED_ANOMALIES` in the script) so the anomaly detector downstream has
  genuine signal to find, not noise it has to invent.

Everything is generated with a fixed seed (`SEED = 42`), so the dataset and
every number computed from it are reproducible.

### 2. Analysis pipeline (`analysis/run_analysis.py`)

Runs real SQL (via Python's `sqlite3`, with hand-written `GROUP BY`/`JOIN`
queries — not pandas doing the aggregation) to produce:

- **Variance analysis**: budget vs. actual, in dollars and percent, at the
  department/category/month, department/month, and department/year levels.
- **Reconciliation checks**: category-level sums tie out to department-level
  sums; no transaction references a budget cell that doesn't exist; SQL's
  own `SUM()` agrees with an independent Python-side summation. All three
  checks pass on the generated dataset (100% reconciliation pass rate).
- **Anomaly detection**: see "Anomaly detection method" below.
- **15 KPIs**, including overall variance %, best/worst department variance,
  average month-over-month burn-rate change, a linear variance trend slope
  per department, anomaly counts per department, categories over vs. under
  budget, and the single largest dollar variance driver.

Results are persisted to `data/analysis_results.json` — the dashboard never
recomputes any of this.

#### Anomaly detection method & parameters

**Method:** modified z-score on `variance_pct`, computed **per department**
across that department's 12 months (not pooled across departments, since
departments have very different natural volatility — e.g. lumpy hardware
purchases vs. steady facilities rent). A department/month cell is flagged
when `|z| ≥ 2.0`.

**Why z-score over IQR:** with only 12 monthly observations per department,
IQR fences are unstable and sensitive to which 1–2 points happen to be
extreme. A z-score threshold of 2.0 is also easier to defend to a
non-technical reviewer ("more than two standard deviations from this
department's typical month") than quartile arithmetic.

### 3. AI insight layer (`insights/generate_insights.py`)

Two interchangeable backends, selected automatically:

- **Rule-based (default, always on):** a deterministic template fills in
  the department, month, dollar variance, percent variance, direction, and
  largest contributing category for each department/month cell. Zero
  external dependencies, no API key, no network call — this is what runs
  out of the box.
- **OpenAI (optional):** if the `OPENAI_API_KEY` environment variable is
  set, insight generation routes through a real `openai` chat completion
  instead, for less template-y prose. If the key is absent, or the `openai`
  package isn't installed, this path is skipped silently and the pipeline
  falls back to rule-based — insight generation never blocks on this. The
  key is never hardcoded, logged, or printed anywhere in this repository.

Either way, every resulting commentary string is treated identically by the
verification layer below — the framework doesn't care whether the words
came from a template or a live LLM call.

### 4. Verification framework (`verification/`) — the differentiating piece

This is the part of FUSE built to answer "how do you verify AI output,"
directly:

1. `verify_claims.py` parses each commentary string with regexes to extract
   its factual claims: a dollar figure, a percent figure, a direction
   (over/under budget), and a named "largest contributing category."
2. Each claim is **independently re-derived** from `analysis_results.json`
   (the ground truth, produced entirely by the SQL/analysis layer with no
   LLM involved) — the verifier never trusts the commentary's own math.
3. Each claim is compared against ground truth within a documented
   tolerance (below) and labeled `VERIFIED` or `UNVERIFIED`. A claim the
   regex can't even find in the text is marked `UNVERIFIED`, never silently
   skipped.
4. Results, including an aggregate and per-claim-type pass rate, are written
   to `data/verification_results.json`.

**Tolerances** (documented so each can be defended in an interview):
- Dollar claims: within **$1.00** or **0.5%** of the ground-truth magnitude,
  whichever is larger — a fixed cent-level tolerance would be unreasonably
  tight on a six-figure variance.
- Percent claims: within **0.2 percentage points**.
- Direction and largest-driver category: exact match required.

**`verification/test_verification.py`** is a self-test that proves the
checker actually catches errors rather than rubber-stamping everything: it
takes a real, verified commentary string and deliberately corrupts it (an
inflated dollar figure, a flipped over/under direction, a fabricated
category name, and a sentence with no extractable claims at all), then
asserts each corrupted case gets flagged `UNVERIFIED`. All 5 self-test cases
pass (`python3 verification/test_verification.py`).

**Why the current run shows a 100% verification pass rate:** the default
rule-based commentary generator is a deterministic template filled in
directly from the same ground truth the verifier checks against, so it is
expected to always verify cleanly — the self-test above (not the live
pipeline run) is the actual proof that the framework catches errors; it
would matter most once the OpenAI backend (or any other free-text generator
prone to arithmetic slips) is in the loop.

### 5. Dashboard (`dashboard/`)

A single static HTML/CSS/JS page — **deliberately not Power BI.** Power BI's
authoring experience needs the paid Desktop application (not available in
this environment), and a finished `.pbix` report isn't viewable via a public
link the way a web page is, which matters for a portfolio piece meant to be
shared with a reviewer. The substitution preserves the same deliverable
(an interactive variance dashboard with charts, a KPI summary, and
drill-down detail) without a licensing or distribution dependency.

- `dashboard/build_dashboard_data.py` bundles the three pipeline JSON
  outputs into `dashboard/data.js` as a single `window.FUSE_DATA` object.
  This is deliberate: the page needs to work both opened directly as a
  `file://` URL and hosted on GitHub Pages, and browsers block `fetch()` of
  local JSON under `file://`, so the data is inlined as a JS literal at
  build time instead of fetched at runtime.
- Charts (budget-vs-actual bars, the monthly variance trend) are hand-rolled
  inline SVG with real hover tooltips — no charting library — for full
  control over the look.
- Sections: a plain-English problem statement, a top-line metric strip,
  budget-vs-actual by department, flagged anomalies (full table, sorted by
  |z-score|), and AI insights shown next to their verification status, with
  a filter to show verified/unverified only.
- The **"analyst time saved" estimate** on the metric strip is explicitly
  labeled as an assumption, not a measurement: it assumes ~6 minutes of
  manual analyst time per department/month variance line (pulling the
  ledger, computing the variance, identifying the driver, drafting the
  sentence) against the pipeline's actual measured runtime of well under a
  second for all 48 lines in this dataset. The assumption is stated in the
  sidebar and in the metric's own footnote — never asserted as a hard fact.

## Repository layout

```
data_generation/generate_data.py      synthetic transaction + budget generator
analysis/run_analysis.py              SQL variance, reconciliation, anomaly detection, KPIs
insights/generate_insights.py         rule-based (default) / optional OpenAI commentary
verification/verify_claims.py         claim extraction + independent re-derivation + scoring
verification/test_verification.py     self-test: deliberately-wrong claims must be caught
dashboard/                            static HTML/CSS/JS dashboard (+ its data-bundling script)
data/                                 generated artifacts (fuse.db is gitignored; JSON outputs are committed)
run_pipeline.sh                       runs all of the above, in order
STATUS.md                             honest build status: what works, what's simplified, what's next
```

## Assumptions (for interview defensibility)

| Assumption | Value | Where |
|---|---|---|
| Variance convention | `(actual − budget) / budget`; positive = unfavorable | `analysis/run_analysis.py` |
| Anomaly detection | z-score, `|z| ≥ 2.0`, per department across its 12 months | `analysis/run_analysis.py` |
| Dollar claim tolerance | $1.00 or 0.5% of ground truth, whichever is larger | `verification/verify_claims.py` |
| Percent claim tolerance | 0.2 percentage points | `verification/verify_claims.py` |
| Time-saved estimate | ~6 minutes manual time per variance line (stated assumption, not measured) | `dashboard/app.js` |
| Dataset size / seed | 53,961 transactions, 192 budget cells, `SEED = 42` | `data_generation/generate_data.py` |

## Requirements

Pure standard library for the core pipeline (`sqlite3`, `json`, `re`,
`statistics`). `requirements.txt` lists `openai` as an optional dependency,
only needed if you set `OPENAI_API_KEY` and want live LLM commentary instead
of the default rule-based generator.
