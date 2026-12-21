# Verification framework: evaluation results

**Result: 4/4 deliberately injected false claims caught. 0/10 true claims wrongly flagged.**

- Fixture: [`tests/fixtures/verification_eval.json`](../../tests/fixtures/verification_eval.json)
- Test: [`tests/test_verification_eval.py`](../../tests/test_verification_eval.py) (marked `eval`; runs in CI on every push)
- Ground truth: the default synthetic dataset (seed 20240101), queried with plain SQL by `fuse/verification/facts.py`
- Model: `FakeLLMProvider` only. No paid or external API is called.
- Recorded on 2026-12-20, Python 3.11, SQLite. The same suite passes against PostgreSQL 16 in CI.

Reproduce:

```bash
pip install -e ".[dev]"
pytest -m eval -v        # builds its own temporary database
# or, against data/fuse.db:
fuse build && fuse eval
```

## The 4 injected false claims

Each is wrong in exactly one way, matching the four failure types an LLM writing financial commentary is most likely to produce.

| ID | Type | Claim | What is actually true | Expected verdict |
|---|---|---|---|---|
| F1 | Wrong total | In July 2025, Operations spent $851,464.50. | Operations spent $761,464.50 (claim is $90,000, or 11.8%, too high) | actual: contradicted |
| F2 | Swapped department | In July 2025, Marketing was over budget by $190,564.50 (33.4%). | Those are Operations' figures. Marketing was over budget by $42,178.46 (7.96%) | variance: contradicted |
| F3 | Fabricated trend | Marketing spend rose 18.0% month-over-month in December 2025. | Marketing spend fell 11.2% from November to December 2025 | trend: contradicted |
| F4 | Unsupported causal claim | Marketing's variance in November 2025 was driven by an unplanned hiring push. | Nothing in the ledger or budget records hiring. The data attributes the variance to Paid Media | driver: unverifiable |

F4 is a different kind of error. Its number-free sentence cannot be shown false from the ledger, but the ledger cannot support it either. The framework withholds any cause that is not derivable from the data instead of letting a plausible story through.

## The 10 true claims tested alongside

They cover every claim type the checker handles, so the run also measures wrongful flags:

| ID | Claim | Claim types exercised |
|---|---|---|
| T1 | In July 2025, Operations spent $761,464.50 against a budget of $570,900.00, over budget by $190,564.50 (33.4%). | actual, budget, variance ($ and %) |
| T2 | Marketing's variance in November 2025 was driven by Paid Media. | driver (causal) |
| T3 | Operations spend rose 29.0% month-over-month in July 2025. | trend (MoM) |
| T4 | In FY2025, Operations had 17 anomalous transactions. | anomaly count, fiscal-year period |
| T5 | In Q4 2025, Marketing spent $2.27M. | actual with abbreviated rounding, quarter period |
| T6 | Operations had the largest budget variance of any department in July 2025. | ranking |
| T7 | Marketing spend rose 12.6% year-over-year in FY2025. | trend (YoY) |
| T8 | In Q2 2025, Sales Travel & Entertainment spend was under budget by $61,892.40 (29.3%). | category-level variance, under budget |
| T9 | Engineering had a budget of $12,210,000.00 in FY2025. | budget |
| T10 | Sales was over budget in March 2025. | variance direction only |

## End-to-end check

`test_end_to_end_agent_suppresses_exactly_the_injected_false_claims` runs the real agent for FY2025 with a `FakeLLMProvider` that slips F1 to F4 into its first paragraph, simulating a model that hallucinates mid-draft. The verified output withholds exactly those 4 sentences, keeps every template sentence in that paragraph, and marks the paragraph `partially_verified`. Every other paragraph is `verified`. The dashboard's Insights tab has a toggle that does the same thing live.

## `fuse eval` output

```
False claims caught:        4/4
True claims wrongly flagged: 0/10

id   label  result    verdicts                           text
F1   false  flagged   actual=contradicted                In July 2025, Operations spent $851,464.50.
                     -> actual for Operations, July 2025 is $761,464.50, text says $851,464.50
F2   false  flagged   variance=contradicted, variance=contradicted In July 2025, Marketing was over budget by $190,564.50 (33.4%).
                     -> Marketing, July 2025 variance is $42,178.46, text says $190,564.50
                     -> Marketing, July 2025 variance is 7.96% of budget, text says 33.40%
F3   false  flagged   trend=contradicted                 Marketing spend rose 18.0% month-over-month in December 2025.
                     -> Marketing, December 2025 spend went down month-over-month, text says up
F4   false  flagged   driver=unverifiable                Marketing's variance in November 2025 was driven by an unplanned hiring push.
                     -> cause 'an unplanned hiring push' cannot be derived from the transaction or budget data
T1   true   passed    variance=supported, variance=supported, actual=supported, budget=supported In July 2025, Operations spent $761,464.50 against a budget of $570,900.00, over budget by $190,564.50 (33.4%).
T2   true   passed    driver=supported                   Marketing's variance in November 2025 was driven by Paid Media.
T3   true   passed    trend=supported                    Operations spend rose 29.0% month-over-month in July 2025.
T4   true   passed    anomaly_count=supported            In FY2025, Operations had 17 anomalous transactions.
T5   true   passed    actual=supported                   In Q4 2025, Marketing spent $2.27M.
T6   true   passed    ranking=supported                  Operations had the largest budget variance of any department in July 2025.
T7   true   passed    trend=supported                    Marketing spend rose 12.6% year-over-year in FY2025.
T8   true   passed    variance=supported, variance=supported In Q2 2025, Sales Travel & Entertainment spend was under budget by $61,892.40 (29.3%).
T9   true   passed    budget=supported                   Engineering had a budget of $12,210,000.00 in FY2025.
T10  true   passed    variance=supported                 Sales was over budget in March 2025.
```

## `pytest -m eval -v` output

```
tests/test_verification_eval.py::test_fixture_has_exactly_four_false_claims_of_the_required_types PASSED
tests/test_verification_eval.py::test_all_four_false_claims_are_caught_and_no_true_claim_is_flagged PASSED
tests/test_verification_eval.py::test_each_false_claim_is_caught_for_the_right_reason[F1] PASSED
tests/test_verification_eval.py::test_each_false_claim_is_caught_for_the_right_reason[F2] PASSED
tests/test_verification_eval.py::test_each_false_claim_is_caught_for_the_right_reason[F3] PASSED
tests/test_verification_eval.py::test_each_false_claim_is_caught_for_the_right_reason[F4] PASSED
tests/test_verification_eval.py::test_each_true_claim_is_fully_supported[T1] PASSED
tests/test_verification_eval.py::test_each_true_claim_is_fully_supported[T2] PASSED
tests/test_verification_eval.py::test_each_true_claim_is_fully_supported[T3] PASSED
tests/test_verification_eval.py::test_each_true_claim_is_fully_supported[T4] PASSED
tests/test_verification_eval.py::test_each_true_claim_is_fully_supported[T5] PASSED
tests/test_verification_eval.py::test_each_true_claim_is_fully_supported[T6] PASSED
tests/test_verification_eval.py::test_each_true_claim_is_fully_supported[T7] PASSED
tests/test_verification_eval.py::test_each_true_claim_is_fully_supported[T8] PASSED
tests/test_verification_eval.py::test_each_true_claim_is_fully_supported[T9] PASSED
tests/test_verification_eval.py::test_each_true_claim_is_fully_supported[T10] PASSED
tests/test_verification_eval.py::test_end_to_end_agent_suppresses_exactly_the_injected_false_claims PASSED
====================== 17 passed, 89 deselected in 2.68s =======================
```

## What this does and does not show

- It shows that each of the four failure types is caught for the right reason, and that correct claims in all supported shapes pass.
- It is a small, hand-built set. It is not an accuracy estimate for a real LLM's output. A real model that phrases things outside the supported patterns would have those sentences withheld as unverifiable (fail closed), so in practice the risk is over-suppression rather than false claims getting through.
