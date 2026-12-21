from __future__ import annotations

import pytest

from fuse.verification import Verdict, verify_text
from fuse.verification.extractor import extract_sentence, split_sentences
from fuse.verification.parsing import (
    MONEY_RE,
    PCT_RE,
    Vocabulary,
    find_periods,
    format_period,
    parse_money,
    parse_pct,
)

VOCAB = Vocabulary(
    departments=("Engineering", "Marketing", "Operations", "Sales"),
    categories=("Events", "Paid Media", "Payroll", "Software Licenses", "Travel & Entertainment"),
)


@pytest.mark.parametrize(
    ("text", "value", "half"),
    [
        ("$190,564.50", 190_564.50, 0.005),
        ("$1.2M", 1_200_000, 50_000),
        ("$2.27M", 2_270_000, 5_000),
        ("$45K", 45_000, 500),
        ("$3 million", 3_000_000, 500_000),
    ],
)
def test_money_parsing_and_display_precision(text, value, half):
    v, h = parse_money(MONEY_RE.search(text))
    assert v == pytest.approx(value)
    assert h == pytest.approx(half)


def test_percent_parsing():
    v, h = parse_pct(PCT_RE.search("33.4%"))
    assert v == pytest.approx(0.334)
    assert h == pytest.approx(0.0005)


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [
        ("in July 2025", "2025-07", "2025-07"),
        ("for 2025-03", "2025-03", "2025-03"),
        ("during Q4 2025", "2025-10", "2025-12"),
        ("in FY2025", "2025-01", "2025-12"),
        ("for fiscal year 2024", "2024-01", "2024-12"),
        ("from March 2025 to May 2025", "2025-03", "2025-05"),
    ],
)
def test_period_expressions(text, start, end):
    periods = find_periods(text)
    assert len(periods) == 1
    assert (periods[0].start, periods[0].end) == (start, end)


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("2025-07", "2025-07"),
        ("2025-01", "2025-12"),
        ("2025-10", "2025-12"),
        ("2024-11", "2025-02"),
    ],
)
def test_format_period_round_trips(start, end):
    parsed = find_periods(format_period(start, end))
    assert [(p.start, p.end) for p in parsed] == [(start, end)]


def test_sentence_split_keeps_decimals_together():
    text = "Marketing spent $1.2M in May 2025. Sales was over budget in May 2025."
    assert split_sentences(text) == [
        "Marketing spent $1.2M in May 2025.",
        "Sales was over budget in May 2025.",
    ]


def test_extractor_reads_every_claim_in_a_dense_sentence():
    s = (
        "In July 2025, Operations spent $761,464.50 against a budget of $570,900.00, "
        "over budget by $190,564.50 (33.4%), driven by Payroll."
    )
    kinds = sorted(c.kind for c in extract_sentence(0, s, VOCAB))
    assert kinds == ["actual", "budget", "driver", "variance", "variance"]


def test_stray_number_becomes_unparsed_claim():
    claims = extract_sentence(0, "Marketing renewed 3 contracts in May 2025.", VOCAB)
    assert [c.kind for c in claims] == ["unparsed_number"]


def test_category_inside_cause_is_not_the_claim_scope():
    claims = extract_sentence(
        0, "Marketing was over budget in May 2025, driven by Paid Media.", VOCAB
    )
    variance = next(c for c in claims if c.kind == "variance")
    assert variance.category is None
    assert variance.department == "Marketing"


# --- checks against the real dataset ------------------------------------------------


def _verdicts(engine, text):
    return [(c.claim.kind, c.verdict) for c in verify_text(engine, text).claims]


def test_rounded_figures_pass_only_within_displayed_precision(full_engine):
    # True Q4 2025 Marketing spend is $2,270,786.34.
    assert _verdicts(full_engine, "In Q4 2025, Marketing spent $2.3M.") == [
        ("actual", Verdict.SUPPORTED)
    ]
    assert _verdicts(full_engine, "In Q4 2025, Marketing spent $2.25M.") == [
        ("actual", Verdict.CONTRADICTED)
    ]
    # Within the 0.1% materiality floor (0.03% off) vs. outside it (0.47% off).
    assert _verdicts(full_engine, "In Q4 2025, Marketing spent $2,270,000.") == [
        ("actual", Verdict.SUPPORTED)
    ]
    assert _verdicts(full_engine, "In Q4 2025, Marketing spent $2,260,000.") == [
        ("actual", Verdict.CONTRADICTED)
    ]


def test_wrong_direction_is_contradicted_even_without_numbers(full_engine):
    assert _verdicts(full_engine, "Operations was under budget in July 2025.") == [
        ("variance", Verdict.CONTRADICTED)
    ]


def test_wrong_driver_category_is_contradicted(full_engine):
    out = _verdicts(full_engine, "Operations' variance in July 2025 was driven by Payroll.")
    assert out == [("driver", Verdict.CONTRADICTED)]


@pytest.mark.parametrize(
    ("text", "reason_fragment"),
    [
        ("Marketing spent $2.27M.", "no time period"),
        ("Marketing and Sales spent $2.27M in Q4 2025.", "more than one department"),
        ("In July 2023, Marketing spent $1.2M.", "outside the loaded data"),
        ("Marketing spend rose 5.0% year-over-year in FY2024.", "not in data"),
    ],
)
def test_uncheckable_claims_fail_closed(full_engine, text, reason_fragment):
    report = verify_text(full_engine, text)
    assert report.status == "rejected"
    assert all(c.verdict == Verdict.UNVERIFIABLE for c in report.claims)
    assert any(reason_fragment in c.reason for c in report.claims)


def test_sentences_without_claims_pass_and_report_lists_suppressed(full_engine):
    text = (
        "Suggested next step: review commitments with the budget owner. "
        "In July 2025, Operations spent $1.00."
    )
    report = verify_text(full_engine, text)
    assert report.status == "partially_verified"
    assert report.verified_text.startswith("Suggested next step")
    assert [s.index for s in report.suppressed] == [1]
    assert report.counts() == {"supported": 0, "contradicted": 1, "unverifiable": 0}
