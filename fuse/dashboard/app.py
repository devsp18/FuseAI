"""FUSE dashboard. Run with:  streamlit run fuse/dashboard/app.py"""

from __future__ import annotations

from pathlib import Path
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
from fuse.scope import Scope, period_range, shift_period
from fuse.variance import (
    MATERIAL_ABS,
    MATERIAL_PCT,
    budget_vs_actual_cells,
    flagged_variances,
    variance,
)
from fuse.verification import VerificationReport
from fuse.verification.evaluation import load_cases
from fuse.verification.parsing import format_period

ASSETS = Path(__file__).parent / "assets"
st.set_page_config(
    page_title="FUSE · Finance & Strategy", page_icon=str(ASSETS / "mark.svg"), layout="wide"
)

PERIODS = period_range("2024-01", "2025-12")
DEPT_NAMES = [d.name for d in DEPARTMENTS]
PRESETS = {
    "FY24": ("2024-01", "2024-12"),
    "FY25": ("2025-01", "2025-12"),
    "Q4 25": ("2025-10", "2025-12"),
    "All": ("2024-01", "2025-12"),
}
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
TABS = [
    ":material/space_dashboard: Overview",
    ":material/stacked_bar_chart: Variance",
    ":material/rule: Reconciliation",
    ":material/troubleshoot: Anomalies",
    ":material/verified: Insights",
    ":material/forum: Ask",
]
CHART_CONFIG = {"displayModeBar": False}

# Streamlit reserves a tall band above the first element; trim it so the page starts
# with content. Scoped to Streamlit's stable test ids, verified in screenshots.
LAYOUT_CSS = """
<style>
[data-testid="stMainBlockContainer"] { padding-top: 2.25rem; padding-bottom: 3rem; }
[data-testid="stSidebarUserContent"] { padding-top: 0.5rem; }
</style>
"""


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
def attention(scope: Scope) -> pd.DataFrame:
    return flagged_variances(engine(), scope, limit=4)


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
        return "fake", f"{name} unavailable ({exc}); using the built-in model."


def _provider(name: str, simulate: bool):
    if simulate:
        false_claims = [c.text for c in load_cases() if c.label == "false"]
        return FakeLLMProvider(inject={0: false_claims})
    return get_provider(name)


@st.cache_data(show_spinner=False)
def insights(scope: Scope, provider_name: str, simulate: bool) -> list[Insight]:
    return FinanceAgent(engine(), _provider(provider_name, simulate)).insights(scope)


# --- formatting -----------------------------------------------------------------------


def usd(x: float | None, compact: bool = True, signed: bool = False) -> str:
    if x is None:
        return "n/a"
    sign = "-" if x < 0 else ("+" if signed and x > 0 else "")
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
        return usd(k.value, signed=k.key == "budget_variance_usd")
    if k.unit == "pct":
        signed = k.key in {"budget_variance_pct", "spend_trend_3m", "mom_growth", "yoy_growth"}
        return pct(k.value, signed=signed)
    return "n/a" if k.value is None else f"{k.value:,.0f}"


def month(p: str) -> str:
    return format_period(p, p)


def mode() -> str:
    theme = getattr(getattr(st, "context", None), "theme", None)
    return "dark" if theme is not None and getattr(theme, "type", None) == "dark" else "light"


# --- layout primitives ----------------------------------------------------------------


def card_header(title: str, caption: str | None = None) -> None:
    with st.container(gap=None):
        st.markdown(f"##### {title}")
        if caption:
            st.caption(caption)


def table_view(frame: pd.DataFrame, **kwargs) -> None:
    with st.expander("View as table", icon=":material/table_rows:"):
        st.dataframe(frame, hide_index=True, width="stretch", **kwargs)


def chart(fig: go.Figure) -> None:
    st.plotly_chart(fig, width="stretch", config=CHART_CONFIG)


def tight(layout: dict, **extra) -> dict:
    layout = {**layout, "margin": {"l": 4, "r": 4, "t": 4, "b": 4}, **extra}
    return layout


# --- sidebar --------------------------------------------------------------------------


def _slider_key() -> str:
    return f"period_{st.session_state['period_version']}"


def _apply_preset() -> None:
    preset = st.session_state.get("preset")
    if preset:
        st.session_state["period"] = PRESETS[preset]
        st.session_state["period_version"] += 1  # new slider instance picks up the preset


def _slider_moved() -> None:
    current = tuple(st.session_state[_slider_key()])
    st.session_state["period"] = current
    st.session_state["preset"] = next((k for k, v in PRESETS.items() if v == current), None)


def sidebar() -> tuple[Scope, str]:
    st.logo(str(ASSETS / "logo.svg"), size="large", icon_image=str(ASSETS / "mark.svg"))
    st.session_state.setdefault("period", PRESETS["FY25"])
    st.session_state.setdefault("period_version", 0)
    st.session_state.setdefault("preset", "FY25")
    with st.sidebar:
        st.caption("Finance & strategy agent with source-grounded verification")
        st.space("small")

        st.markdown("**Period**")
        st.segmented_control(
            "Quick range", list(PRESETS), key="preset", on_change=_apply_preset,
            label_visibility="collapsed", width="stretch",
        )  # fmt: skip
        start, end = st.select_slider(
            "Custom range", options=PERIODS, value=st.session_state["period"],
            key=_slider_key(), on_change=_slider_moved,
            format_func=lambda p: f"{month(p)[:3]} {p[:4]}", label_visibility="collapsed",
        )  # fmt: skip

        st.space("small")
        st.markdown("**Departments**")
        picked = st.pills(
            "Departments", DEPT_NAMES, selection_mode="multi", default=DEPT_NAMES,
            key="departments", label_visibility="collapsed",
        )  # fmt: skip
        if not picked:
            st.caption("No department selected, so all are shown.")

        st.space("medium")
        provider, notice = provider_choice()
        with st.container(border=True, gap="small"):
            model = "Deterministic, built-in" if provider == "fake" else provider
            st.caption(f":material/smart_toy: **Narrative model**  \n{model}")
            if notice:
                st.caption(notice)
            st.caption(
                f":material/database: **Data**  \nSynthetic, seed {DEFAULT_SEED}. "
                "No real company, vendor or person."
            )
    chosen = tuple(d for d in DEPT_NAMES if d in (picked or []))
    departments = chosen if 0 < len(chosen) < len(DEPT_NAMES) else ()
    return Scope(start=start, end=end, departments=departments), provider


# --- overview -------------------------------------------------------------------------

SHORT_LABEL = {
    "total_actual_spend": "Actual spend",
    "total_budget": "Budget",
    "budget_variance_usd": "Variance",
    "budget_variance_pct": "Variance %",
    "avg_monthly_burn": "Monthly burn",
    "spend_trend_3m": "3-month trend",
    "mom_growth": "MoM growth",
    "yoy_growth": "YoY growth",
    "top_variance_driver": "Top driver",
    "top10_vendor_concentration": "Top-10 vendor share",
    "recon_match_rate": "Recon match rate",
    "unreconciled_exposure": "Unreconciled",
    "anomaly_count": "Anomalies",
    "anomaly_rate": "Anomaly rate",
    "over_budget_cell_share": "Lines over budget",
}


def _help(key: str) -> str:
    d = KPI_BY_KEY[key]
    return f"**{d.name}.** {d.purpose}\n\nFormula: `{d.formula}`"


def _metric(key: str, values: dict[str, KPIValue], context: str | None = None, **kw) -> None:
    k = values[key]
    st.metric(
        SHORT_LABEL[key], fmt_kpi(k), delta=context, delta_color="off", delta_arrow="off",
        help=_help(key), **kw,
    )  # fmt: skip


def spread_labels(ends: dict[str, float], lo: float, hi: float) -> list[tuple[str, float]]:
    """End-of-line label positions nudged apart so they never overlap."""
    gap = (hi - lo) * 0.1 or 1.0
    placed: list[tuple[str, float]] = []
    for name, y in sorted(ends.items(), key=lambda kv: kv[1]):
        if placed and y - placed[-1][1] < gap:
            y = placed[-1][1] + gap
        placed.append((name, y))
    return placed


def kpi_cards(scope: Scope) -> None:
    values = {k.key: k for k in kpis(scope)}
    c = cells(scope)
    monthly = c.groupby("period", as_index=False)[["budget", "actual"]].sum()
    monthly["variance"] = monthly["actual"] - monthly["budget"]
    monthly["variance_pct"] = monthly["variance"] / monthly["budget"] * 100
    summ, exc = recon(scope)
    n_txn = int(summ.loc[summ["status"] != "unmatched_ledger_entry", "items"].sum())

    with st.container(border=True):
        card_header("Spend vs. plan", "Monthly trend in each sparkline")
        cols = st.columns(5, gap="medium")
        series = {
            "total_actual_spend": (monthly["actual"], "line"),
            "total_budget": (monthly["budget"], "line"),
            "budget_variance_usd": (monthly["variance"], "bar"),
            "budget_variance_pct": (monthly["variance_pct"], "bar"),
            "avg_monthly_burn": (monthly["actual"], "line"),
        }
        for col, (key, (data, kind)) in zip(cols, series.items(), strict=True):
            with col:
                _metric(key, values, chart_data=data.round(2).tolist(), chart_type=kind)

    prev = shift_period(scope.end, -1)
    driver = values["top_variance_driver"].detail or "n/a"
    yoy = values["yoy_growth"]
    growth_ctx = {
        "spend_trend_3m": "vs prior 3 months",
        "mom_growth": f"{month(scope.end)[:3]} vs {month(prev)[:3]}",
        "yoy_growth": "prior year not loaded"
        if yoy.detail
        else (f"vs {format_period(shift_period(scope.start, -12), shift_period(scope.end, -12))}"),
        "top_variance_driver": driver,
        "top10_vendor_concentration": "excl. payroll",
    }
    controls_ctx = {
        "recon_match_rate": f"{n_txn:,} transactions",
        "unreconciled_exposure": f"{len(exc):,} open exceptions",
        "anomaly_count": f"robust z above {THRESHOLD}",
        "anomaly_rate": "of transactions in scope",
        "over_budget_cell_share": "more than 5% over plan",
    }
    for title, caption, ctx in (
        ("Growth & concentration", "Direction of spend and where it sits", growth_ctx),
        ("Controls", "Ledger integrity and unusual activity", controls_ctx),
    ):
        with st.container(border=True):
            card_header(title, caption)
            for col, (key, note) in zip(
                st.columns(len(ctx), gap="medium"), ctx.items(), strict=True
            ):
                with col:
                    _metric(key, values, note)


def needs_attention(scope: Scope) -> None:
    rows = attention(scope)
    with st.container(border=True, height="stretch"):
        card_header("Needs attention", "Largest material variances in this period")
        if rows.empty:
            st.caption("No department-month is over or under plan by a material amount.")
            return
        for r in rows.itertuples():
            color = "red" if float(r.variance) > 0 else "blue"  # type: ignore[arg-type]
            amount = usd(float(r.variance), signed=True)  # type: ignore[arg-type]
            share = pct(float(r.variance_pct), signed=True)  # type: ignore[arg-type]
            with st.container(border=True, gap=None):
                head, figure = st.columns([3, 2], vertical_alignment="center")
                head.markdown(f"**{r.department}**")
                figure.markdown(f":{color}[**{amount}**]", text_alignment="right")
                st.caption(f"{month(str(r.period))} · {share} · {r.driver_category}")


def overview(scope: Scope) -> None:
    kpi_cards(scope)
    m = mode()
    ink = INK[m]
    c = cells(scope)
    monthly = c.groupby("period", as_index=False)[["budget", "actual"]].sum()

    main, side = st.columns([1.6, 1], gap="medium")
    with main, st.container(border=True, height="stretch"):
        card_header("Actual vs. budget", "Total spend by month against plan")
        fig = go.Figure()
        fig.add_scatter(
            x=monthly["period"], y=monthly["budget"], name="Budget", mode="lines",
            line={"color": ink["neutral"], "width": 2},
            hovertemplate="Budget %{y:$,.0f}<extra></extra>",
        )  # fmt: skip
        fig.add_scatter(
            x=monthly["period"], y=monthly["actual"], name="Actual", mode="lines+markers",
            line={"color": dept_colors(m)["Engineering"], "width": 2}, marker={"size": 7},
            hovertemplate="Actual %{y:$,.0f}<extra></extra>",
        )  # fmt: skip
        fig.update_layout(
            **tight(base_layout(m, height=300), margin={"l": 4, "r": 4, "t": 30, "b": 4})
        )
        fig.update_yaxes(tickformat="$~s")
        chart(fig)
        table_view(monthly.assign(variance=monthly["actual"] - monthly["budget"]).round(2))
    with side:
        needs_attention(scope)

    by_dept = c.groupby(["period", "department"], as_index=False)["actual"].sum()
    dept_tot = (
        c.groupby("department", as_index=False)[["budget", "actual"]]
        .sum()
        .assign(variance=lambda f: f["actual"] - f["budget"])
        .assign(variance_pct=lambda f: f["variance"] / f["budget"])
        .assign(share=lambda f: f["actual"] / f["actual"].sum())
    )
    dept_tot = (
        dept_tot.set_index("department")
        .reindex([d for d in DEPT_NAMES if d in set(dept_tot["department"])])
        .reset_index()
    )

    left, right = st.columns([1.6, 1], gap="medium")
    with left, st.container(border=True, height="stretch"):
        card_header("Spend by department", "Monthly actuals; colours stay fixed per department")
        colors = dept_colors(m)
        fig = go.Figure()
        ends = {}
        for dept in dept_tot["department"]:
            sub = by_dept[by_dept["department"] == dept]
            fig.add_scatter(
                x=sub["period"], y=sub["actual"], name=dept, mode="lines",
                line={"color": colors[dept], "width": 2},
                hovertemplate=f"{dept} %{{y:$,.0f}}<extra></extra>",
            )  # fmt: skip
            ends[dept] = float(sub["actual"].iloc[-1])
        last = by_dept["period"].max()
        lo, hi = float(by_dept["actual"].min()), float(by_dept["actual"].max())
        for dept, y in spread_labels(ends, lo, hi):
            fig.add_annotation(
                x=last, y=y, text=dept, showarrow=False, xanchor="left", xshift=8,
                font={"color": ink["secondary"], "size": 12},
            )  # fmt: skip
        fig.update_layout(
            **tight(base_layout(m, height=300), margin={"l": 4, "r": 92, "t": 30, "b": 4})
        )
        fig.update_xaxes(range=[by_dept["period"].min(), last])
        fig.update_yaxes(tickformat="$~s")
        chart(fig)
        table_view(
            by_dept.pivot(index="period", columns="department", values="actual")
            .round(2)
            .reset_index()
        )
    with right, st.container(border=True, height="stretch"):
        card_header("Department summary", "Positive variance is over budget")
        st.dataframe(
            dept_tot[["department", "actual", "variance", "variance_pct", "share"]].assign(
                variance_pct=lambda f: f["variance_pct"] * 100, share=lambda f: f["share"] * 100
            ),
            hide_index=True,
            width="stretch",
            column_config={
                "department": st.column_config.TextColumn("Department", width="small"),
                "actual": st.column_config.NumberColumn("Actual", format="compact", width=56),
                "variance": st.column_config.NumberColumn("Var", format="compact", width=56),
                "variance_pct": st.column_config.NumberColumn("Var %", format="%+.1f%%", width=60),
                "share": st.column_config.ProgressColumn(
                    "Share", format="%.1f%%", min_value=0, max_value=100, width="small"
                ),
            },
        )


# --- variance -------------------------------------------------------------------------


def variance_tab(scope: Scope) -> None:
    m = mode()
    dm = variance_at(scope, "department_month")
    heat = dm.pivot(index="department", columns="period", values="variance_pct")
    heat = heat.reindex([d for d in DEPT_NAMES if d in heat.index])
    raw = dm.pivot(index="department", columns="period", values="variance").reindex(heat.index)
    lim = max(0.05, float(heat.abs().max().max()))

    with st.container(border=True):
        card_header(
            "Variance by department and month",
            f"Red is over budget, blue is under. Material: at least {MATERIAL_PCT:.0%} of budget "
            f"and {usd(MATERIAL_ABS)}.",
        )
        fig = go.Figure(
            go.Heatmap(
                z=heat.to_numpy(), x=[month(p) for p in heat.columns], y=heat.index,
                zmin=-lim, zmax=lim, zmid=0, xgap=3, ygap=3,
                colorscale=[[i / 6, c] for i, c in enumerate(DIVERGING[m])],
                customdata=raw.to_numpy(),
                hovertemplate=(
                    "%{y} · %{x}<br>%{z:+.1%} of budget<br>%{customdata:$,.0f}<extra></extra>"
                ),
                colorbar={"tickformat": "+.0%", "thickness": 8, "outlinewidth": 0,
                          "title": {"text": ""}, "len": 0.9},
            )
        )  # fmt: skip
        fig.update_layout(**tight(base_layout(m, height=60 + 48 * len(heat)), hovermode="closest"))
        fig.update_xaxes(showgrid=False, tickangle=0, nticks=8)
        fig.update_yaxes(showgrid=False, autorange="reversed")
        chart(fig)
        table_view(
            dm[
                ["department", "period", "budget", "actual", "variance", "variance_pct", "material"]
            ].round(4)
        )

    available = [d for d in DEPT_NAMES if d in set(dm["department"])]
    with st.container(border=True):
        head, pick = st.columns([1, 1], vertical_alignment="bottom")
        with head:
            card_header("Category drill-down", "Which lines make up a department's variance")
        with pick:
            dept = st.segmented_control(
                "Department", available, default=available[0], key="drill_dept",
                label_visibility="collapsed", width="stretch",
            )  # fmt: skip
        if not dept:
            st.caption("Pick a department to drill into.")
            return
        cat = variance_at(
            Scope(start=scope.start, end=scope.end, departments=(dept,)), "department_category"
        ).sort_values("variance")
        bars, table = st.columns([1.2, 1], gap="large")
        with bars:
            fig = go.Figure(
                go.Bar(
                    x=cat["variance"], y=cat["category"], orientation="h",
                    marker={"color": [OVER[m] if v > 0 else UNDER[m] for v in cat["variance"]],
                            "cornerradius": 4},
                    customdata=cat["variance_pct"],
                    hovertemplate="%{y}<br>%{x:$,.0f} (%{customdata:+.1%})<extra></extra>",
                )
            )  # fmt: skip
            fig.update_layout(
                **tight(base_layout(m, height=60 + 40 * len(cat)), hovermode="closest"),
                bargap=0.5,
            )
            fig.update_xaxes(
                tickformat="$~s", showgrid=True, zeroline=True,
                zerolinecolor=INK[m]["axis"], zerolinewidth=1,
            )  # fmt: skip
            fig.update_yaxes(showgrid=False)
            chart(fig)
        with table:
            st.dataframe(
                cat.sort_values("variance", key=lambda s: s.abs(), ascending=False)[
                    ["category", "budget", "actual", "variance", "variance_pct"]
                ].assign(variance_pct=lambda f: f["variance_pct"] * 100),
                hide_index=True,
                width="stretch",
                column_config={
                    "category": "Category",
                    "budget": st.column_config.NumberColumn("Budget", format="compact"),
                    "actual": st.column_config.NumberColumn("Actual", format="compact"),
                    "variance": st.column_config.NumberColumn("Variance", format="compact"),
                    "variance_pct": st.column_config.NumberColumn("Var %", format="%+.1f%%"),
                },
            )


# --- reconciliation -------------------------------------------------------------------


def reconciliation_tab(scope: Scope) -> None:
    summ, exc = recon(scope)
    total_txn = int(summ.loc[summ["status"] != "unmatched_ledger_entry", "items"].sum())
    matched = int(summ.loc[summ["status"] == "matched", "items"].sum())
    m = mode()

    with st.container(border=True):
        card_header(
            "Ledger reconciliation",
            f"Matched means one ledger entry with the same reference, the same amount to the "
            f"cent, posted within {POSTING_WINDOW_DAYS} days.",
        )
        a, b, c = st.columns(3, gap="medium")
        a.metric("Transactions reconciled", f"{matched:,}", delta=f"of {total_txn:,}",
                 delta_color="off", delta_arrow="off")  # fmt: skip
        b.metric("Exceptions", f"{len(exc):,}", delta="need review", delta_color="off",
                 delta_arrow="off")  # fmt: skip
        c.metric("Exception exposure", usd(float(exc["exposure"].sum()) if len(exc) else 0.0),
                 delta="dollars not tied out", delta_color="off", delta_arrow="off")  # fmt: skip

    ex_summ = summ[summ["status"] != "matched"].copy()
    ex_summ["label"] = ex_summ["status"].map(RECON_LABEL)
    ex_summ = ex_summ.sort_values("exposure")
    with st.container(border=True):
        card_header("Exposure by exception type", "Dollars at stake in each kind of break")
        fig = go.Figure(
            go.Bar(
                x=ex_summ["exposure"], y=ex_summ["label"], orientation="h",
                marker={"color": dept_colors(m)["Engineering"], "cornerradius": 4},
                customdata=ex_summ["items"],
                hovertemplate="%{y}<br>%{x:$,.0f} across %{customdata:,} items<extra></extra>",
            )
        )  # fmt: skip
        fig.update_layout(
            **tight(base_layout(m, height=60 + 40 * len(ex_summ)), hovermode="closest"),
            bargap=0.5,
        )
        fig.update_xaxes(tickformat="$~s", showgrid=True)
        fig.update_yaxes(showgrid=False)
        chart(fig)

    with st.container(border=True):
        card_header("Exceptions", "Filter by type; sorted by period")
        options = [RECON_LABEL[s] for s in RECON_LABEL if s != "matched"]
        pick = st.pills(
            "Exception type", options, selection_mode="multi", default=options,
            label_visibility="collapsed",
        )  # fmt: skip
        keep = [k for k, v in RECON_LABEL.items() if v in (pick or [])]
        shown = exc[exc["status"].isin(keep)].assign(status=lambda f: f["status"].map(RECON_LABEL))
        st.dataframe(
            shown,
            hide_index=True,
            width="stretch",
            height=420,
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
                "lag_days": st.column_config.NumberColumn("Lag (days)"),
            },
        )


# --- anomalies ------------------------------------------------------------------------


def anomalies_tab(scope: Scope) -> None:
    frame = anomalies(scope)
    if frame.empty:
        with st.container(border=True):
            card_header("Flagged transactions")
            st.caption("No transactions flagged in this scope.")
        return
    m = mode()
    with st.container(border=True):
        card_header(
            f"{len(frame)} flagged transactions",
            f"Size relative to the median for the same department and category. Flagged when the "
            f"robust z-score of log(amount) is above {THRESHOLD}.",
        )
        fig = go.Figure(
            go.Scatter(
                x=pd.to_datetime(frame["txn_date"]), y=frame["ratio_to_median"], mode="markers",
                marker={"size": 9, "color": dept_colors(m)["Engineering"],
                        "line": {"width": 2, "color": INK[m]["surface"]}},
                customdata=frame[["department", "category", "vendor", "amount", "robust_z"]]
                .to_numpy(),
                hovertemplate=(
                    "%{customdata[0]} · %{customdata[1]}<br>%{customdata[2]}<br>"
                    "%{customdata[3]:$,.2f} (%{y:.1f}x median)<br>"
                    "z = %{customdata[4]:.2f}<extra></extra>"
                ),
            )
        )  # fmt: skip
        fig.update_layout(**tight(base_layout(m, height=280), hovermode="closest"))
        ticks = [2, 5, 10, 20, 50]
        fig.update_yaxes(type="log", tickvals=ticks, ticktext=[f"{t}x" for t in ticks])
        chart(fig)

    with st.container(border=True):
        card_header("Review queue", "Largest deviation first")
        st.dataframe(
            frame.drop(columns="period"),
            hide_index=True,
            width="stretch",
            height=420,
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


# --- insights and ask -----------------------------------------------------------------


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


def _withheld(report: VerificationReport) -> None:
    for s in report.suppressed:
        reasons = "; ".join(c.reason for c in s.claims if c.verdict.value != "supported")
        st.markdown(f":red-badge[:material/block: Withheld] :gray[~~{s.text}~~]  \n{reasons}")


def insights_tab(scope: Scope, provider_name: str) -> None:
    with st.container(border=True):
        head, toggle = st.columns([3, 1.2], vertical_alignment="center")
        with head:
            card_header(
                "Verified commentary",
                "The agent drafts commentary on material variances. Every amount, trend, ranking "
                "and cause is re-checked against the database before it is shown; anything that "
                "fails is withheld with the reason.",
            )
        with toggle:
            simulate = st.toggle(
                "Simulate a hallucinating model",
                help="Injects the 4 deliberately false claims from the evaluation set "
                "into the first draft.",
            )
        items = insights(scope, provider_name, simulate)
        if not items:
            st.caption("No material variances in this scope, so there is nothing to narrate.")
            return
        counts = {"supported": 0, "contradicted": 0, "unverifiable": 0}
        for i in items:
            for k, v in i.report.counts().items():
                counts[k] += v
        withheld = sum(len(i.report.suppressed) for i in items)
        a, b, c = st.columns(3, gap="medium")
        a.metric("Claims checked", f"{sum(counts.values()):,}")
        b.metric("Supported by the data", f"{counts['supported']:,}")
        c.metric("Sentences withheld", f"{withheld:,}")

    for insight in items:
        with st.container(border=True):
            head, badge = st.columns([4, 1], vertical_alignment="center")
            head.markdown(f"##### {insight.title}")
            with badge, st.container(horizontal=True, horizontal_alignment="right"):
                status_badge(insight.report.status)
            st.write(insight.report.verified_text or "_All sentences in this draft were withheld._")
            _withheld(insight.report)
            with st.expander(
                f"Claims checked ({len(insight.report.claims)})", icon=":material/fact_check:"
            ):
                st.dataframe(_claims_table(insight.report), hide_index=True, width="stretch")


def ask_tab(scope: Scope, provider_name: str) -> None:
    examples = [
        "Why was Operations over budget in July 2025?",
        "How much did Marketing spend in Q4 2025?",
        "How many anomalies did Sales have in 2025?",
    ]
    with st.container(border=True):
        card_header(
            "Ask the ledger",
            "Answers are retrieved with SQL, phrased by the model and verified before they are "
            "shown. Questions without a period use the sidebar period.",
        )
        pick = st.pills("Examples", examples, selection_mode="single", label_visibility="collapsed")
        question = st.text_input(
            "Question", value=pick or "", placeholder="e.g. " + examples[0],
            label_visibility="collapsed",
        )  # fmt: skip
    if not question:
        return
    answer = FinanceAgent(engine(), get_provider(provider_name)).answer(question, scope)
    with st.container(border=True):
        status_badge(answer.report.status)
        if answer.report.status == "verified":
            st.markdown(f"#### {answer.draft}")
        else:
            st.write(
                "The drafted answer could not be verified against the data, so it is withheld."
            )
            st.markdown(f":gray[Draft: ~~{answer.draft}~~]")
        if answer.report.claims:
            with st.expander("Claims checked", icon=":material/fact_check:"):
                st.dataframe(_claims_table(answer.report), hide_index=True, width="stretch")


# --- page -----------------------------------------------------------------------------


def header(scope: Scope) -> None:
    who = ", ".join(scope.departments) if scope.departments else "All departments"
    summ, _ = recon(scope)
    n_txn = int(summ.loc[summ["status"] != "unmatched_ledger_entry", "items"].sum())
    st.markdown(f"## {who}")
    with st.container(horizontal=True, gap="small", vertical_alignment="center"):
        st.badge(
            format_period(scope.start, scope.end), icon=":material/calendar_month:", color="blue"
        )
        st.badge(f"{n_txn:,} transactions", icon=":material/receipt_long:", color="gray")
        st.badge("Synthetic data", icon=":material/science:", color="gray")


def main() -> None:
    st.html(LAYOUT_CSS)
    scope, provider_name = sidebar()
    engine()
    header(scope)
    tabs = st.tabs(TABS)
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
