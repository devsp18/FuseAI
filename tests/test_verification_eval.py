"""Verification-framework evaluation: 4 deliberately injected false claims.

Runs against the full default dataset with FakeLLMProvider only. No network.
"""

from __future__ import annotations

import pytest

from fuse.agent import FakeLLMProvider, FinanceAgent
from fuse.scope import Scope
from fuse.verification.evaluation import load_cases, run_evaluation

pytestmark = pytest.mark.eval

CASES = load_cases()
FALSE = [c for c in CASES if c.label == "false"]
TRUE = [c for c in CASES if c.label == "true"]


def test_fixture_has_exactly_four_false_claims_of_the_required_types():
    assert len(FALSE) == 4
    assert {c.false_type for c in FALSE} == {
        "wrong_total",
        "swapped_department",
        "fabricated_trend",
        "unsupported_causal",
    }
    assert len(TRUE) >= 8


def test_all_four_false_claims_are_caught_and_no_true_claim_is_flagged(full_engine):
    summary = run_evaluation(full_engine, CASES)
    assert summary.false_caught == 4
    assert summary.false_total == 4
    assert summary.true_wrongly_flagged == 0


@pytest.mark.parametrize("case", FALSE, ids=[c.id for c in FALSE])
def test_each_false_claim_is_caught_for_the_right_reason(full_engine, case):
    outcome = run_evaluation(full_engine, [case]).outcomes[0]
    assert outcome.flagged
    hits = [
        c
        for c in outcome.report.claims
        if c.claim.kind == case.expected_kind and c.verdict.value == case.expected_verdict
    ]
    assert hits, [(c.claim.kind, c.verdict.value, c.reason) for c in outcome.report.claims]


@pytest.mark.parametrize("case", TRUE, ids=[c.id for c in TRUE])
def test_each_true_claim_is_fully_supported(full_engine, case):
    report = run_evaluation(full_engine, [case]).outcomes[0].report
    assert report.claims, "true claim produced no checkable claims"
    assert report.status == "verified", [(c.claim.kind, c.reason) for c in report.claims]


def test_end_to_end_agent_suppresses_exactly_the_injected_false_claims(full_engine):
    """A 'hallucinating' fake model slips the 4 false claims into its first paragraph."""
    injected = [c.text for c in FALSE]
    agent = FinanceAgent(full_engine, provider=FakeLLMProvider(inject={0: injected}))
    insights = agent.insights(Scope(start="2025-01", end="2025-12"))
    assert insights

    first = insights[0]
    suppressed = [s.text for s in first.report.suppressed]
    assert suppressed == injected
    for text in injected:
        assert text not in first.report.verified_text
    assert first.report.status == "partially_verified"

    for insight in insights[1:]:
        assert insight.report.status == "verified"
