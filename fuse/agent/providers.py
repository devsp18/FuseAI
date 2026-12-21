"""LLM provider interface.

`FakeLLMProvider` is the default and the only provider used in tests and CI:
it is deterministic and makes no network calls. `OpenAIProvider` is optional
and only constructed when OPENAI_API_KEY is present in the environment.
"""

from __future__ import annotations

import json
import os
import re
from abc import ABC, abstractmethod
from typing import Any

from fuse.config import llm_provider_name, openai_model


class ProviderUnavailableError(RuntimeError):
    """Raised when a configured provider cannot be used (e.g. no API key)."""


class LLMProvider(ABC):
    name: str = "abstract"

    @abstractmethod
    def complete(self, system: str, prompt: str) -> str:
        """Return the model's text response for a system + user prompt."""


FACTS_RE = re.compile(r"<facts>\s*(?P<json>.*?)\s*</facts>", re.S)


class FakeLLMProvider(LLMProvider):
    """Deterministic stand-in for an LLM.

    It reads the JSON facts block that the agent embeds in every prompt and
    writes narrative from fixed templates, the way a well-behaved model
    following the system prompt would. `inject` appends extra sentences to
    given paragraphs, which is how the evaluation suite simulates a model that
    hallucinates.
    """

    name = "fake"

    def __init__(self, inject: dict[int, list[str]] | None = None):
        self.inject = inject or {}
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, prompt: str) -> str:
        self.calls.append((system, prompt))
        match = FACTS_RE.search(prompt)
        if not match:
            return "I can only comment on figures provided in a facts block."
        facts: dict[str, Any] = json.loads(match.group("json"))
        if facts.get("task") == "variance_insights":
            paragraphs = [_render_finding(f) for f in facts["findings"]]
        elif facts.get("task") == "answer":
            paragraphs = [_render_answer(facts)]
        else:
            paragraphs = ["I can only comment on figures provided in a facts block."]
        for idx, extra in sorted(self.inject.items()):
            while len(paragraphs) <= idx:
                paragraphs.append("")
            paragraphs[idx] = " ".join(p for p in [paragraphs[idx], *extra] if p)
        return "\n\n".join(paragraphs)


def _usd(x: float) -> str:
    return f"${abs(x):,.2f}"


def _possessive(name: str) -> str:
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def _render_finding(f: dict[str, Any]) -> str:
    dept, month = f["department"], f["period_label"]
    direction = "over" if f["variance"] > 0 else "under"
    out = [
        f"In {month}, {dept} spent {_usd(f['actual'])} against a budget of {_usd(f['budget'])}, "
        f"{direction} budget by {_usd(f['variance'])} ({abs(f['variance_pct']) * 100:.1f}%).",
        f"{_possessive(dept)} variance in {month} was driven by {f['driver_category']}.",
    ]
    if f.get("mom_change") is not None:
        verb = "rose" if f["mom_change"] > 0 else "fell"
        out.append(
            f"{dept} spend {verb} {abs(f['mom_change']) * 100:.1f}% month-over-month in {month}."
        )
    n = f.get("anomaly_count", 0)
    if n:
        noun = "transaction" if n == 1 else "transactions"
        out.append(f"{dept} recorded {n} anomalous {noun} in {month}.")
    out.append(
        f"Suggested next step: review {f['driver_category']} commitments "
        f"with the {dept} budget owner."
    )
    return " ".join(out)


def _render_answer(f: dict[str, Any]) -> str:
    who = f.get("department") or "All departments"
    on = f" on {f['category']}" if f.get("category") else ""
    for_cat = f" for {f['category']}" if f.get("category") else ""
    when = f["period_label"]
    metric = f["metric"]
    if metric == "actual":
        return f"In {when}, {who} spent {_usd(f['actual'])}{on}."
    if metric == "budget":
        return f"In {when}, {who} had a budget of {_usd(f['budget'])}{for_cat}."
    if metric == "variance":
        subject = f"{who} {f['category']} spend was" if f.get("category") else f"{who} was"
        direction = "over" if f["variance"] > 0 else "under"
        return (
            f"In {when}, {subject} {direction} budget by {_usd(f['variance'])} "
            f"({abs(f['variance_pct']) * 100:.1f}%)."
        )
    if metric == "anomaly_count":
        n = f["anomaly_count"]
        noun = "transaction" if n == 1 else "transactions"
        return f"In {when}, {who} had {n if n else 'no'} anomalous {noun}{for_cat}."
    if metric == "driver":
        if not f.get("driver_category"):
            return f"In {when}, no single category explains the {who} variance."
        return f"In {when}, the {who} variance was driven by {f['driver_category']}."
    return "I can answer questions about spend, budget, variance, anomalies and variance drivers."


class OpenAIProvider(LLMProvider):
    """Optional real model. Requires `pip install .[openai]` and OPENAI_API_KEY."""

    name = "openai"

    def __init__(self, model: str | None = None):
        if not os.environ.get("OPENAI_API_KEY"):
            raise ProviderUnavailableError("OPENAI_API_KEY is not set")
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise ProviderUnavailableError("the 'openai' package is not installed") from exc
        self.model = model or openai_model()
        self._client = OpenAI()  # reads OPENAI_API_KEY from the environment itself

    def complete(self, system: str, prompt: str) -> str:  # pragma: no cover - network
        response = self._client.chat.completions.create(
            model=self.model,
            temperature=0,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content or ""


def get_provider(name: str | None = None) -> LLMProvider:
    """Provider selected by FUSE_LLM_PROVIDER (default 'fake')."""
    name = (name or llm_provider_name()).lower()
    if name == "fake":
        return FakeLLMProvider()
    if name == "openai":
        return OpenAIProvider()
    raise ProviderUnavailableError(f"unknown LLM provider {name!r} (expected 'fake' or 'openai')")
