"""FUSE dashboard. Run with:  streamlit run fuse/dashboard/app.py"""

from __future__ import annotations

from typing import Literal

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy import Engine, inspect

from fuse.agent import FakeLLMProvider, FinanceAgent, ProviderUnavailableError, get_provider
from fuse.agent.narrator import Insight
from fuse.anomaly import THRESHOLD, flagged_transactions
from fuse.config import llm_provider_name
from fuse.dashboard.style import DIVERGING, INK, OVER, UNDER, base_layout, dept_colors
from fuse.datagen.spec import DEFAULT_SEED, DEPARTMENTS
from fuse.db import get_engine
from fuse.kpi import KPI_BY_KEY, KPIValue, compute_kpis
from fuse.pipeline import build
from fuse.reconciliation import POSTING_WINDOW_DAYS, exceptions, summary
from fuse.scope import Scope, period_range
from fuse.variance import MATERIAL_ABS, MATERIAL_PCT, budget_vs_actual_cells, variance
from fuse.verification import VerificationReport
from fuse.verification.evaluation import load_cases
from fuse.verification.parsing import format_period

st.set_page_config(page_title="FUSE · Finance & Strategy", layout="wide")

PERIODS = period_range("2024-01", "2025-12")
DEPT_NAMES = [d.name for d in DEPARTMENTS]
BadgeColor = Literal["green", "orange", "red"]
STATUS_LABEL: dict[str, tuple[str, str, BadgeColor]] = {
    "verified": ("Verified", ":material/check_circle:", "green"),
    "partially_verified": ("Partially verified", ":material/error:", "orange"),
    "rejected": ("Withheld", ":material/block:", "red"),
}
RECON_LABEL = {
    "matched": "Matched",
    "amount_mismatch": "Amount mismatch",
    "timing_difference": "Timing difference",
    "missing_in_ledger": "Missing in ledger",
    "duplicate_in_ledger": "Duplicate in ledger",
    "unmatched_ledger_entry": "Ledger entry without source",
}


# --- data access ----------------------------------------------------------------------


@st.cache_resource(show_spinner=False)
def engine() -> Engine:
    eng = get_engine()
    if not inspect(eng).has_table("anomaly_flags") or _empty(eng):
        with st.spinner("First run: generating the synthetic dataset (about 5 seconds)..."):
            build(eng)
    return eng


def _empty(eng: Engine) -> bool:
    with eng.connect() as conn:
        return conn.exec_driver_sql("SELECT COUNT(*) FROM transactions").scalar() == 0


@st.cache_data(show_spinner=False)
def kpis(scope: Scope) -> list[KPIValue]:
    return compute_kpis(engine(), scope)


@st.cache_data(show_spinner=False)
def cells(scope: Scope) -> pd.DataFrame:
    return budget_vs_actual_cells(engine(), scope)


@st.cache_data(show_spinner=False)
def variance_at(scope: Scope, level: str) -> pd.DataFrame:
    return variance(engine(), scope, level)  # type: ignore[arg-type]


@st.cache_data(show_spinner=False)
def anomalies(scope: Scope) -> pd.DataFrame:
    return flagged_transactions(engine(), scope)


@st.cache_data(show_spinner=False)
def recon(scope: Scope) -> tuple[pd.DataFrame, pd.DataFrame]:
    return summary(engine(), scope), exceptions(engine(), scope)


def provider_choice() -> tuple[str, str | None]:
    """Configured provider name, or 'fake' plus a notice if it cannot be used."""
    name = llm_provider_name()
    if name == "fake":
        return "fake", None
    try:
        get_provider(name)
        return name, None
    except ProviderUnavailableError as exc:
        return (
            "fake",
            f"FUSE_LLM_PROVIDER={name} is unavailable ({exc}); "
            "using the built-in deterministic model.",
        )


def _provider(name: str, simulate: bool):
    if simulate:
        false_claims = [c.text for c in load_cases() if c.label == "false"]
        return FakeLLMProvider(inject={0: false_claims})
    return get_provider(name)


@st.cache_data(show_spinner=False)
def insights(scope: Scope, provider_name: str, simulate: bool) -> list[Insight]:
    return FinanceAgent(engine(), _provider(provider_name, simulate)).insights(scope)


# --- formatting -----------------------------------------------------------------------


def usd(x: float | None, compact: bool = True) -> str:
    if x is None:
        return "n/a"
    sign = "-" if x < 0 else ""
    x = abs(x)
    if compact and x >= 1e6:
        return f"{sign}${x / 1e6:,.2f}M"
    if compact and x >= 1e4:
        return f"{sign}${x / 1e3:,.1f}K"
    return f"{sign}${x:,.0f}"


def pct(x: float | None, signed: bool = False) -> str:
    if x is None:
        return "n/a"
    return f"{x * 100:+.1f}%" if signed else f"{x * 100:.1f}%"


def fmt_kpi(k: KPIValue) -> str:
    if k.unit == "usd":
        return (
            usd(k.value)
            if k.key != "budget_variance_usd"
            else f"{'+' if (k.value or 0) > 0 else ''}{usd(k.value)}"
        )
    if k.unit == "pct":
        signed = k.key in {"budget_variance_pct", "spend_trend_3m", "mom_growth", "yoy_growth"}
        return pct(k.value, signed=signed)
    return "n/a" if k.value is None else f"{k.value:,.0f}"


def mode() -> str:
    theme = getattr(getattr(st, "context", None), "theme", None)
    return "dark" if theme is not None and getattr(theme, "type", None) == "dark" else "light"


def table_view(frame: pd.DataFrame, label: str = "View as table", **kwargs) -> None:
    with st.expander(label):
        st.dataframe(frame, hide_index=True, width="stretch", **kwargs)


# --- sidebar --------------------------------------------------------------------------


def sidebar() -> tuple[Scope, str]:
    with st.sidebar:
        st.markdown("### FUSE")
        st.caption("Finance & strategy agent with source-grounded verification")
        start, end = st.select_slider(
            "Period",
            options=PERIODS,
            value=("2025-01", "2025-12"),
            format_func=lambda p: format_period(p, p),
        )
        depts = st.multiselect("Departments", DEPT_NAMES, default=DEPT_NAMES, placeholder="All")
        st.divider()
        provider, notice = provider_choice()
        st.caption(
            f"Narrative model: **{'deterministic (built-in)' if provider == 'fake' else provider}**"
        )
        if notice:
            st.caption(notice)
        st.caption(
            f"All data is synthetic, generated from seed {DEFAULT_SEED}. "
            "No real company, vendor or employee is represented."
        )
    chosen = tuple(d for d in DEPT_NAMES if d in depts) if depts and len(depts) < 4 else ()
    return Scope(start=start, end=end, departments=chosen), provider


# --- tabs -----------------------------------------------------------------------------

SHORT_LABEL = {
    "mom_growth": "MoM growth",
    "yoy_growth": "YoY growth",
    "top_variance_driver": "Top variance driver",
    "top10_vendor_concentration": "Top-10 vendor share",
    "recon_match_rate": "Recon match rate",
    "anomaly_count": "Anomalies flagged",
    "over_budget_cell_share": "Lines over budget",
    "avg_monthly_burn": "Avg monthly burn",
}

KPI_ROWS = [
    (
        "Spend vs. plan",
        ["total_actual_spend", "total_budget", "budget_variance_usd", "budget_variance_pct",
         "avg_monthly_burn"],
    ),
    (
        "Growth & concentration",
        ["spend_trend_3m", "mom_growth", "yoy_growth", "top_variance_driver",
         "top10_vendor_concentration"],
    ),
    (
        "Controls",
        ["recon_match_rate", "unreconciled_exposure", "anomaly_count", "anomaly_rate",
         "over_budget_cell_share"],
    ),
]  # fmt: skip


def spread_labels(ends: dict[str, float], lo: float, hi: float) -> list[tuple[str, float]]:
    """End-of-line label positions nudged apart so they never overlap."""
    gap = (hi - lo) * 0.1 or 1.0
    placed: list[tuple[str, float]] = []
    for name, y in sorted(ends.items(), key=lambda kv: kv[1]):
        if placed and y - placed[-1][1] < gap:
            y = placed[-1][1] + gap
        placed.append((name, y))
    return placed


def overview(scope: Scope) -> None:
    values = {k.key: k for k in kpis(scope)}
    for title, keys in KPI_ROWS:
        st.markdown(f"**{title}**")
        cols = st.columns(5)
        for col, key in zip(cols, keys, strict=True):
            k = values[key]
            d = KPI_BY_KEY[key]
            help_text = f"**{d.name}.** {d.purpose}\n\nFormula: `{d.formula}`"
            note = k.detail or " "
            col.metric(
                SHORT_LABEL.get(key, d.name), fmt_kpi(k), delta=note, delta_color="off",
                delta_arrow="off", help=help_text, border=True, height=112,
            )  # fmt: skip

    m = mode()
    ink = INK[m]
    c = cells(scope)
    monthly = c.groupby("period", as_index=False)[["budget", "actual"]].sum()
    by_dept = c.groupby(["period", "department"], as_index=False)["actual"].sum()
    left, right = st.columns(2, gap="large")
    with left:
        st.markdown("**Actual vs. budget by month**")
        fig = go.Figure()
        fig.add_scatter(
            x=monthly["period"], y=monthly["budget"], name="Budget", mode="lines",
            line={"color": ink["neutral"], "width": 2},
            hovertemplate="Budget %{y:$,.0f}<extra></extra>",
        )  # fmt: skip
        fig.add_scatter(
            x=monthly["period"], y=monthly["actual"], name="Actual", mode="lines+markers",
            line={"color": dept_colors(m)["Engineering"], "width": 2}, marker={"size": 8},
            hovertemplate="Actual %{y:$,.0f}<extra></extra>",
        )  # fmt: skip
        fig.update_layout(**base_layout(m))
        fig.update_yaxes(tickformat="$~s")
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        table_view(monthly.assign(variance=monthly["actual"] - monthly["budget"]).round(2))
    with right:
        st.markdown("**Actual spend by department**")
        colors = dept_colors(m)
        fig = go.Figure()
        shown = [d for d in DEPT_NAMES if d in set(by_dept["department"])]
        ends = {}
        for dept in shown:
            sub = by_dept[by_dept["department"] == dept]
            fig.add_scatter(
                x=sub["period"], y=sub["actual"], name=dept, mode="lines",
                line={"color": colors[dept], "width": 2},
                hovertemplate=f"{dept} %{{y:$,.0f}}<extra></extra>",
            )  # fmt: skip
            ends[dept] = float(sub["actual"].iloc[-1])
        last = by_dept["period"].max()
        for dept, y in spread_labels(
            ends, float(by_dept["actual"].min()), float(by_dept["actual"].max())
        ):
            fig.add_annotation(
                x=last, y=y, text=dept, showarrow=False, xanchor="left", xshift=8,
                font={"color": ink["secondary"], "size": 12},
            )  # fmt: skip
        fig.update_layout(**base_layout(m))
        fig.update_layout(margin={"l": 8, "r": 96, "t": 36, "b": 8})
        fig.update_xaxes(range=[by_dept["period"].min(), last])
        fig.update_yaxes(tickformat="$~s")
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        table_view(
            by_dept.pivot(index="period", columns="department", values="actual")
            .round(2)
            .reset_index()
        )


def variance_tab(scope: Scope) -> None:
    m = mode()
    st.caption(
        "Variance = actual - budget. Positive is over budget (unfavourable). "
        "A line is material at "
        f"|variance| >= {MATERIAL_PCT:.0%} of budget and >= {usd(MATERIAL_ABS)}."
    )
    dm = variance_at(scope, "department_month")
    heat = dm.pivot(index="department", columns="period", values="variance_pct")
    heat = heat.reindex([d for d in DEPT_NAMES if d in heat.index])
    raw = dm.pivot(index="department", columns="period", values="variance").reindex(heat.index)
    lim = max(0.05, float(heat.abs().max().max()))
    st.markdown("**Variance % by department and month**")
    fig = go.Figure(
        go.Heatmap(
            z=heat.to_numpy(), x=heat.columns, y=heat.index, zmin=-lim, zmax=lim, zmid=0,
            colorscale=[[i / 6, c] for i, c in enumerate(DIVERGING[m])], xgap=2, ygap=2,
            customdata=raw.to_numpy(),
            hovertemplate=(
                "%{y} · %{x}<br>%{z:+.1%} of budget<br>%{customdata:$,.0f}<extra></extra>"
            ),
            colorbar={"tickformat": "+.0%", "thickness": 10, "outlinewidth": 0,
                      "title": {"text": ""}},
        )
    )  # fmt: skip
    layout = base_layout(m, height=230)
    layout["margin"] = {"l": 8, "r": 8, "t": 8, "b": 8}
    layout["hovermode"] = "closest"
    fig.update_layout(**layout)
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(showgrid=False, autorange="reversed")
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    table_view(
        dm[
            ["department", "period", "budget", "actual", "variance", "variance_pct", "material"]
        ].round(4)
    )

    st.markdown("**Drill down**")
    available = [d for d in DEPT_NAMES if d in set(dm["department"])]
    dept = st.segmented_control("Department", available, default=available[0], key="drill_dept")
    if not dept:
        return
    cat = variance_at(
        Scope(start=scope.start, end=scope.end, departments=(dept,)), "department_category"
    )
    cat = cat.sort_values("variance")
    st.markdown(f"**{dept}: variance by category**")
    fig = go.Figure(
        go.Bar(
            x=cat["variance"], y=cat["category"], orientation="h",
            marker={"color": [OVER[m] if v > 0 else UNDER[m] for v in cat["variance"]],
                    "cornerradius": 4},
            customdata=cat["variance_pct"],
            hovertemplate="%{y}<br>%{x:$,.0f} (%{customdata:+.1%})<extra></extra>",
        )
    )  # fmt: skip
    layout = base_layout(m, height=40 + 34 * len(cat))
    layout["hovermode"] = "closest"
    layout["margin"] = {"l": 8, "r": 8, "t": 8, "b": 8}
    fig.update_layout(**layout, bargap=0.55)
    fig.update_xaxes(tickformat="$~s", showgrid=True, zeroline=True,
                     zerolinecolor=INK[m]["axis"], zerolinewidth=1)  # fmt: skip
    fig.update_yaxes(showgrid=False)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    st.dataframe(
        cat.sort_values("variance", key=lambda s: s.abs(), ascending=False)[
            ["category", "budget", "actual", "variance", "variance_pct", "status"]
        ],
        hide_index=True,
        width="stretch",
        column_config={
            "budget": st.column_config.NumberColumn("Budget", format="dollar"),
            "actual": st.column_config.NumberColumn("Actual", format="dollar"),
            "variance": st.column_config.NumberColumn("Variance", format="dollar"),
            "variance_pct": st.column_config.NumberColumn("Variance %", format="percent"),
        },
    )


def reconciliation_tab(scope: Scope) -> None:
    summ, exc = recon(scope)
    total_txn = int(summ.loc[summ["status"] != "unmatched_ledger_entry", "items"].sum())
    matched = int(summ.loc[summ["status"] == "matched", "items"].sum())
    st.caption(
        "Each transaction is matched to the general ledger on reference id. "
        "Matched means one ledger "
        f"entry, amounts equal to the cent, posted within {POSTING_WINDOW_DAYS} days."
    )
    a, b, c = st.columns(3)
    a.metric("Transactions reconciled", f"{matched:,} of {total_txn:,}", border=True)
    b.metric("Exceptions", f"{len(exc):,}", border=True)
    c.metric(
        "Exception exposure", usd(float(exc["exposure"].sum()) if len(exc) else 0.0), border=True
    )

    m = mode()
    ex_summ = summ[summ["status"] != "matched"].copy()
    ex_summ["label"] = ex_summ["status"].map(RECON_LABEL)
    ex_summ = ex_summ.sort_values("exposure")
    st.markdown("**Exposure by exception type**")
    fig = go.Figure(
        go.Bar(
            x=ex_summ["exposure"], y=ex_summ["label"], orientation="h",
            marker={"color": dept_colors(m)["Engineering"], "cornerradius": 4},
            customdata=ex_summ["items"],
            hovertemplate="%{y}<br>%{x:$,.0f} across %{customdata:,} items<extra></extra>",
        )
    )  # fmt: skip
    layout = base_layout(m, height=40 + 34 * len(ex_summ))
    layout["hovermode"] = "closest"
    layout["margin"] = {"l": 8, "r": 8, "t": 8, "b": 8}
    fig.update_layout(**layout, bargap=0.55)
    fig.update_xaxes(tickformat="$~s", showgrid=True)
    fig.update_yaxes(showgrid=False)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

    options = [RECON_LABEL[s] for s in RECON_LABEL if s != "matched"]
    pick = st.pills("Exception type", options, selection_mode="multi", default=options)
    keep = [k for k, v in RECON_LABEL.items() if v in (pick or [])]
    shown = exc[exc["status"].isin(keep)].assign(status=lambda f: f["status"].map(RECON_LABEL))
    st.dataframe(
        shown,
        hide_index=True,
        width="stretch",
        column_config={
            "reference_id": "Reference",
            "status": "Status",
            "department": "Department",
            "category": "Category",
            "period": "Period",
            "txn_amount": st.column_config.NumberColumn("Txn amount", format="dollar"),
            "ledger_amount": st.column_config.NumberColumn("Ledger amount", format="dollar"),
            "amount_diff": st.column_config.NumberColumn("Difference", format="dollar"),
            "exposure": st.column_config.NumberColumn("Exposure", format="dollar"),
            "lag_days": st.column_config.NumberColumn("Posting lag (days)"),
        },
    )


def anomalies_tab(scope: Scope) -> None:
    frame = anomalies(scope)
    st.caption(
        f"Robust z-score on log(amount) within each department and category; flagged above "
        f"{THRESHOLD}. Ratio is the transaction amount over its group's median."
    )
    if frame.empty:
        st.info("No transactions flagged in this scope.")
        return
    m = mode()
    st.markdown(f"**{len(frame)} flagged transactions**, by size relative to their group median")
    fig = go.Figure(
        go.Scatter(
            x=pd.to_datetime(frame["txn_date"]), y=frame["ratio_to_median"], mode="markers",
            marker={"size": 9, "color": dept_colors(m)["Engineering"],
                    "line": {"width": 2, "color": INK[m]["surface"]}},
            customdata=frame[["department", "category", "vendor", "amount", "robust_z"]].to_numpy(),
            hovertemplate=(
                "%{customdata[0]} · %{customdata[1]}<br>%{customdata[2]}<br>"
                "%{customdata[3]:$,.2f} (%{y:.1f}x median)<br>"
                "z = %{customdata[4]:.2f}<extra></extra>"
            ),
        )
    )  # fmt: skip
    layout = base_layout(m, height=300)
    layout["hovermode"] = "closest"
    layout["margin"] = {"l": 8, "r": 8, "t": 8, "b": 8}
    fig.update_layout(**layout)
    ticks = [2, 5, 10, 20, 50]
    fig.update_yaxes(
        type="log", title={"text": "Amount vs. group median"}, tickvals=ticks,
        ticktext=[f"{t}x" for t in ticks],
    )  # fmt: skip
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    st.dataframe(
        frame.drop(columns="period"),
        hide_index=True,
        width="stretch",
        column_config={
            "txn_id": "Txn",
            "txn_date": "Date",
            "department": "Department",
            "category": "Category",
            "vendor": "Payee",
            "amount": st.column_config.NumberColumn("Amount", format="dollar"),
            "group_median": st.column_config.NumberColumn("Group median", format="dollar"),
            "ratio_to_median": st.column_config.NumberColumn("Times median", format="%.1fx"),
            "robust_z": st.column_config.NumberColumn("Robust z", format="%.2f"),
        },
    )


def _claims_table(report: VerificationReport) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "sentence": c.claim.sentence_index + 1,
                "claim": c.claim.span,
                "type": c.claim.kind.replace("_", " "),
                "verdict": c.verdict.value,
                "ledger says": c.expected or "",
                "reason": c.reason,
            }
            for c in report.claims
        ]
    )


def status_badge(status: str) -> None:
    label, icon, color = STATUS_LABEL[status]
    st.badge(label, icon=icon, color=color)


def insights_tab(scope: Scope, provider_name: str) -> None:
    st.caption(
        "The agent drafts commentary on material variances. "
        "Every number, trend, ranking and cause in "
        "the draft is extracted and re-checked against the database with independent SQL. Only "
        "sentences whose claims all check out are shown; the rest are withheld with the reason."
    )
    simulate = st.toggle(
        "Simulate a hallucinating model",
        help="Injects the 4 deliberately false claims from the evaluation set "
        "into the first draft.",
    )
    items = insights(scope, provider_name, simulate)
    if not items:
        st.info("No material variances in this scope, so there is nothing to narrate.")
        return
    counts = {"supported": 0, "contradicted": 0, "unverifiable": 0}
    for i in items:
        for k, v in i.report.counts().items():
            counts[k] += v
    withheld = sum(len(i.report.suppressed) for i in items)
    a, b, c = st.columns(3)
    a.metric("Claims checked", f"{sum(counts.values()):,}", border=True)
    b.metric("Supported by the data", f"{counts['supported']:,}", border=True)
    c.metric("Sentences withheld", f"{withheld:,}", border=True)

    for insight in items:
        with st.container(border=True):
            head, badge = st.columns([5, 1.4], vertical_alignment="center")
            head.markdown(f"**{insight.title}**")
            with badge:
                status_badge(insight.report.status)
            st.write(insight.report.verified_text or "_All sentences in this draft were withheld._")
            for s in insight.report.suppressed:
                reasons = "; ".join(c.reason for c in s.claims if c.verdict.value != "supported")
                st.markdown(f":red[:material/block: Withheld:] ~~{s.text}~~  \n:gray[{reasons}]")
            with st.expander(f"Claims checked ({len(insight.report.claims)})"):
                st.dataframe(_claims_table(insight.report), hide_index=True, width="stretch")


def ask_tab(scope: Scope, provider_name: str) -> None:
    st.caption(
        "Ask about spend, budget, variance, anomalies or what drove a variance. The answer is "
        "retrieved with SQL, phrased by the model, then verified before it is shown. Questions "
        "without a period use the period selected in the sidebar."
    )
    examples = [
        "Why was Operations over budget in July 2025?",
        "How much did Marketing spend in Q4 2025?",
        "How many anomalies did Sales have in 2025?",
    ]
    pick = st.pills("Examples", examples, selection_mode="single")
    question = st.text_input("Question", value=pick or "", placeholder=examples[0])
    if not question:
        return
    answer = FinanceAgent(engine(), get_provider(provider_name)).answer(question, scope)
    with st.container(border=True):
        status_badge(answer.report.status)
        if answer.report.status == "verified":
            st.write(answer.draft)
        else:
            st.write(
                "The drafted answer could not be verified against the data, so it is withheld."
            )
            st.markdown(f":gray[Draft: ~~{answer.draft}~~]")
        if answer.report.claims:
            with st.expander("Claims checked"):
                st.dataframe(_claims_table(answer.report), hide_index=True, width="stretch")


def main() -> None:
    scope, provider_name = sidebar()
    engine()
    who = ", ".join(scope.departments) if scope.departments else "All departments"
    st.markdown(f"## {who}")
    st.caption(f"{format_period(scope.start, scope.end)} · synthetic data")
    tabs = st.tabs(["Overview", "Variance", "Reconciliation", "Anomalies", "Insights", "Ask"])
    with tabs[0]:
        overview(scope)
    with tabs[1]:
        variance_tab(scope)
    with tabs[2]:
        reconciliation_tab(scope)
    with tabs[3]:
        anomalies_tab(scope)
    with tabs[4]:
        insights_tab(scope, provider_name)
    with tabs[5]:
        ask_tab(scope, provider_name)


main()
