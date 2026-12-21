"""Entry point: verify a narrative against the database before it is shown."""

from __future__ import annotations

from sqlalchemy import Engine

from fuse.verification.checker import check_claim
from fuse.verification.extractor import extract_claims
from fuse.verification.facts import FactStore
from fuse.verification.models import SentenceResult, VerificationReport
from fuse.verification.parsing import Vocabulary


class Verifier:
    """Extract every claim in a text and check it against SQL ground truth.

    A sentence is shown to the user only when every claim in it is SUPPORTED.
    Contradicted or unverifiable sentences are suppressed and reported with
    the reason, never passed through silently.
    """

    def __init__(self, engine: Engine):
        self.engine = engine
        self.vocab = Vocabulary.from_db(engine)
        self.facts = FactStore(engine)

    def verify(self, text: str) -> VerificationReport:
        sentences = []
        for i, (sentence, claims) in enumerate(extract_claims(text, self.vocab)):
            checked = [check_claim(c, self.facts, self.vocab) for c in claims]
            sentences.append(SentenceResult(index=i, text=sentence, claims=checked))
        return VerificationReport(sentences=sentences)


def verify_text(engine: Engine, text: str) -> VerificationReport:
    return Verifier(engine).verify(text)
