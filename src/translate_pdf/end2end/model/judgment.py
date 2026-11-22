from dataclasses import dataclass


@dataclass(frozen=True)
class Judgment:
    score: float
    confidence: float
    reason: str
