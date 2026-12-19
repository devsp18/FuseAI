"""
Self-test for the verification framework.

Proves the checker actually catches errors rather than rubber-stamping
everything, by constructing deliberately wrong/hallucinated commentary and
asserting it gets flagged UNVERIFIED against real ground truth. Also checks
that a correct, unmodified commentary (produced by the real pipeline)
verifies cleanly, so we know the framework isn't just flagging everything.

Run directly: `python3 -I verification/test_verification.py`
Exits non-zero and prints a failure summary if any assertion fails.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_claims import (  # noqa: E402
    DOLLAR_RE,
    extract_claims,
    ground_truth_for,
    verify_claim_set,
    RESULTS_PATH,
    INSIGHTS_PATH,
)


def load_real_case():
    with open(RESULTS_PATH) as f:
        results = json.load(f)
    with open(INSIGHTS_PATH) as f:
        insights = json.load(f)
    cat_records = results["variance"]["by_department_category_month"]
    dept_month_lookup = {
        (r["department"], r["month"]): r for r in results["variance"]["by_department_month"]
    }
    insight = insights[0]
    truth = ground_truth_for(insight["department"], insight["month"], cat_records, dept_month_lookup)
    return insight, truth


def test_correct_commentary_verifies():
    insight, truth = load_real_case()
    claims = extract_claims(insight["commentary"])
    _, overall = verify_claim_set(claims, truth)
    assert overall, (
        f"Expected the real, unmodified commentary to verify cleanly, but it did not.\n"
        f"Commentary: {insight['commentary']}\nTruth: {truth}"
    )
    print("PASS: correct commentary verifies cleanly")


def test_hallucinated_dollar_amount_is_flagged():
    insight, truth = load_real_case()
    real_match = DOLLAR_RE.search(insight["commentary"])
    assert real_match, "Fixture commentary unexpectedly has no dollar figure to corrupt"

    # Inflate the real dollar figure by a large, unmistakable amount --
    # simulating a hallucinated/wrong AI claim.
    corrupted = insight["commentary"].replace(
        real_match.group(0), f"${abs(truth['variance_dollars']) + 999999:,.2f}"
    )
    claims = extract_claims(corrupted)
    verdicts, overall = verify_claim_set(claims, truth)

    assert not overall, "Expected a wildly wrong dollar claim to be flagged UNVERIFIED, but it was accepted"
    assert verdicts["dollar_amount"]["status"] == "UNVERIFIED"
    print("PASS: hallucinated dollar amount is correctly flagged UNVERIFIED")


def test_wrong_direction_is_flagged():
    insight, truth = load_real_case()
    flipped_direction = "exceeded" if truth["direction"] == "came in under" else "came in under"
    fake_commentary = (
        f"In some month, {insight['department']} expenses {flipped_direction} budget by "
        f"${abs(truth['variance_dollars']):,.2f}, a {abs(truth['variance_pct']):.1f}% variance. "
        f"The largest contributing category was {truth['driver_category']}."
    )
    claims = extract_claims(fake_commentary)
    verdicts, overall = verify_claim_set(claims, truth)
    assert not overall
    assert verdicts["direction"]["status"] == "UNVERIFIED"
    print("PASS: wrong direction claim is correctly flagged UNVERIFIED")


def test_wrong_driver_category_is_flagged():
    insight, truth = load_real_case()
    fake_driver = "Totally Fabricated Category"
    assert fake_driver != truth["driver_category"]
    fake_commentary = (
        f"In some month, {insight['department']} expenses {truth['direction']} budget by "
        f"${abs(truth['variance_dollars']):,.2f}, a {abs(truth['variance_pct']):.1f}% variance. "
        f"The largest contributing category was {fake_driver}."
    )
    claims = extract_claims(fake_commentary)
    verdicts, overall = verify_claim_set(claims, truth)
    assert not overall
    assert verdicts["driver_category"]["status"] == "UNVERIFIED"
    print("PASS: fabricated driver category is correctly flagged UNVERIFIED")


def test_unparseable_claim_is_unverified_not_skipped():
    insight, truth = load_real_case()
    claims = extract_claims("This sentence contains no extractable financial claims at all.")
    verdicts, overall = verify_claim_set(claims, truth)
    assert not overall
    assert all(v["status"] == "UNVERIFIED" for v in verdicts.values())
    print("PASS: commentary with no parseable claims is marked UNVERIFIED across the board, not skipped")


def main():
    tests = [
        test_correct_commentary_verifies,
        test_hallucinated_dollar_amount_is_flagged,
        test_wrong_direction_is_flagged,
        test_wrong_driver_category_is_flagged,
        test_unparseable_claim_is_unverified_not_skipped,
    ]
    failures = 0
    for t in tests:
        try:
            t()
        except AssertionError as e:
            failures += 1
            print(f"FAIL: {t.__name__}: {e}")
    print(f"\n{len(tests) - failures}/{len(tests)} verification self-tests passed")
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
