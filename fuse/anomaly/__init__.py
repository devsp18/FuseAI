"""Statistical anomaly detection."""

from fuse.anomaly.detector import THRESHOLD, detect, flagged_transactions, run_detection, score

__all__ = ["THRESHOLD", "detect", "flagged_transactions", "run_detection", "score"]
