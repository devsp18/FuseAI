from __future__ import annotations

import json
import socket

import pytest

from fuse.agent import (
    SYSTEM_PROMPT,
    FakeLLMProvider,
    FinanceAgent,
    LLMProvider,
    OpenAIProvider,
    ProviderUnavailableError,
    get_provider,
)
from fuse.agent.providers import FACTS_RE
from fuse.agent.retrieval import parse_question, variance_findings
from fuse.scope import Scope
from fuse.verification.parsing import Vocabulary


@pytest.fixture
def no_network(monkeypatch):
    def guard(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", guard)


def test_default_provider_is_fake(monkeypatch):
    monkeypatch.delenv("FUSE_LLM_PROVIDER", raising=False)
    assert isinstance(get_provider(), FakeLLMProvider)


def test_openai_provider_requires_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ProviderUnavailableError):
        OpenAIProvider()
    monkeypatch.setenv("FUSE_LLM_PROVIDER", "openai")
    with pytest.raises(ProviderUnavailableError):
        get_provider()


def test_unknown_provider_is_rejected():
    with pytest.raises(ProviderUnavailableError):
        get_provider("something-else")


def test_providers_share_the_abstract_interface():
    assert issubclass(FakeLLMProvider, LLMProvider)
    assert issubclass(OpenAIProvider, LLMProvider)


def test_fake_provider_is_deterministic(full_engine):
    scope = Scope(start="2025-01", end="2025-12")
    a = [i.draft for i in FinanceAgent(full_engine, FakeLLMProvider()).insights(scope)]
    b = [i.draft for i in FinanceAgent(full_engine, FakeLLMProvider()).insights(scope)]
    assert a == b
    assert a


def test_prompt_carries_rules_and_only_retrieved_facts(full_engine):
    provider = FakeLLMProvider()
    scope = Scope(start="2025-07", end="2025-07")
    FinanceAgent(full_engine, provider).insights(scope)
    system, prompt = provider.calls[0]
    assert system == SYSTEM_PROMPT
    facts = json.loads(FACTS_RE.search(prompt).group("json"))
    expected = [f.model_dump() for f in variance_findings(full_engine, scope)]
    assert facts == {"task": "variance_insights", "findings": expected}


def test_fake_narrative_verifies_cleanly_across_scopes(full_engine, no_network):
    agent = FinanceAgent(full_engine, FakeLLMProvider())
    scopes = [
        Scope(),
        Scope(start="2025-01", end="2025-12"),
        Scope(departments=("Marketing",)),
        Scope(start="2024-01", end="2024-06", departments=("Engineering", "Operations")),
    ]
    insights = [i for s in scopes for i in agent.insights(s, limit=10)]
    assert len(insights) >= 10
    for insight in insights:
        assert insight.report.status == "verified", insight.draft
        assert insight.report.counts()["supported"] >= 3


@pytest.mark.parametrize(
    ("question", "metric", "dept", "cat", "start", "end"),
    [
        ("How much did Marketing spend in Q4 2025?", "actual", "Marketing", None, "2025-10", "2025-12"),
        ("What was the Sales budget?", "budget", "Sales", None, "2025-01", "2025-12"),
        ("Why was Operations over budget in July 2025?", "driver", "Operations", None, "2025-07", "2025-07"),
        (
            "Any anomalies in Engineering Cloud Infrastructure in March 2025?",
            "anomaly_count", "Engineering", "Cloud Infrastructure", "2025-03", "2025-03",
        ),
        ("Is Marketing over budget?", "variance", "Marketing", None, "2025-01", "2025-12"),
    ],
)  # fmt: skip
def test_question_parsing(full_engine, question, metric, dept, cat, start, end):
    vocab = Vocabulary.from_db(full_engine)
    q = parse_question(question, vocab, Scope(start="2025-01", end="2025-12"))
    assert (q.metric, q.department, q.category, q.start, q.end) == (metric, dept, cat, start, end)


@pytest.mark.parametrize(
    "question",
    [
        "How much did Marketing spend in Q4 2025?",
        "What was Engineering's budget in 2025?",
        "Was Sales over budget in March 2025?",
        "How many anomalies did Operations have in 2025?",
        "Why was Marketing over budget in November 2025?",
        "What did Engineering spend on Cloud Infrastructure in 2025?",
        "Was Marketing over budget on Paid Media from March 2025 to May 2025?",
    ],
)
def test_answers_are_verified(full_engine, question):
    answer = FinanceAgent(full_engine, FakeLLMProvider()).answer(question, Scope())
    assert answer.report.status == "verified", (answer.draft, answer.report.claims)
    assert answer.report.claims


def test_unsupported_question_gets_a_claim_free_reply(full_engine):
    answer = FinanceAgent(full_engine, FakeLLMProvider()).answer("Tell me a joke", Scope())
    assert answer.parsed.metric is None
    assert answer.report.claims == []
