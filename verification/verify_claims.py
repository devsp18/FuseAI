"""
FUSE verification framework.

This is the piece of FUSE that directly answers Stripe's stated requirement
of "verifying the accuracy of AI-generated outputs." It does not trust a
single number that an LLM (or the rule-based template engine) writes into a
commentary string. Instead it:

  1. Parses each commentary string with regexes to extract its factual
     claims: a dollar variance, a percent variance, a direction
     (over/under budget), and a named "largest contributing category".
  2. Independently re-derives the correct value for each claim from
     data/analysis_results.json (the ground truth produced entirely by the
     SQL/analysis layer, with no LLM involved).
  3. Compares extracted vs. ground truth within a documented tolerance and
     labels each claim VERIFIED or UNVERIFIED.
  4. Aggregates a pass rate and writes data/verification_results.json for
     the dashboard.

Tolerances (documented so they can be defended in an interview):
  - Dollar variance: within $1.00 OR within 0.5% of the ground-truth
    magnitude, whichever is larger (handles both small and large variances
    without an unreasonably tight absolute tolerance on big numbers).
  - Percent variance: within 0.2 percentage points.
  - Direction / largest-driver category: exact string/sign match required.

A claim that cannot be parsed from the commentary at all (e.g. a category
name the regex doesn't recognize) is treated as UNVERIFIED rather than
skipped -- silently ignoring unparseable claims would defeat the purpose of
the framework.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS_PATH = ROOT / "data" / "analysis_results.json"
INSIGHTS_PATH = ROOT / "data" / "insights.json"
VERIFICATION_PATH = ROOT / "data" / "verification_results.json"

DOLLAR_PCT_TOLERANCE = 0.005  # 0.5% relative tolerance on dollar claims
DOLLAR_ABS_FLOOR = 1.00       # minimum absolute tolerance in dollars
PCT_POINT_TOLERANCE = 0.2     # percentage-point tolerance on variance_pct claims

DOLLAR_RE = re.compile(r"\$([\d,]+\.\d{2})")
PCT_RE = re.compile(r"(\d+(?:\.\d+)?)%")
DIRECTION_RE = re.compile(r"\b(exceeded|came in under)\b")
DRIVER_RE = re.compile(r"largest contributing category was ([A-Za-z &]+?)\.")


def extract_claims(commentary: str):
    """Parse a commentary string into a dict of extracted claims. Any claim
    that can't be found is recorded as None (and will be marked UNVERIFIED,
    never silently dropped)."""
    dollar_match = DOLLAR_RE.search(commentary)
    pct_match = PCT_RE.search(commentary)
    direction_match = DIRECTION_RE.search(commentary)
    driver_match = DRIVER_RE.search(commentary)

    return {
        "dollar_amount": float(dollar_match.group(1).replace(",", "")) if dollar_match else None,
        "pct_amount": float(pct_match.group(1)) if pct_match else None,
        "direction": direction_match.group(1) if direction_match else None,
        "driver_category": driver_match.group(1).strip() if driver_match else None,
    }


def ground_truth_for(dept, month, cat_records, dept_month_lookup):
    rec = dept_month_lookup[(dept, month)]
    cells = [r for r in cat_records if r["department"] == dept and r["month"] == month]
    driver = max(cells, key=lambda r: abs(r["variance_dollars"])) if cells else None
    return {
        "variance_dollars": rec["variance_dollars"],
        "variance_pct": rec["variance_pct"],
        "direction": "exceeded" if rec["variance_dollars"] > 0 else "came in under",
        "driver_category": driver["category"] if driver else None,
    }


def verify_claim_set(claims, truth, tolerance_overrides=None):
    """
    Compares one commentary's extracted claims against ground truth.
    Returns a per-claim verdict dict plus an overall boolean.
    `tolerance_overrides` lets the self-test (below) tighten/loosen
    tolerances without duplicating this logic.
    """
    dollar_pct_tol = (tolerance_overrides or {}).get("dollar_pct_tolerance", DOLLAR_PCT_TOLERANCE)
    dollar_floor = (tolerance_overrides or {}).get("dollar_abs_floor", DOLLAR_ABS_FLOOR)
    pct_point_tol = (tolerance_overrides or {}).get("pct_point_tolerance", PCT_POINT_TOLERANCE)

    verdicts = {}

    # Dollar claim: compare against the absolute value of ground truth,
    # since commentary always states the unsigned magnitude.
    truth_abs_dollars = abs(truth["variance_dollars"])
    if claims["dollar_amount"] is None:
        verdicts["dollar_amount"] = {"status": "UNVERIFIED", "reason": "could not parse a dollar figure from commentary"}
    else:
        allowed = max(dollar_floor, truth_abs_dollars * dollar_pct_tol)
        diff = abs(claims["dollar_amount"] - truth_abs_dollars)
        ok = diff <= allowed
        verdicts["dollar_amount"] = {
            "status": "VERIFIED" if ok else "UNVERIFIED",
            "claimed": claims["dollar_amount"],
            "ground_truth": round(truth_abs_dollars, 2),
            "diff": round(diff, 2),
            "tolerance": round(allowed, 2),
        }

    # Percent claim.
    truth_abs_pct = abs(truth["variance_pct"])
    if claims["pct_amount"] is None:
        verdicts["pct_amount"] = {"status": "UNVERIFIED", "reason": "could not parse a percent figure from commentary"}
    else:
        diff = abs(claims["pct_amount"] - truth_abs_pct)
        ok = diff <= pct_point_tol
        verdicts["pct_amount"] = {
            "status": "VERIFIED" if ok else "UNVERIFIED",
            "claimed": claims["pct_amount"],
            "ground_truth": round(truth_abs_pct, 3),
            "diff": round(diff, 3),
            "tolerance": pct_point_tol,
        }

    # Direction claim.
    if claims["direction"] is None:
        verdicts["direction"] = {"status": "UNVERIFIED", "reason": "could not parse a direction from commentary"}
    else:
        ok = claims["direction"] == truth["direction"]
        verdicts["direction"] = {
            "status": "VERIFIED" if ok else "UNVERIFIED",
            "claimed": claims["direction"],
            "ground_truth": truth["direction"],
        }

    # Driver category claim.
    if claims["driver_category"] is None:
        verdicts["driver_category"] = {"status": "UNVERIFIED", "reason": "could not parse a driver category from commentary"}
    else:
        ok = claims["driver_category"] == truth["driver_category"]
        verdicts["driver_category"] = {
            "status": "VERIFIED" if ok else "UNVERIFIED",
            "claimed": claims["driver_category"],
            "ground_truth": truth["driver_category"],
        }

    overall = all(v["status"] == "VERIFIED" for v in verdicts.values())
    return verdicts, overall


def run_verification():
    with open(RESULTS_PATH) as f:
        results = json.load(f)
    with open(INSIGHTS_PATH) as f:
        insights = json.load(f)

    cat_records = results["variance"]["by_department_category_month"]
    dept_month_lookup = {
        (r["department"], r["month"]): r for r in results["variance"]["by_department_month"]
    }

    verified_records = []
    for insight in insights:
        dept, month = insight["department"], insight["month"]
        claims = extract_claims(insight["commentary"])
        truth = ground_truth_for(dept, month, cat_records, dept_month_lookup)
        verdicts, overall_verified = verify_claim_set(claims, truth)

        verified_records.append(
            {
                "department": dept,
                "month": month,
                "commentary": insight["commentary"],
                "source": insight["source"],
                "claims": verdicts,
                "overall_status": "VERIFIED" if overall_verified else "UNVERIFIED",
            }
        )

    n_total = len(verified_records)
    n_verified = sum(1 for r in verified_records if r["overall_status"] == "VERIFIED")
    pass_rate = round(n_verified / n_total, 4) if n_total else 0.0

    # Per-claim-type pass rates, for a more granular view in the dashboard.
    claim_types = ["dollar_amount", "pct_amount", "direction", "driver_category"]
    per_claim_pass_rate = {}
    for ct in claim_types:
        total = sum(1 for r in verified_records if ct in r["claims"])
        passed = sum(1 for r in verified_records if r["claims"][ct]["status"] == "VERIFIED")
        per_claim_pass_rate[ct] = round(passed / total, 4) if total else 0.0

    output = {
        "tolerances": {
            "dollar_pct_tolerance": DOLLAR_PCT_TOLERANCE,
            "dollar_abs_floor": DOLLAR_ABS_FLOOR,
            "pct_point_tolerance": PCT_POINT_TOLERANCE,
        },
        "records": verified_records,
        "summary": {
            "total_claims_checked": n_total,
            "verified_count": n_verified,
            "unverified_count": n_total - n_verified,
            "pass_rate": pass_rate,
            "per_claim_type_pass_rate": per_claim_pass_rate,
        },
    }

    VERIFICATION_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(VERIFICATION_PATH, "w") as f:
        json.dump(output, f, indent=2)

    return output


def main():
    output = run_verification()
    s = output["summary"]
    print(f"Wrote {VERIFICATION_PATH}")
    print(f"  claims checked: {s['total_claims_checked']}")
    print(f"  pass rate: {s['pass_rate']*100:.1f}% ({s['verified_count']} verified, {s['unverified_count']} unverified)")
    print(f"  per-claim-type pass rate: {s['per_claim_type_pass_rate']}")


if __name__ == "__main__":
    main()
