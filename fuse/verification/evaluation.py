"""Run the labeled false/true claim set through the verifier and score it."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import Engine

from fuse.config import PROJECT_ROOT
from fuse.verification.framework import Verifier
from fuse.verification.models import VerificationReport

EVAL_FIXTURE = PROJECT_ROOT / "tests" / "fixtures" / "verification_eval.json"


class EvalCase(BaseModel):
    id: str
    label: str
    text: str
    false_type: str | None = None
    expected_verdict: str | None = None
    expected_kind: str | None = None
    why_false: str | None = None


class EvalOutcome(BaseModel):
    case: EvalCase
    report: VerificationReport

    @property
    def flagged(self) -> bool:
        return self.report.status != "verified"

    @property
    def correct(self) -> bool:
        return self.flagged == (self.case.label == "false")


class EvalSummary(BaseModel):
    outcomes: list[EvalOutcome]

    def _of(self, label: str) -> list[EvalOutcome]:
        return [o for o in self.outcomes if o.case.label == label]

    @property
    def false_caught(self) -> int:
        return sum(o.flagged for o in self._of("false"))

    @property
    def false_total(self) -> int:
        return len(self._of("false"))

    @property
    def true_wrongly_flagged(self) -> int:
        return sum(o.flagged for o in self._of("true"))

    @property
    def true_total(self) -> int:
        return len(self._of("true"))


def load_cases(path: Path = EVAL_FIXTURE) -> list[EvalCase]:
    data = json.loads(path.read_text())
    return [EvalCase(**c) for c in data["claims"]]


def run_evaluation(engine: Engine, cases: list[EvalCase] | None = None) -> EvalSummary:
    verifier = Verifier(engine)
    cases = cases if cases is not None else load_cases()
    return EvalSummary(
        outcomes=[EvalOutcome(case=c, report=verifier.verify(c.text)) for c in cases]
    )


def format_summary(summary: EvalSummary) -> str:
    lines = [
        f"False claims caught:        {summary.false_caught}/{summary.false_total}",
        f"True claims wrongly flagged: {summary.true_wrongly_flagged}/{summary.true_total}",
        "",
        f"{'id':<4} {'label':<6} {'result':<9} {'verdicts':<34} text",
    ]
    for o in summary.outcomes:
        verdicts = ", ".join(f"{c.claim.kind}={c.verdict.value}" for c in o.report.claims)
        result = "flagged" if o.flagged else "passed"
        lines.append(f"{o.case.id:<4} {o.case.label:<6} {result:<9} {verdicts:<34} {o.case.text}")
        for c in o.report.claims:
            if c.verdict.value != "supported":
                lines.append(f"{'':<21}-> {c.reason}")
    return "\n".join(lines)
