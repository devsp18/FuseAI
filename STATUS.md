# FUSE — build status

Written at the end of the build session. Honest account of what was built,
run, and verified — not a sales pitch.

## What was built and verified to work

Everything in the spec was built and actually executed in this session via
`./run_pipeline.sh`, with real output (not estimated):

- **Data generation**: `data_generation/generate_data.py` ran and produced
  `data/fuse.db` with **53,961 transaction rows** across 192 budget cells (4
  departments × 4 categories × 12 months). Fixed seed (42), reproducible.
- **Analysis pipeline**: `analysis/run_analysis.py` ran real SQL against that
  database and produced `data/analysis_results.json`: variance at 3
  aggregation levels, 3 reconciliation checks (all passing — **100%
  reconciliation pass rate** on this run), z-score anomaly detection
  (**3 of 48** department/month cells flagged at `|z| ≥ 2.0` on this run),
  and 15 distinct KPIs.
- **Insight layer**: `insights/generate_insights.py` ran with no
  `OPENAI_API_KEY` set, producing **48 rule-based commentary lines** (one
  per department/month) with zero external dependencies, as required. The
  optional OpenAI path is implemented and will activate automatically if
  the env var is set, but **was not exercised in this session** — only the
  rule-based path was actually run and verified end to end.
- **Verification framework**: `verification/verify_claims.py` ran and
  produced `data/verification_results.json` — **48/48 claims verified**
  against ground truth on this run (expected, since the rule-based
  generator is a template over the same ground truth — see README for why
  this number isn't more interesting by itself).
  `verification/test_verification.py` ran separately and **all 5 self-test
  cases passed**, including the required "feed it a hallucinated claim and
  confirm it gets flagged" case — this is the actual proof the framework
  catches errors, not the 100% pass rate above.
- **Dashboard**: `dashboard/build_dashboard_data.py` ran and bundled the
  three JSON outputs into `dashboard/data.js`. The page was rendered in a
  headless browser in this session and visually confirmed to show real
  computed data (metric strip, grouped bar chart, variance trend lines with
  anomalies highlighted, the full anomaly table, and the insight list with
  working verified/unverified filters) — not placeholder content.

## What was simplified or left incomplete

- **OpenAI backend is implemented but not live-tested.** No API key was
  available in this build session, so only the code path and its
  silent-fallback behavior were reviewed, not an actual OpenAI API call.
  Before an interview demo, it would be worth running once with a real key
  to confirm the live LLM commentary also parses cleanly through the same
  verification regexes (the regexes were written against the rule-based
  template's exact phrasing, so a very differently-worded LLM response
  could plausibly fail to parse and get marked UNVERIFIED for a parsing
  reason rather than a factual one — worth a manual check).
- **Dark mode was not implemented** for the dashboard (light mode only).
  Scoped out given the overall breadth of this build; the dataviz guidance
  used for the palette treats dark mode as a non-negotiable for a shipped
  design system, which this single-session portfolio piece doesn't fully
  meet.
- **The "verified" result is only as interesting as the generator it's
  checking.** Right now the default path verifies 100% because the rule-
  based generator can't lie — the framework's teeth are demonstrated by the
  self-test's deliberately-corrupted cases, not by the live pipeline's pass
  rate. Worth saying explicitly in an interview rather than leading with the
  100% number.
- **Verification regex coverage is narrow by design** (dollar amount,
  percent, direction, one named category) — it would need extending if the
  commentary template grows more claims.

## Suggested next steps

1. If presenting this live, run it once with `OPENAI_API_KEY` set to confirm
   the OpenAI commentary path also verifies correctly end to end, and note
   the resulting pass rate honestly (it may be <100%, which would actually
   make for a stronger interview story about the framework catching a real
   LLM slip).
2. Consider adding 1–2 more claim types to the verifier (e.g. a specific
   anomaly-flag claim) if the insight commentary is extended.
3. Host `dashboard/` on GitHub Pages for a shareable link (static, no server
   needed — see README for why `data.js` is bundled at build time rather
   than fetched).
