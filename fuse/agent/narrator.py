"""The finance agent: retrieve facts, ask the LLM to narrate, verify before display."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel
from sqlalchemy import Engine

from fuse.agent.providers import LLMProvider, get_provider
from fuse.agent.retrieval import (
    ParsedQuestion,
    VarianceFinding,
    answer_facts,
    parse_question,
    variance_findings,
)
from fuse.scope import Scope
from fuse.verification import VerificationReport, Verifier

SYSTEM_PROMPT = """You are FUSE, a finance analyst assistant writing variance commentary
for a finance leader. Rules:
1. Use only the figures in the <facts> block. Never estimate, round differently or invent numbers.
2. Every sentence names its department and its month (for example "November 2025").
3. Write dollar amounts exactly as given, to the cent, with a $ sign and thousands separators.
4. Write percentages with one decimal place followed by %.
5. Attribute a variance only to the driver_category in the facts. Do not speculate about
   business reasons (hiring, contracts, pricing, leases, etc.) that the facts do not contain.
6. Use these phrasings: "spent $X against a budget of $Y", "over budget by $X (P%)",
   "was driven by <category>", "spend rose P% month-over-month", "recorded N anomalous
   transactions".
7. One paragraph per finding, separated by a blank line. No headings, no bullet points.
Every number you write is automatically checked against the ledger; sentences that do
not check out are removed before anyone reads them."""


UNSUPPORTED_QUESTION_REPLY = (
    "I can answer questions about spend, budget, variance, anomalies and variance drivers."
)


class Insight(BaseModel):
    title: str
    finding: VarianceFinding | None
    draft: str
    report: VerificationReport


class Answer(BaseModel):
    question: str
    parsed: ParsedQuestion
    draft: str
    report: VerificationReport


def _facts_block(facts: dict[str, Any]) -> str:
    return f"<facts>\n{json.dumps(facts, indent=2, default=str)}\n</facts>"


class FinanceAgent:
    def __init__(self, engine: Engine, provider: LLMProvider | None = None):
        self.engine = engine
        self.provider = provider or get_provider()
        self.verifier = Verifier(engine)

    def insights(self, scope: Scope, limit: int = 6) -> list[Insight]:
        """Narrate the material variances in scope; each paragraph verified separately."""
        findings = variance_findings(self.engine, scope, limit=limit)
        if not findings:
            return []
        facts = {"task": "variance_insights", "findings": [f.model_dump() for f in findings]}
        prompt = (
            f"{_facts_block(facts)}\n\nWrite one paragraph of commentary per finding, "
            "in the order given."
        )
        draft = self.provider.complete(SYSTEM_PROMPT, prompt)
        paragraphs = [p.strip() for p in draft.split("\n\n") if p.strip()]
        out = []
        for i, paragraph in enumerate(paragraphs):
            finding = findings[i] if i < len(findings) else None
            title = (
                f"{finding.department} · {finding.period_label}"
                if finding
                else "Additional commentary"
            )
            out.append(
                Insight(
                    title=title,
                    finding=finding,
                    draft=paragraph,
                    report=self.verifier.verify(paragraph),
                )
            )
        return out

    def answer(self, question: str, scope: Scope) -> Answer:
        parsed = parse_question(question, self.verifier.vocab, scope)
        if parsed.metric is None:
            draft = UNSUPPORTED_QUESTION_REPLY
        else:
            facts = answer_facts(self.engine, parsed)
            prompt = f"{_facts_block(facts)}\n\nAnswer the question in one sentence: {question}"
            draft = self.provider.complete(SYSTEM_PROMPT, prompt).strip()
        return Answer(
            question=question, parsed=parsed, draft=draft, report=self.verifier.verify(draft)
        )
