"""
FUSE AI insight layer.

Turns each department/month variance record into a plain-English commentary
string. Two backends:

  - rule_based (default, always available): deterministic template filling.
    No network call, no API key, zero external dependencies -- this is what
    runs when FUSE is demoed with nothing configured.
  - openai (optional): if the OPENAI_API_KEY environment variable is present
    at runtime, route the same records through a real OpenAI chat completion
    for richer, less template-y prose. If the key is absent, this path is
    skipped silently -- it never blocks the pipeline and the key is never
    hardcoded, logged, or printed.

Every commentary string produced by EITHER backend is then run through the
same verification framework (verification/verify_claims.py) -- the whole
point of FUSE is that it does not matter whether the prose came from a
template or a live LLM call, every number it states gets checked against the
ground-truth analysis results before being trusted.

Output: data/insights.json -- a list of
  {department, month, commentary, source: "rule_based" | "openai"}
"""

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS_PATH = ROOT / "data" / "analysis_results.json"
INSIGHTS_PATH = ROOT / "data" / "insights.json"

MONTH_NAMES = [
    "", "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def _largest_category_driver(cat_records, department, month):
    """Among this department/month's categories, find the one with the
    largest absolute dollar variance -- used as the commentary's named
    'largest contributing category' claim, which verification will later
    re-derive independently from the same cat_records."""
    cells = [r for r in cat_records if r["department"] == department and r["month"] == month]
    if not cells:
        return None
    return max(cells, key=lambda r: abs(r["variance_dollars"]))


def rule_based_commentary(dept_month_record, cat_records):
    dept = dept_month_record["department"]
    month = dept_month_record["month"]
    variance_dollars = dept_month_record["variance_dollars"]
    variance_pct = dept_month_record["variance_pct"]
    month_name = MONTH_NAMES[month]

    direction = "exceeded" if variance_dollars > 0 else "came in under"
    favorability = "unfavorable" if variance_dollars > 0 else "favorable"

    driver = _largest_category_driver(cat_records, dept, month)
    driver_clause = ""
    if driver is not None:
        driver_clause = f" The largest contributing category was {driver['category']}."

    sentence = (
        f"In {month_name}, {dept} expenses {direction} budget by "
        f"${abs(variance_dollars):,.2f}, a {abs(variance_pct):.1f}% {favorability} variance."
        f"{driver_clause}"
    )
    return sentence


def openai_commentary(dept_month_record, cat_records, client, model="gpt-4o-mini"):
    dept = dept_month_record["department"]
    month = dept_month_record["month"]
    month_name = MONTH_NAMES[month]
    driver = _largest_category_driver(cat_records, dept, month)
    driver_name = driver["category"] if driver else "none identified"

    prompt = (
        "You are a finance analyst writing a one-sentence variance commentary "
        "for an internal report. Use ONLY the facts given below; do not invent "
        "numbers. State the department, month, dollar variance, percent "
        "variance, direction (over/under budget), and the largest contributing "
        "category.\n\n"
        f"Department: {dept}\n"
        f"Month: {month_name}\n"
        f"Budget: ${dept_month_record['budget_amount']:,.2f}\n"
        f"Actual: ${dept_month_record['actual_amount']:,.2f}\n"
        f"Variance: ${dept_month_record['variance_dollars']:,.2f} "
        f"({dept_month_record['variance_pct']:.1f}%)\n"
        f"Largest contributing category: {driver_name}\n"
    )
    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3,
        max_tokens=120,
    )
    return resp.choices[0].message.content.strip()


def main():
    with open(RESULTS_PATH) as f:
        results = json.load(f)

    dept_month_records = results["variance"]["by_department_month"]
    cat_records = results["variance"]["by_department_category_month"]

    api_key = os.environ.get("OPENAI_API_KEY")
    client = None
    source = "rule_based"
    if api_key:
        try:
            from openai import OpenAI  # imported lazily; package may not be installed

            client = OpenAI(api_key=api_key)
            source = "openai"
        except Exception:
            # Any failure to construct the client (missing package, bad key
            # format, etc.) falls back to rule-based silently -- insight
            # generation must never block the pipeline.
            client = None
            source = "rule_based"

    insights = []
    for rec in dept_month_records:
        if client is not None:
            try:
                commentary = openai_commentary(rec, cat_records, client)
                used_source = "openai"
            except Exception:
                commentary = rule_based_commentary(rec, cat_records)
                used_source = "rule_based"
        else:
            commentary = rule_based_commentary(rec, cat_records)
            used_source = "rule_based"

        insights.append(
            {
                "department": rec["department"],
                "month": rec["month"],
                "variance_dollars": rec["variance_dollars"],
                "variance_pct": rec["variance_pct"],
                "commentary": commentary,
                "source": used_source,
            }
        )

    INSIGHTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(INSIGHTS_PATH, "w") as f:
        json.dump(insights, f, indent=2)

    n_openai = sum(1 for i in insights if i["source"] == "openai")
    print(f"Wrote {INSIGHTS_PATH}")
    print(f"  {len(insights)} insights generated ({n_openai} via OpenAI, {len(insights)-n_openai} rule-based)")


if __name__ == "__main__":
    main()
