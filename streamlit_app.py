"""
FUSE — Finance & Strategy Agent (Streamlit deployment)

Reads the committed, already-computed pipeline outputs under data/
(analysis_results.json, insights.json, verification_results.json) —
the same artifacts the static dashboard/ reads. Nothing here is
recomputed live or invented; every number shown came from an actual
run of run_pipeline.sh. All data is synthetic — see README.md.
"""

import json
from pathlib import Path

import pandas as pd
import streamlit as st

DATA_DIR = Path(__file__).parent / "data"

st.set_page_config(
    page_title="FUSE — Finance & Strategy Agent",
    page_icon="◆",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_data
def load_json(name: str):
    with open(DATA_DIR / name) as f:
        return json.load(f)


analysis = load_json("analysis_results.json")
insights = load_json("insights.json")
verification = load_json("verification_results.json")

kpis = analysis["kpis"]
anomalies = analysis["anomalies"]
dept_month = analysis["variance"]["by_department_month"]
dept_total = analysis["variance"]["by_department_total"]
reconciliation = analysis["reconciliation"]

MONTHS = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]

# ---------------------------------------------------------------- styling --

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap');

    html, body, [class*="css"]  { font-family: 'Inter', sans-serif; }
    .fuse-mono { font-family: 'IBM Plex Mono', monospace; }

    :root {
        --ink: #11161f;
        --slate: #4a5568;
        --slate-light: #8a94a6;
        --line: #e4e7ec;
        --blue: #2b56d6;
        --blue-soft: #eef2fd;
        --amber: #b7791f;
        --amber-soft: #fbf3e4;
        --green: #1a7f52;
        --green-soft: #e8f6ee;
    }

    .main .block-container { padding-top: 1.5rem; max-width: 1200px; }

    .fuse-banner {
        background: var(--blue-soft);
        border: 1px solid #cfdcf7;
        color: var(--ink);
        border-radius: 6px;
        padding: 10px 16px;
        font-size: 13.5px;
        margin-bottom: 1.4rem;
    }

    .fuse-title { font-size: 28px; font-weight: 700; letter-spacing: -0.02em; color: var(--ink); margin-bottom: 0; }
    .fuse-subtitle { font-size: 15px; color: var(--slate); margin-top: 2px; margin-bottom: 1.6rem; max-width: 760px; line-height: 1.5; }

    div[data-testid="stMetric"] {
        background: #fff;
        border: 1px solid var(--line);
        border-radius: 8px;
        padding: 14px 16px 10px 16px;
    }
    div[data-testid="stMetricLabel"] { font-size: 12.5px; color: var(--slate); font-weight: 500; }
    div[data-testid="stMetricValue"] { font-size: 24px; color: var(--ink); font-weight: 700; }

    .fuse-section-label {
        font-size: 12px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.06em;
        color: var(--slate-light); margin-top: 2.2rem; margin-bottom: 0.4rem;
    }

    .fuse-pill-verified {
        display: inline-block; background: var(--green-soft); color: var(--green);
        border-radius: 999px; padding: 2px 10px; font-size: 12px; font-weight: 600;
    }
    .fuse-pill-unverified {
        display: inline-block; background: var(--amber-soft); color: var(--amber);
        border-radius: 999px; padding: 2px 10px; font-size: 12px; font-weight: 600;
    }
    .fuse-assumption-note {
        font-size: 12.5px; color: var(--slate-light); margin-top: 0.3rem; font-style: italic;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ------------------------------------------------------------------ header --

st.markdown(
    '<div class="fuse-banner">◆ All data on this page is synthetic — a fictional, '
    "reproducible 12-month dataset generated for this project. No real company, "
    "vendor, or employee data appears anywhere in FUSE.</div>",
    unsafe_allow_html=True,
)

st.markdown('<div class="fuse-title">FUSE — Finance &amp; Strategy Agent</div>', unsafe_allow_html=True)
st.markdown(
    '<div class="fuse-subtitle">An AI-assisted budget-variance pipeline that drafts '
    "plain-English commentary on every department's monthly numbers — then "
    "independently re-derives and checks every factual claim that commentary makes "
    "against the underlying financial data before it reaches a reviewer.</div>",
    unsafe_allow_html=True,
)

# --------------------------------------------------------------- top KPIs --

est_minutes_per_line = 6
lines_processed = len(insights)
est_manual_minutes = lines_processed * est_minutes_per_line

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Overall variance", f"{kpis['overall_variance_pct']:+.2f}%")
c2.metric("Reconciliation pass rate", f"{kpis['reconciliation_pass_rate']*100:.0f}%")
c3.metric("Anomalies flagged", kpis["anomaly_count_total"])
c4.metric("AI-claim verification", f"{verification['summary']['pass_rate']*100:.0f}%")
c5.metric("Est. analyst time offset", f"~{est_manual_minutes} min", help=(
    f"Assumption, not a measurement: ~{est_minutes_per_line} min of manual analyst time "
    f"per department/month commentary line, against the pipeline's actual runtime of "
    f"well under a second for all {lines_processed} lines in this dataset."
))
st.markdown(
    '<div class="fuse-assumption-note">Time-offset figure is a stated assumption '
    "(see tooltip), not a measured outcome — flagged here deliberately rather than "
    "presented as a hard fact.</div>",
    unsafe_allow_html=True,
)

# ------------------------------------------------------- budget vs actual --

st.markdown('<div class="fuse-section-label">Budget vs. Actual — by department</div>', unsafe_allow_html=True)

dept_df = pd.DataFrame(dept_total) if isinstance(dept_total, list) else pd.DataFrame(dept_total).T.reset_index(names="department")
left, right = st.columns([3, 2])

with left:
    chart_df = dept_df.set_index("department")[["budget_amount", "actual_amount"]]
    chart_df.columns = ["Budget", "Actual"]
    st.bar_chart(chart_df, color=["#8a94a6", "#2b56d6"], height=320)

with right:
    show_df = dept_df.copy()
    show_df["variance_pct"] = show_df["variance_pct"].map(lambda v: f"{v:+.2f}%")
    show_df["variance_dollars"] = show_df["variance_dollars"].map(lambda v: f"${v:,.0f}")
    show_df["budget_amount"] = show_df["budget_amount"].map(lambda v: f"${v:,.0f}")
    show_df["actual_amount"] = show_df["actual_amount"].map(lambda v: f"${v:,.0f}")
    st.dataframe(
        show_df.rename(columns={
            "department": "Dept.", "budget_amount": "Budget", "actual_amount": "Actual",
            "variance_dollars": "Variance ($)", "variance_pct": "Variance (%)",
        }),
        hide_index=True, width='stretch',
    )

# ------------------------------------------------------------ month trend --

st.markdown('<div class="fuse-section-label">Monthly variance trend — by department</div>', unsafe_allow_html=True)

trend_df = pd.DataFrame(dept_month)
trend_df["month_label"] = trend_df["month"].map(lambda m: MONTHS[m - 1])
pivot = trend_df.pivot(index="month_label", columns="department", values="variance_pct").reindex(MONTHS)
st.line_chart(pivot, height=300)

# ------------------------------------------------------------- anomalies --

st.markdown('<div class="fuse-section-label">Flagged anomalies (z-score ≥ 2.0, per department)</div>', unsafe_allow_html=True)

anomaly_cells = [c for c in anomalies["all_cells"] if c["flagged"]]
if anomaly_cells:
    an_df = pd.DataFrame(anomaly_cells)
    an_df["month"] = an_df["month"].map(lambda m: MONTHS[m - 1])
    an_df = an_df.sort_values("z_score", key=abs, ascending=False)
    an_df["variance_pct"] = an_df["variance_pct"].map(lambda v: f"{v:+.2f}%")
    an_df["variance_dollars"] = an_df["variance_dollars"].map(lambda v: f"${v:,.0f}")
    an_df["z_score"] = an_df["z_score"].map(lambda v: f"{v:+.2f}")
    st.dataframe(
        an_df[["department", "month", "variance_dollars", "variance_pct", "z_score"]].rename(columns={
            "department": "Dept.", "month": "Month", "variance_dollars": "Variance ($)",
            "variance_pct": "Variance (%)", "z_score": "Z-score",
        }),
        hide_index=True, width='stretch',
    )
else:
    st.info("No cells crossed the |z| ≥ 2.0 threshold in this run.")

# --------------------------------------------------- insights + verification --

st.markdown('<div class="fuse-section-label">AI-generated insights &amp; verification status</div>', unsafe_allow_html=True)

filter_choice = st.radio(
    "Show:", ["All", "Verified only", "Unverified only"], horizontal=True, label_visibility="collapsed",
)

records_by_key = {(r["department"], r["month"]): r for r in verification["records"]}

rows = []
for ins in insights:
    key = (ins["department"], ins["month"])
    rec = records_by_key.get(key)
    status = rec["overall_status"] if rec else "UNKNOWN"
    rows.append({
        "department": ins["department"],
        "month": MONTHS[ins["month"] - 1],
        "commentary": ins["commentary"],
        "source": ins["source"],
        "status": status,
    })

rows_df = pd.DataFrame(rows)
if filter_choice == "Verified only":
    rows_df = rows_df[rows_df["status"] == "VERIFIED"]
elif filter_choice == "Unverified only":
    rows_df = rows_df[rows_df["status"] != "VERIFIED"]

for _, row in rows_df.iterrows():
    pill = (
        '<span class="fuse-pill-verified">VERIFIED</span>'
        if row["status"] == "VERIFIED"
        else '<span class="fuse-pill-unverified">UNVERIFIED</span>'
    )
    st.markdown(
        f"**{row['department']} — {row['month']}** &nbsp; {pill}  \n{row['commentary']}",
        unsafe_allow_html=True,
    )
    st.markdown("<hr style='margin:6px 0; border-color:#e4e7ec;'>", unsafe_allow_html=True)

st.caption(
    f"{verification['summary']['verified_count']}/{verification['summary']['total_claims_checked']} "
    "insight lines verified against source data in this run. Note: the default rule-based "
    "commentary generator is a deterministic template filled from the same ground truth the "
    "verifier checks against, so a clean pass rate here is expected — the independent proof that "
    "the verification framework actually catches errors is verification/test_verification.py, "
    "which deliberately corrupts real commentary and confirms every corrupted case is flagged "
    "(5/5 pass). See README.md for the full writeup."
)

# ------------------------------------------------------------------ sidebar --

with st.sidebar:
    st.markdown("### About FUSE")
    st.write(
        "A finance team closing the books each month has to find the handful of "
        "variances that matter out of hundreds of line items, and explain them. "
        "FUSE automates the draft, then independently checks it — because an LLM "
        "asked to explain a variance can generate a plausible but wrong number, "
        "and a finance team can't put a hallucinated figure in front of leadership."
    )
    st.markdown("### Methodology")
    st.markdown(
        f"""
- **Anomaly detection:** z-score on variance %, computed per department across
  its 12 months; flagged at `|z| ≥ {anomalies['threshold']}`.
- **Verification tolerance:** dollar claims within
  `${verification['tolerances']['dollar_abs_floor']:.2f}` or
  `{verification['tolerances']['dollar_pct_tolerance']*100:.1f}%` of ground truth
  (whichever is larger); percent claims within
  `{verification['tolerances']['pct_point_tolerance']}` points.
- **Reconciliation:** {kpis['transaction_count']:,} transactions roll up
  exactly to department/category/month budget cells; checked three ways.
        """
    )
    st.markdown("### Links")
    st.markdown("[Source on GitHub](https://github.com/devsp18/fuseai)")
    st.caption("Full architecture writeup, assumptions table, and honest limitations: see README.md and STATUS.md in the repo.")
