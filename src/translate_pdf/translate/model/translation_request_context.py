from dataclasses import dataclass


@dataclass(frozen=True)
class TranslationRequestContext:
    page_number: int
    batch_number: int
    total_batches: int
    request_number: int
    split_path: str
    span_count: int
    estimated_input_tokens: int
    estimated_output_tokens: int
    elapsed_seconds: float
    provider_name: str
    model: str
    reason: str
    source_texts: tuple[str, ...]
