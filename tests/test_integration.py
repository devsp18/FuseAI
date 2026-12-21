"""End-to-end: generate -> load -> analyse -> agent -> verification, on a small sample."""

from __future__ import annotations

import pytest

from fuse.agent import FakeLLMProvider, FinanceAgent
from fuse.cli import main
from fuse.kpi import compute_kpis
from fuse.reconciliation import summary
from fuse.scope import Scope, query_scalar
from fuse.variance import flagged_variances


def test_pipeline_end_to_end_on_small_sample(small_engine):
    n_txn = query_scalar(small_engine, "SELECT COUNT(*) FROM transactions")
    assert 1_000 < n_txn < 10_000
    assert query_scalar(small_engine, "SELECT COUNT(*) FROM anomaly_flags") > 0
    assert query_scalar(small_engine, "SELECT COUNT(*) FROM reconciliation_results") >= n_txn

    scope = Scope(start="2025-01", end="2025-12")
    kpis = compute_kpis(small_engine, scope)
    assert len(kpis) == 15
    assert all(k.value is not None for k in kpis)

    recon = summary(small_engine, scope).set_index("status")
    assert recon.loc["matched", "items"] > 0

    assert not flagged_variances(small_engine, scope).empty
    insights = FinanceAgent(small_engine, FakeLLMProvider()).insights(scope)
    assert insights
    assert all(i.report.status == "verified" for i in insights)

    bad = FakeLLMProvider(inject={0: ["In March 2025, Sales spent $1.00."]})
    first = FinanceAgent(small_engine, bad).insights(scope)[0]
    assert [s.text for s in first.report.suppressed] == ["In March 2025, Sales spent $1.00."]


@pytest.fixture
def cli_db(tmp_path, monkeypatch):
    monkeypatch.setenv("FUSE_DATABASE_URL", f"sqlite:///{tmp_path / 'cli.db'}")
    monkeypatch.setenv("FUSE_LLM_PROVIDER", "fake")


def test_cli_commands_run_in_sequence(cli_db, capsys):
    assert main(["build", "--scale", "0.05", "--seed", "3"]) == 0
    assert "transactions" in capsys.readouterr().out

    assert main(["kpis", "--start", "2025-01", "--end", "2025-12"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 15
    assert "Reconciliation match rate" in out

    assert main(["insights", "--dept", "Marketing"]) == 0
    assert "[verified]" in capsys.readouterr().out

    assert main(["ask", "How much did Sales spend in Q1 2025?"]) == 0
    assert "In Q1 2025, Sales spent $" in capsys.readouterr().out


def test_cli_ask_withholds_unverifiable_answers(cli_db, capsys):
    main(["build", "--scale", "0.05", "--seed", "3"])
    capsys.readouterr()
    # No such period in the data: the drafted answer cannot be verified.
    assert main(["ask", "How much did Sales spend in March 2019?"]) == 1
    assert "withheld" in capsys.readouterr().out
