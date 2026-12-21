from __future__ import annotations

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from fuse.config import PROJECT_ROOT

APP = str(PROJECT_ROOT / "fuse" / "dashboard" / "app.py")
SECTION_METRICS = {
    "Transactions reconciled", "Exceptions", "Exception exposure",
    "Claims checked", "Supported by the data", "Sentences withheld",
}  # fmt: skip


@pytest.fixture
def app(full_engine, monkeypatch):
    monkeypatch.setenv("FUSE_DATABASE_URL", full_engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv("FUSE_LLM_PROVIDER", "fake")
    st.cache_data.clear()
    st.cache_resource.clear()
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


def _metric(at, label):
    return next(m for m in at.metric if m.label == label)


def test_all_tabs_render_without_errors(app):
    labels = [t.label.split(": ", 1)[-1] for t in app.tabs]
    assert labels == ["Overview", "Variance", "Reconciliation", "Anomalies", "Insights", "Ask"]
    metric_labels = [m.label for m in app.metric]
    assert "Actual spend" in metric_labels
    assert "Recon match rate" in metric_labels
    assert _metric(app, "Top driver").delta == "Marketing / Paid Media"
    assert "Claims checked" in metric_labels


def test_overview_shows_all_15_kpis(app):
    kpi_metrics = [m for m in app.metric if m.label not in SECTION_METRICS]
    assert len(kpi_metrics) == 15


def test_default_insights_have_nothing_withheld(app):
    assert _metric(app, "Sentences withheld").value == "0"


def test_hallucination_toggle_withholds_the_four_false_claims(app):
    app.toggle[0].set_value(True).run()
    assert not app.exception
    assert _metric(app, "Sentences withheld").value == "4"


def test_period_preset_changes_scope(app):
    before = _metric(app, "Actual spend").value
    app.segmented_control(key="preset").set_value("Q4 25").run()
    assert not app.exception
    assert tuple(app.select_slider[0].value) == ("2025-10", "2025-12")
    assert _metric(app, "Actual spend").value != before


def test_department_filter_and_question(app):
    app.pills(key="departments").set_value(["Operations"]).run()
    assert not app.exception
    assert any(md.value == "## Operations" for md in app.markdown)
    app.text_input[0].set_value("Why was Operations over budget in July 2025?").run()
    assert not app.exception
    assert any("driven by Facilities" in md.value for md in app.markdown)
