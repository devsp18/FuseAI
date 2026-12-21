"""Source-grounded verification of AI-generated financial narrative."""

from fuse.verification.framework import Verifier, verify_text
from fuse.verification.models import (
    CheckedClaim,
    Claim,
    SentenceResult,
    Verdict,
    VerificationReport,
)

__all__ = [
    "CheckedClaim",
    "Claim",
    "SentenceResult",
    "Verdict",
    "VerificationReport",
    "Verifier",
    "verify_text",
]
