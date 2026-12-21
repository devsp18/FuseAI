"""Lexical helpers: money/percent parsing, period expressions, entity vocabulary."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass

from sqlalchemy import Engine

from fuse.scope import query_df

MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
MONTHS.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})

_MONTH_NAMES = "|".join(sorted((m for m in MONTHS), key=len, reverse=True))
PERIOD_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "range",
        re.compile(
            rf"\b(?:from\s+)?(?P<m>{_MONTH_NAMES})\.?\s+(?P<y>20\d\d)\s+(?:to|through|until)\s+"
            rf"(?P<m2>{_MONTH_NAMES})\.?\s+(?P<y2>20\d\d)\b",
            re.I,
        ),
    ),
    ("month", re.compile(rf"\b(?P<m>{_MONTH_NAMES})\.?\s+(?P<y>20\d\d)\b", re.I)),
    ("iso", re.compile(r"\b(?P<y>20\d\d)-(?P<m>0[1-9]|1[0-2])\b")),
    ("quarter", re.compile(r"\bQ(?P<q>[1-4])\s*(?:FY)?\s*(?P<y>20\d\d)\b", re.I)),
    ("year", re.compile(r"\b(?:FY\s?|fiscal\s+(?:year\s+)?)?(?P<y>20\d\d)\b", re.I)),
]

MONEY_RE = re.compile(
    r"\$\s?(?P<num>\d[\d,]*(?:\.\d+)?)\s?(?P<suffix>[KMB]\b|thousand\b|million\b|billion\b)?",
    re.I,
)
PCT_RE = re.compile(r"(?P<num>\d+(?:\.\d+)?)\s?(?:%|percent\b)", re.I)
NUMBER_RE = re.compile(r"\$?\d[\d,]*(?:\.\d+)?")

_SUFFIX = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}


def _decimals(num: str) -> int:
    return len(num.split(".")[1]) if "." in num else 0


def parse_money(match: re.Match[str]) -> tuple[float, float]:
    """Value and the half-unit of the last displayed digit (the rounding tolerance)."""
    num = match.group("num")
    mult = _SUFFIX.get((match.group("suffix") or "").lower(), 1.0)
    value = float(num.replace(",", "")) * mult
    half_unit = 0.5 * 10 ** (-_decimals(num)) * mult
    return value, half_unit


def parse_pct(match: re.Match[str]) -> tuple[float, float]:
    num = match.group("num")
    return float(num) / 100.0, 0.5 * 10 ** (-_decimals(num)) / 100.0


@dataclass(frozen=True)
class PeriodMatch:
    start: str
    end: str
    span: tuple[int, int]
    granularity: str


def find_periods(sentence: str) -> list[PeriodMatch]:
    """All period expressions in a sentence, most specific first, without overlaps."""
    found: list[PeriodMatch] = []
    taken: list[tuple[int, int]] = []
    for kind, pattern in PERIOD_PATTERNS:
        for m in pattern.finditer(sentence):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            year = int(m.group("y"))
            if kind == "range":
                start = f"{year}-{MONTHS[m.group('m').lower()]:02d}"
                end = f"{int(m.group('y2'))}-{MONTHS[m.group('m2').lower()]:02d}"
                if start > end:
                    continue
            elif kind in ("month", "iso"):
                month = MONTHS[m.group("m").lower()] if kind == "month" else int(m.group("m"))
                start = end = f"{year}-{month:02d}"
            elif kind == "quarter":
                q = int(m.group("q"))
                start, end = f"{year}-{3 * q - 2:02d}", f"{year}-{3 * q:02d}"
            else:
                start, end = f"{year}-01", f"{year}-12"
            found.append(PeriodMatch(start, end, (m.start(), m.end()), kind))
            taken.append((m.start(), m.end()))
    return sorted(found, key=lambda p: p.span[0])


def _month_label(period: str) -> str:
    return f"{calendar.month_name[int(period[5:])]} {period[:4]}"


def format_period(start: str, end: str) -> str:
    """Human label that find_periods() parses back to exactly (start, end)."""
    if start == end:
        return _month_label(start)
    same_year = start[:4] == end[:4]
    m0, m1 = int(start[5:]), int(end[5:])
    if same_year and m0 == 1 and m1 == 12:
        return f"FY{start[:4]}"
    if same_year and m0 % 3 == 1 and m1 == m0 + 2:
        return f"Q{(m0 + 2) // 3} {start[:4]}"
    return f"{_month_label(start)} through {_month_label(end)}"


@dataclass(frozen=True)
class Vocabulary:
    """Department and category names as they exist in the database."""

    departments: tuple[str, ...]
    categories: tuple[str, ...]

    @classmethod
    def from_db(cls, engine: Engine) -> Vocabulary:
        depts = query_df(engine, "SELECT name FROM departments ORDER BY name")["name"]
        cats = query_df(engine, "SELECT name FROM categories ORDER BY name")["name"]
        return cls(tuple(str(d) for d in depts), tuple(str(c) for c in cats))

    def find(self, text: str, names: tuple[str, ...]) -> list[tuple[str, tuple[int, int]]]:
        """Non-overlapping, longest-first, case-insensitive whole-word matches."""
        hits: list[tuple[str, tuple[int, int]]] = []
        for name in sorted(names, key=len, reverse=True):
            for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I):
                if not any(m.start() < e and s < m.end() for _, (s, e) in hits):
                    hits.append((name, (m.start(), m.end())))
        return sorted(hits, key=lambda h: h[1][0])

    def departments_in(self, text: str) -> list[tuple[str, tuple[int, int]]]:
        return self.find(text, self.departments)

    def categories_in(self, text: str) -> list[tuple[str, tuple[int, int]]]:
        return self.find(text, self.categories)
