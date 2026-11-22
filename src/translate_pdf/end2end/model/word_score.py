from dataclasses import dataclass


@dataclass(frozen=True)
class WordScore:
    reference_words: int = 0
    output_words: int = 0
    exact_words: int = 0
    synonym_words: int = 0
    substitutions: int = 0
    omissions: int = 0
    additions: int = 0

    @property
    def score(self) -> float:
        errors = self.substitutions + self.omissions + self.additions
        if not self.reference_words:
            return 0.0 if self.output_words else 100.0
        return round(100 * max(0, 1 - errors / self.reference_words), 3)
