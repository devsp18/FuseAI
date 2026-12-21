"""Check each extracted claim against ground truth from the FactStore.

Tolerances follow the precision the text itself displays: "$1.2M" is checked
to +/- $50K, "$147,884" to +/- $0.50, "16.2%" to +/- 0.05pp. On top of that
there is a small materiality floor: 0.1% of the true value for money (so
"$2,270,000" for $2,270,786.34 passes, "$2,260,000" does not) and 0.05pp for
percentages. See ARCHITECTURE.md for the reasoning.
"""

from __future__ import annotations

from fuse.scope import shift_period
from fuse.verification.facts import FactStore
from fuse.verification.models import CheckedClaim, Claim, Verdict
from fuse.verification.parsing import Vocabulary, format_period

MONEY_REL_FLOOR = 0.001
PCT_ABS_FLOOR = 0.0005
AMBIGUOUS = "__ambiguous__"


def _usd(x: float) -> str:
    return f"${x:,.2f}"


def _pct(x: float) -> str:
    return f"{x * 100:.2f}%"


def _money_ok(stated: float, truth: float, half_unit: float | None) -> bool:
    tol = max(half_unit or 0.0, MONEY_REL_FLOOR * abs(truth), 0.01)
    return abs(stated - truth) <= tol


def _pct_ok(stated: float, truth: float, half_unit: float | None) -> bool:
    return abs(stated - truth) <= max(half_unit or 0.0, PCT_ABS_FLOOR)


def _result(
    claim: Claim, verdict: Verdict, reason: str, expected: str | None = None
) -> CheckedClaim:
    return CheckedClaim(claim=claim, verdict=verdict, reason=reason, expected=expected)


def check_claim(claim: Claim, facts: FactStore, vocab: Vocabulary) -> CheckedClaim:
    if claim.kind == "unparsed_number":
        return _result(
            claim, Verdict.UNVERIFIABLE,
            f"number '{claim.span}' is not part of any checkable claim pattern",
        )  # fmt: skip
    if claim.department == AMBIGUOUS:
        return _result(claim, Verdict.UNVERIFIABLE, "sentence names more than one department")
    if claim.start == AMBIGUOUS or claim.start is None or claim.end is None:
        why = "more than one period" if claim.start == AMBIGUOUS else "no time period"
        return _result(claim, Verdict.UNVERIFIABLE, f"sentence states {why}")
    if not facts.has_periods(claim.start, claim.end):
        return _result(claim, Verdict.UNVERIFIABLE, "period is outside the loaded data")

    handler = {
        "actual": _check_amount,
        "budget": _check_amount,
        "variance": _check_variance,
        "trend": _check_trend,
        "anomaly_count": _check_anomalies,
        "driver": _check_driver,
        "ranking": _check_ranking,
    }[claim.kind]
    return handler(claim, facts, vocab)


def _scope_label(claim: Claim) -> str:
    who = " ".join(x for x in (claim.department, claim.category) if x) or "all departments"
    assert claim.start and claim.end
    return f"{who}, {format_period(claim.start, claim.end)}"


def _check_amount(claim: Claim, facts: FactStore, _: Vocabulary) -> CheckedClaim:
    assert claim.start and claim.end and claim.value is not None
    getter = facts.actual if claim.kind == "actual" else facts.budget
    truth = getter(claim.department, claim.category, claim.start, claim.end)
    label = f"{claim.kind} for {_scope_label(claim)}"
    if _money_ok(claim.value, truth, claim.tolerance):
        return _result(claim, Verdict.SUPPORTED, f"{label} matches", _usd(truth))
    return _result(
        claim, Verdict.CONTRADICTED,
        f"{label} is {_usd(truth)}, text says {_usd(claim.value)}", _usd(truth),
    )  # fmt: skip


def _check_variance(claim: Claim, facts: FactStore, _: Vocabulary) -> CheckedClaim:
    assert claim.start and claim.end
    actual = facts.actual(claim.department, claim.category, claim.start, claim.end)
    budget = facts.budget(claim.department, claim.category, claim.start, claim.end)
    var = actual - budget
    true_dir = "over" if var > 0 else "under"
    expected = f"{true_dir} budget by {_usd(abs(var))} ({_pct(abs(var) / budget if budget else 0)})"
    label = _scope_label(claim)
    if claim.direction != true_dir:
        return _result(
            claim, Verdict.CONTRADICTED,
            f"{label} was {true_dir} budget, text says {claim.direction}", expected,
        )  # fmt: skip
    if (
        claim.unit == "usd"
        and claim.value is not None
        and not _money_ok(claim.value, abs(var), claim.tolerance)
    ):
        return _result(
            claim, Verdict.CONTRADICTED,
            f"{label} variance is {_usd(abs(var))}, text says {_usd(claim.value)}", expected,
        )  # fmt: skip
    if claim.unit == "pct" and claim.value is not None:
        if not budget:
            return _result(claim, Verdict.UNVERIFIABLE, "no budget to compute a percentage")
        true_pct = abs(var) / budget
        if not _pct_ok(claim.value, true_pct, claim.tolerance):
            return _result(
                claim, Verdict.CONTRADICTED,
                f"{label} variance is {_pct(true_pct)} of budget, text says {_pct(claim.value)}",
                expected,
            )  # fmt: skip
    return _result(claim, Verdict.SUPPORTED, f"{label} variance matches", expected)


def _check_trend(claim: Claim, facts: FactStore, _: Vocabulary) -> CheckedClaim:
    assert claim.start and claim.end
    if claim.basis == "mom":
        if claim.start != claim.end:
            return _result(
                claim, Verdict.UNVERIFIABLE, "month-over-month claim needs a single month"
            )
        prev_start = prev_end = shift_period(claim.start, -1)
        basis = "month-over-month"
    else:
        prev_start, prev_end = shift_period(claim.start, -12), shift_period(claim.end, -12)
        basis = "year-over-year"
    if not facts.has_periods(prev_start, prev_end):
        return _result(claim, Verdict.UNVERIFIABLE, f"comparison period for {basis} not in data")
    cur = facts.actual(claim.department, claim.category, claim.start, claim.end)
    prev = facts.actual(claim.department, claim.category, prev_start, prev_end)
    if not prev:
        return _result(claim, Verdict.UNVERIFIABLE, "comparison period has no spend")
    change = cur / prev - 1
    true_dir = "up" if change > 0 else "down"
    expected = f"{'rose' if change > 0 else 'fell'} {_pct(abs(change))} {basis}"
    label = _scope_label(claim)
    if claim.direction != true_dir:
        return _result(
            claim, Verdict.CONTRADICTED,
            f"{label} spend went {true_dir} {basis}, text says {claim.direction}", expected,
        )  # fmt: skip
    if claim.value is not None and not _pct_ok(claim.value, abs(change), claim.tolerance):
        return _result(
            claim, Verdict.CONTRADICTED,
            f"{label} {basis} change is {_pct(abs(change))}, text says {_pct(claim.value)}",
            expected,
        )  # fmt: skip
    return _result(claim, Verdict.SUPPORTED, f"{label} {basis} trend matches", expected)


def _check_anomalies(claim: Claim, facts: FactStore, _: Vocabulary) -> CheckedClaim:
    assert claim.start and claim.end and claim.value is not None
    truth = facts.anomaly_count(claim.department, claim.category, claim.start, claim.end)
    label = f"anomalies for {_scope_label(claim)}"
    if int(claim.value) == truth:
        return _result(claim, Verdict.SUPPORTED, f"{label} match", str(truth))
    return _result(
        claim, Verdict.CONTRADICTED, f"{label}: {truth} flagged, text says {int(claim.value)}",
        str(truth),
    )  # fmt: skip


def _check_driver(claim: Claim, facts: FactStore, vocab: Vocabulary) -> CheckedClaim:
    assert claim.start and claim.end and claim.cause is not None
    named = [c for c, _ in vocab.categories_in(claim.cause)]
    if not named:
        return _result(
            claim, Verdict.UNVERIFIABLE,
            f"cause '{claim.cause}' cannot be derived from the transaction or budget data",
        )  # fmt: skip
    if claim.category:
        return _result(claim, Verdict.UNVERIFIABLE, "driver claim about a single category")
    variances = facts.category_variances(claim.department, claim.start, claim.end)
    total = sum(variances.values())
    same_sign = {c: v for c, v in variances.items() if (v > 0) == (total > 0) and v != 0}
    if not same_sign:
        return _result(
            claim, Verdict.CONTRADICTED, "no category moved in the direction of the total"
        )
    top = max(same_sign, key=lambda c: abs(same_sign[c]))
    label = _scope_label(claim)
    expected = f"{top} ({_usd(same_sign[top])})"
    if named[0] != top:
        return _result(
            claim, Verdict.CONTRADICTED,
            f"largest driver for {label} is {top}, text says {named[0]}", expected,
        )  # fmt: skip
    stray = [c for c in named[1:] if c not in same_sign]
    if stray:
        return _result(
            claim, Verdict.CONTRADICTED,
            f"{', '.join(stray)} did not move in the same direction as the total", expected,
        )  # fmt: skip
    return _result(claim, Verdict.SUPPORTED, f"{top} is the largest driver for {label}", expected)


def _check_ranking(claim: Claim, facts: FactStore, _: Vocabulary) -> CheckedClaim:
    assert claim.start and claim.end
    if claim.department is None:
        return _result(claim, Verdict.UNVERIFIABLE, "ranking claim does not name a department")
    measures = facts.department_measures(claim.start, claim.end)
    if claim.measure == "spend":
        scores = {d: m["spend"] for d, m in measures.items()}
    elif claim.measure == "overspend":
        scores = {d: m["variance"] for d, m in measures.items()}
    else:
        scores = {d: abs(m["variance"]) for d, m in measures.items()}
    top = max(scores, key=lambda d: scores[d])
    period = format_period(claim.start, claim.end)
    if top == claim.department:
        return _result(
            claim, Verdict.SUPPORTED, f"{top} ranks first on {claim.measure} in {period}", top
        )
    return _result(
        claim, Verdict.CONTRADICTED,
        f"{top} ranks first on {claim.measure} in {period}, not {claim.department}", top,
    )  # fmt: skip
