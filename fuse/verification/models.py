"""Typed claims, verdicts and reports produced by the verification framework."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

ClaimKind = Literal[
    "actual",  # "Marketing spent $1.2M in November 2025"
    "budget",  # "... against a budget of $980,000"
    "variance",  # "over budget by $147,884 (16.2%)" or just "over budget"
    "trend",  # "spend rose 12.4% month-over-month"
    "anomaly_count",  # "3 anomalous transactions"
    "driver",  # "driven by Paid Media" / "due to <cause>"
    "ranking",  # "the largest budget variance of any department"
    "unparsed_number",  # a number no pattern accounts for: fail closed
]


class Verdict(StrEnum):
    SUPPORTED = "supported"
    CONTRADICTED = "contradicted"
    UNVERIFIABLE = "unverifiable"


class Claim(BaseModel):
    kind: ClaimKind
    span: str
    sentence_index: int
    department: str | None = None
    category: str | None = None
    start: str | None = None
    end: str | None = None
    value: float | None = None
    tolerance: float | None = None
    unit: Literal["usd", "pct", "count"] | None = None
    direction: Literal["over", "under", "up", "down"] | None = None
    basis: Literal["mom", "yoy"] | None = None
    cause: str | None = None
    measure: Literal["variance", "overspend", "spend"] | None = None


class CheckedClaim(BaseModel):
    claim: Claim
    verdict: Verdict
    expected: str | None = None
    reason: str


class SentenceResult(BaseModel):
    index: int
    text: str
    claims: list[CheckedClaim]

    @property
    def verified(self) -> bool:
        return all(c.verdict == Verdict.SUPPORTED for c in self.claims)


class VerificationReport(BaseModel):
    sentences: list[SentenceResult]

    @property
    def claims(self) -> list[CheckedClaim]:
        return [c for s in self.sentences for c in s.claims]

    @property
    def verified_text(self) -> str:
        """Only the sentences whose every claim is supported."""
        return " ".join(s.text for s in self.sentences if s.verified)

    @property
    def suppressed(self) -> list[SentenceResult]:
        return [s for s in self.sentences if not s.verified]

    @property
    def status(self) -> Literal["verified", "partially_verified", "rejected"]:
        if not self.suppressed:
            return "verified"
        if len(self.suppressed) == len(self.sentences):
            return "rejected"
        return "partially_verified"

    def counts(self) -> dict[str, int]:
        out = {v.value: 0 for v in Verdict}
        for c in self.claims:
            out[c.verdict.value] += 1
        return out
