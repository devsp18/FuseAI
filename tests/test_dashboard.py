from __future__ import annotations

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from fuse.config import PROJECT_ROOT

APP = str(PROJECT_ROOT / "fuse" / "dashboard" / "app.py")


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


def test_all_tabs_render_without_errors(app):
    assert [t.label for t in app.tabs] == [
        "Overview", "Variance", "Reconciliation", "Anomalies", "Insights", "Ask",
    ]  # fmt: skip
    labels = [m.label for m in app.metric]
    assert "Total actual spend" in labels
    assert "Recon match rate" in labels
    driver = next(m for m in app.metric if m.label == "Top variance driver")
    assert driver.delta == "Marketing / Paid Media"
    assert "Claims checked" in labels


def test_overview_shows_15_kpis_plus_section_metrics(app):
    kpi_metrics = [m for m in app.metric if m.label not in {
        "Transactions reconciled", "Exceptions", "Exception exposure",
        "Claims checked", "Supported by the data", "Sentences withheld",
    }]  # fmt: skip
    assert len(kpi_metrics) == 15


def test_default_insights_have_nothing_withheld(app):
    withheld = next(m for m in app.metric if m.label == "Sentences withheld")
    assert withheld.value == "0"


def test_hallucination_toggle_withholds_the_four_false_claims(app):
    app.toggle[0].set_value(True).run()
    assert not app.exception
    withheld = next(m for m in app.metric if m.label == "Sentences withheld")
    assert withheld.value == "4"


def test_department_filter_and_question(app):
    app.multiselect[0].set_value(["Operations"]).run()
    assert not app.exception
    assert app.markdown[1].value == "## Operations" or any(
        md.value == "## Operations" for md in app.markdown
    )
    app.text_input[0].set_value("Why was Operations over budget in July 2025?").run()
    assert not app.exception
    assert any("driven by Facilities" in md.value for md in app.markdown)
