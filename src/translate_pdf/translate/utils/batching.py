import json
from math import ceil

from ...ocr2pdf.model.metadata import PageMetadata
from ...shared.litellm.utils.completion import count_tokens
from ..model.constant import (
    CONTEXT_SAFETY_TOKENS,
    TOKEN_ESTIMATE_MARGIN,
    TRANSLATION_OUTPUT_EXPANSION,
)
from ..model.text_batch import TranslationBatch
from .response import build_translation_response_format


def estimate_translation_batch(
    spans: dict[int, str], page_number: int, prompt: str, model: str
) -> TranslationBatch:
    request = json.dumps({"page": page_number, "spans": spans}, ensure_ascii=False)
    schema = json.dumps(build_translation_response_format(set(spans)))
    response = json.dumps({"translations": spans}, ensure_ascii=False)
    # LiteLLM may use a fallback tokenizer, so keep headroom for model differences.
    return TranslationBatch(
        spans=spans,
        input_tokens=ceil(
            count_tokens(model=model, text=prompt + request + schema)
            * TOKEN_ESTIMATE_MARGIN
        ),
        output_tokens=ceil(
            count_tokens(model=model, text=response)
            * TOKEN_ESTIMATE_MARGIN
            * TRANSLATION_OUTPUT_EXPANSION
        ),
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
    def fits(batch: TranslationBatch) -> bool:
        return (
            context_window_tokens is None
            or batch.input_tokens + (max_output_tokens or batch.output_tokens)
            <= context_window_tokens - CONTEXT_SAFETY_TOKENS
        ) and (max_output_tokens is None or batch.output_tokens <= max_output_tokens)

    batches: list[TranslationBatch] = []
    current: TranslationBatch | None = None
    for index, span in enumerate(page.text):
        if not span.text.strip():
            continue
        spans = {**(current.spans if current is not None else {}), index: span.text}
        candidate = estimate_translation_batch(spans, page.page, prompt, model)
        if fits(candidate):
            current = candidate
            continue
        if current is not None:
            batches.append(current)
        current = estimate_translation_batch(
            {index: span.text}, page.page, prompt, model
        )
        if not fits(current):
            raise ValueError(
                f"Page {page.page} span {index} exceeds the translation token budget; "
                "increase context_window_tokens or max_output_tokens"
            )
    if current is not None:
        batches.append(current)
    return batches
