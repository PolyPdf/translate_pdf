from dataclasses import dataclass


@dataclass(frozen=True)
class TranslationBatch:
    spans: dict[int, str]
    input_tokens: int
    output_tokens: int
    prompt: str | None = None
