"""Rule-based extraction of factual claims from narrative text.

The extractor is deliberately independent of whatever produced the text: it
reads only the words. Every claim it finds is anchored to the department,
category and period named in the same sentence. Any number it cannot account
for becomes an `unparsed_number` claim, which the checker marks unverifiable,
so free-form numbers can never slip through unchecked (fail closed).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from fuse.verification.models import Claim
from fuse.verification.parsing import (
    MONEY_RE,
    NUMBER_RE,
    PCT_RE,
    PeriodMatch,
    Vocabulary,
    find_periods,
    parse_money,
    parse_pct,
)

Direction = Literal["over", "under", "up", "down"]
Basis = Literal["mom", "yoy"]
Measure = Literal["variance", "overspend", "spend"]

_MONEY = MONEY_RE.pattern.replace("(?P<num>", "(?P<{p}num>").replace(
    "(?P<suffix>", "(?P<{p}suffix>"
)
_PCT = PCT_RE.pattern.replace("(?P<num>", "(?P<{p}num>")


def _money(prefix: str) -> str:
    return "(?P<" + prefix + ">" + _MONEY.replace("{p}", prefix + "_") + ")"


def _pct(prefix: str) -> str:
    return "(?P<" + prefix + ">" + _PCT.replace("{p}", prefix + "_") + ")"


_DIR = r"(?P<dir>over|under|above|below)"
_BUDGET_WORD = r"(?:its\s+|the\s+)?(?:budget|plan)"

VARIANCE_RES = [
    re.compile(
        rf"\b{_DIR}\s+{_BUDGET_WORD}(?:\s+by\s+{_money('m')}(?:\s*\(\s*{_pct('p')}\s*\))?"
        rf"|\s+by\s+{_pct('p2')})?",
        re.I,
    ),
    re.compile(rf"{_money('m')}\s*(?:\(\s*{_pct('p')}\s*\)\s*)?{_DIR}\s+{_BUDGET_WORD}", re.I),
    re.compile(rf"{_pct('p')}\s+{_DIR}\s+{_BUDGET_WORD}", re.I),
]
ACTUAL_RE = re.compile(
    r"\b(?:spent|spend(?:ing)?\s+(?:was|of|totaled|totalled|reached|came\s+to)"
    rf"|actual(?:\s+spend)?\s+(?:of|was|totaled|totalled))\s+{_money('m')}",
    re.I,
)
BUDGET_RE = re.compile(rf"\b(?:budget(?:ed)?|plan(?:ned)?)\s+(?:of\s+|was\s+)?{_money('m')}", re.I)
TREND_RE = re.compile(
    r"\b(?P<verb>increased|rose|grew|climbed|jumped|was\s+up|decreased|fell|declined|dropped"
    rf"|was\s+down)\s+(?:by\s+)?(?:{_pct('p')}\s+)?"
    r"(?P<basis>month[- ]over[- ]month|year[- ]over[- ]year|MoM|YoY)",
    re.I,
)
_COUNT_WORDS = {
    "no": 0, "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}  # fmt: skip
ANOMALY_RE = re.compile(
    rf"\b(?P<count>\d+|{'|'.join(_COUNT_WORDS)})\s+(?:anomalous|flagged|unusual|outlier)"
    r"\s+transactions?\b",
    re.I,
)
RANKING_RE = re.compile(
    r"\b(?:the\s+)?(?P<rank>largest|biggest|highest)\s+(?P<what>budget\s+variance|variance"
    r"|overspend|spend)\s+of\s+(?:any|all)\s+(?:the\s+)?departments?",
    re.I,
)
CAUSE_RE = re.compile(
    r"\b(?:(?:driven|caused|explained)\s+(?:\w+\s+)?by|due\s+to|because\s+of|as\s+a\s+result\s+of"
    r"|owing\s+to|attributable\s+to|on\s+the\s+back\s+of)\s+(?P<cause>[^.;,]+)",
    re.I,
)
UP_VERBS = ("increased", "rose", "grew", "climbed", "jumped", "was up")

SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9$])")


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE_SPLIT.split(text.strip()) if s.strip()]


@dataclass
class _Context:
    index: int
    sentence: str
    department: str | None
    departments: list[str]
    category: str | None
    period: PeriodMatch | None
    n_periods: int


def _overlaps(span: tuple[int, int], spans: list[tuple[int, int]]) -> bool:
    return any(span[0] < e and s < span[1] for s, e in spans)


def _base(ctx: _Context, kind: str, span: str) -> dict:
    return {
        "kind": kind,
        "span": span,
        "sentence_index": ctx.index,
        "department": ctx.department,
        "category": ctx.category,
        "start": ctx.period.start if ctx.period else None,
        "end": ctx.period.end if ctx.period else None,
    }


def extract_claims(text: str, vocab: Vocabulary) -> list[tuple[str, list[Claim]]]:
    """Split text into sentences and return each sentence with its claims."""
    return [(s, extract_sentence(i, s, vocab)) for i, s in enumerate(split_sentences(text))]


def extract_sentence(index: int, sentence: str, vocab: Vocabulary) -> list[Claim]:
    claims: list[Claim] = []
    consumed: list[tuple[int, int]] = []

    cause_m = CAUSE_RE.search(sentence)
    cause_span = (cause_m.start(), cause_m.end()) if cause_m else None
    depts = vocab.departments_in(sentence)
    cats = [
        c
        for c in vocab.categories_in(sentence)
        if not (cause_span and _overlaps(c[1], [cause_span]))
    ]
    periods = find_periods(sentence)
    distinct_depts = list(dict.fromkeys(d for d, _ in depts))
    distinct_cats = list(dict.fromkeys(c for c, _ in cats))
    ctx = _Context(
        index=index,
        sentence=sentence,
        department=distinct_depts[0] if len(distinct_depts) == 1 else None,
        departments=distinct_depts,
        category=distinct_cats[0] if len(distinct_cats) == 1 else None,
        period=periods[-1] if periods else None,
        n_periods=len({(p.start, p.end) for p in periods}),
    )
    consumed += [p.span for p in periods]

    for regex in VARIANCE_RES:
        for m in regex.finditer(sentence):
            if _overlaps(m.span(), consumed):
                continue
            consumed.append(m.span())
            direction: Direction = (
                "over" if m.group("dir").lower() in ("over", "above") else "under"
            )
            groups = m.groupdict()
            if groups.get("m"):
                value, half = parse_money(_sub(m, "m"))
                claims.append(
                    Claim(
                        **_base(ctx, "variance", m.group(0)),
                        value=value, tolerance=half, unit="usd", direction=direction,
                    )
                )  # fmt: skip
            for key in ("p", "p2"):
                if groups.get(key):
                    value, half = parse_pct(_sub(m, key))
                    claims.append(
                        Claim(
                            **_base(ctx, "variance", m.group(0)),
                            value=value, tolerance=half, unit="pct", direction=direction,
                        )
                    )  # fmt: skip
            if not groups.get("m") and not groups.get("p") and not groups.get("p2"):
                claims.append(Claim(**_base(ctx, "variance", m.group(0)), direction=direction))

    for kind, regex in (("actual", ACTUAL_RE), ("budget", BUDGET_RE)):
        for m in regex.finditer(sentence):
            if _overlaps(m.span(), consumed):
                continue
            consumed.append(m.span())
            value, half = parse_money(_sub(m, "m"))
            claims.append(
                Claim(**_base(ctx, kind, m.group(0)), value=value, tolerance=half, unit="usd")
            )

    for m in TREND_RE.finditer(sentence):
        if _overlaps(m.span(), consumed):
            continue
        consumed.append(m.span())
        verb = re.sub(r"\s+", " ", m.group("verb").lower())
        basis_raw = m.group("basis").lower()
        basis: Basis = "mom" if basis_raw.startswith(("month", "mom")) else "yoy"
        pct, pct_half = parse_pct(_sub(m, "p")) if m.group("p") else (None, None)
        claims.append(
            Claim(
                **_base(ctx, "trend", m.group(0)),
                value=pct, tolerance=pct_half, unit="pct" if pct is not None else None,
                direction="up" if verb in UP_VERBS else "down", basis=basis,
            )
        )  # fmt: skip

    for m in ANOMALY_RE.finditer(sentence):
        if _overlaps(m.span(), consumed):
            continue
        consumed.append(m.span())
        raw = m.group("count").lower()
        count = float(_COUNT_WORDS[raw]) if raw in _COUNT_WORDS else float(raw)
        claims.append(Claim(**_base(ctx, "anomaly_count", m.group(0)), value=count, unit="count"))

    for m in RANKING_RE.finditer(sentence):
        consumed.append(m.span())
        what = m.group("what").lower()
        measure: Measure = (
            "spend" if what == "spend" else "overspend" if what == "overspend" else "variance"
        )
        base = _base(ctx, "ranking", m.group(0))
        base["department"] = distinct_depts[0] if distinct_depts else None
        claims.append(Claim(**base, measure=measure))

    if cause_m:
        consumed.append(cause_span or cause_m.span())
        claims.append(
            Claim(**_base(ctx, "driver", cause_m.group(0)), cause=cause_m.group("cause").strip())
        )

    for m in NUMBER_RE.finditer(sentence):
        if not _overlaps(m.span(), consumed):
            claims.append(Claim(**_base(ctx, "unparsed_number", m.group(0))))

    _flag_ambiguity(ctx, claims)
    return claims


def _sub(m: re.Match[str], prefix: str) -> re.Match[str]:
    """Re-match a named money/percent group so parse_money/parse_pct can read it."""
    text = m.group(prefix)
    inner = MONEY_RE.match(text) if text.lstrip().startswith("$") else PCT_RE.match(text)
    assert inner is not None, text
    return inner


def _flag_ambiguity(ctx: _Context, claims: list[Claim]) -> None:
    """Claims about two departments or two periods at once are not checkable here."""
    for claim in claims:
        if claim.kind == "ranking":
            continue
        if len(ctx.departments) > 1:
            claim.department = "__ambiguous__"
        if ctx.n_periods > 1:
            claim.start = claim.end = "__ambiguous__"
