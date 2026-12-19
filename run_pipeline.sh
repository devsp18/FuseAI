#!/usr/bin/env bash
# Runs the full FUSE pipeline end to end, in order, regenerating every
# artifact in data/ from scratch and rebuilding the dashboard's data bundle.
set -euo pipefail
cd "$(dirname "$0")"

echo "== 1/5 Data generation =="
python3 -I data_generation/generate_data.py

echo "== 2/5 Analysis (SQL variance / reconciliation / anomaly detection) =="
python3 -I analysis/run_analysis.py

echo "== 3/5 AI insight generation =="
python3 -I insights/generate_insights.py

echo "== 4/5 Verification =="
python3 -I verification/verify_claims.py
python3 -I verification/test_verification.py

echo "== 5/5 Dashboard data bundle =="
python3 -I dashboard/build_dashboard_data.py

echo
echo "Done. Open dashboard/index.html in a browser, or serve the dashboard/ folder."
