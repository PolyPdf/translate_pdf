from math import ceil

from ...ocr2pdf.model.metadata import PageMetadata
from ...shared.litellm.utils.completion import count_tokens, schema_instruction
from ...shared.litellm.utils.payload import compact_json
from ..model.constant import (
    CONTEXT_SAFETY_TOKENS,
    TOKEN_ESTIMATE_MARGIN,
    TRANSLATION_OUTPUT_EXPANSION,
)
from ..model.text_batch import TranslationBatch
from .response import build_translation_response_format, serialize_translation_request


def estimate_translation_batch(
    spans: dict[int, str], page_number: int, prompt: str, model: str
) -> TranslationBatch:
    request = serialize_translation_request(page_number, spans)
    response_format = build_translation_response_format(set(spans))
    instruction = schema_instruction(model, response_format)
    schema = "" if model.startswith("deepseek/") else compact_json(response_format)
    response = compact_json({"translations": spans})
    # LiteLLM may use a fallback tokenizer, so keep headroom for model differences.
    return TranslationBatch(
        spans=spans,
        input_tokens=ceil(
            count_tokens(model=model, text=prompt + request + instruction + schema)
            * TOKEN_ESTIMATE_MARGIN
        ),
        output_tokens=ceil(
            count_tokens(model=model, text=response)
            * TOKEN_ESTIMATE_MARGIN
            * TRANSLATION_OUTPUT_EXPANSION
        ),
        prompt=prompt,
    )


def split_translation_batch(
    batch: TranslationBatch,
    page_number: int,
    prompt: str,
    model: str,
) -> tuple[TranslationBatch, TranslationBatch] | None:
    entries = list(batch.spans.items())
    if len(entries) < 2:
        return None
    middle = len(entries) // 2
    return (
        estimate_translation_batch(dict(entries[:middle]), page_number, prompt, model),
        estimate_translation_batch(dict(entries[middle:]), page_number, prompt, model),
    )


def batch_page_spans(
    page: PageMetadata,
    prompt: str,
    model: str,
    context_window_tokens: int | None,
    max_output_tokens: int | None,
) -> list[TranslationBatch]:
    entries = [(i, span.text) for i, span in enumerate(page.text) if span.text.strip()]
    if not entries:
        return []
    if context_window_tokens is None and max_output_tokens is None:
        return [estimate_translation_batch(dict(entries), page.page, prompt, model)]

    batches: list[TranslationBatch] = []
    start = 0
    while start < len(entries):
        accepted = _largest_fitting_batch(
            entries,
            start,
            page.page,
            prompt,
            model,
            context_window_tokens,
            max_output_tokens,
        )
        if accepted is None:
            raise ValueError(
                f"Page {page.page} span {entries[start][0]} exceeds the translation token budget; "
                "increase context_window_tokens or max_output_tokens"
            )
        batches.append(accepted)
        start += len(accepted.spans)
    return batches


def _largest_fitting_batch(
    entries: list[tuple[int, str]],
    start: int,
    page_number: int,
    prompt: str,
    model: str,
    context_window_tokens: int | None,
    max_output_tokens: int | None,
) -> TranslationBatch | None:
    """Probe growing prefixes and narrow the first over-budget interval."""
    remaining = len(entries) - start
    size = 1
    accepted: TranslationBatch | None = None
    upper = remaining + 1
    while True:
        candidate = estimate_translation_batch(
            dict(entries[start : start + size]), page_number, prompt, model
        )
        if _fits_token_budget(candidate, context_window_tokens, max_output_tokens):
            accepted = candidate
        else:
            upper = size
        lower = len(accepted.spans) if accepted else 0
        if upper - lower <= 1:
            return accepted
        size = (
            min(remaining, size * 2)
            if upper > remaining
            else (lower + upper) // 2
        )


def _fits_token_budget(
    batch: TranslationBatch,
    context_window_tokens: int | None,
    max_output_tokens: int | None,
) -> bool:
    context_fits = context_window_tokens is None or (
        batch.input_tokens + (max_output_tokens or batch.output_tokens)
        <= context_window_tokens - CONTEXT_SAFETY_TOKENS
    )
    output_fits = max_output_tokens is None or batch.output_tokens <= max_output_tokens
    return context_fits and output_fits
