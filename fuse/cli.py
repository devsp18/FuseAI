"""Command-line interface: `fuse build | kpis | insights | ask | eval`."""

from __future__ import annotations

import argparse
import sys

from fuse.agent import FinanceAgent
from fuse.datagen.spec import DEFAULT_SEED
from fuse.db import get_engine
from fuse.kpi import compute_kpis
from fuse.pipeline import build
from fuse.scope import Scope
from fuse.verification.evaluation import format_summary, run_evaluation


def _fmt(value: float | None, unit: str) -> str:
    if value is None:
        return "n/a"
    if unit == "usd":
        return f"${value:,.0f}"
    if unit == "pct":
        return f"{value * 100:.2f}%"
    return f"{value:,.0f}"


def _scope(args: argparse.Namespace) -> Scope:
    return Scope(start=args.start, end=args.end, departments=tuple(args.dept or ()))


def _add_scope_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--start", default="2025-01", help="first month, YYYY-MM (default 2025-01)")
    p.add_argument("--end", default="2025-12", help="last month, YYYY-MM (default 2025-12)")
    p.add_argument("--dept", action="append", help="department filter (repeatable)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fuse", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="generate synthetic data, load it and run analysis")
    p_build.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p_build.add_argument("--scale", type=float, default=1.0, help="transaction-count scale")

    for name, help_text in (("kpis", "print the 15 KPIs"), ("insights", "print verified insights")):
        _add_scope_args(sub.add_parser(name, help=help_text))
    p_ask = sub.add_parser("ask", help="ask a question; the answer is verified before printing")
    p_ask.add_argument("question")
    _add_scope_args(p_ask)
    sub.add_parser("eval", help="run the verification evaluation (injected false claims)")

    args = parser.parse_args(argv)
    engine = get_engine()

    if args.command == "build":
        report = build(engine, seed=args.seed, scale=args.scale)
        print(f"Loaded {engine.url.render_as_string(hide_password=True)} (seed {report.seed})")
        for table, n in report.rows.items():
            print(f"  {table:<22} {n:>8,}")
        print(f"  reconciliation exceptions {report.reconciliation_exceptions:>4,}")
        print(f"  anomalies flagged         {report.anomalies_flagged:>4,}")
        return 0

    if args.command == "kpis":
        for k in compute_kpis(engine, _scope(args)):
            detail = f"  ({k.detail})" if k.detail else ""
            print(f"{k.name:<30} {_fmt(k.value, k.unit):>16}{detail}")
        return 0

    if args.command == "insights":
        for insight in FinanceAgent(engine).insights(_scope(args)):
            print(f"## {insight.title}  [{insight.report.status}]")
            print(insight.report.verified_text or "(all sentences suppressed)")
            for s in insight.report.suppressed:
                reasons = "; ".join(c.reason for c in s.claims if c.verdict.value != "supported")
                print(f"  SUPPRESSED: {s.text}\n    reason: {reasons}")
            print()
        return 0

    if args.command == "ask":
        answer = FinanceAgent(engine).answer(args.question, _scope(args))
        if answer.report.status == "verified":
            print(answer.draft)
            return 0
        print("The answer could not be verified against the data and was withheld.")
        for c in answer.report.claims:
            print(f"  {c.claim.kind}: {c.verdict.value} - {c.reason}")
        return 1

    if args.command == "eval":
        summary = run_evaluation(engine)
        print(format_summary(summary))
        ok = summary.false_caught == summary.false_total and summary.true_wrongly_flagged == 0
        return 0 if ok else 1

    return 2  # pragma: no cover


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
