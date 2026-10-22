import json
import logging
from time import perf_counter
from typing import cast

from litellm import ModelResponse, completion

from ..ocr2pdf.model.metadata import Ocr2PdfMetadata, PageMetadata
from .model.constant import (
    CONTEXT_SAFETY_TOKENS,
    DEFAULT_CONTEXT_WINDOW_TOKENS,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_TRANSLATION_API_BASE,
    DEFAULT_TRANSLATION_MODEL,
    TRANSLATION_PROMPT,
)
from .model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
    TranslationMetadata,
)
from .model.text_batch import TranslationBatch
from .utils.batching import (
    batch_page_spans,
    estimate_translation_batch,
    split_translation_batch,
)
from .utils.echo import find_unchanged_text_ids
from .utils.metadata import get_translation_path, write_translation_metadata
from .utils.response import build_translation_response_format, parse_translations
from .utils.retry import is_context_window_error
from .utils.step_report import write_translation_step_report

logger = logging.getLogger(__name__)
type PendingTranslationBatch = tuple[TranslationBatch, int, tuple[str, ...]]


def _format_split_path(split_path: tuple[str, ...]) -> str:
    return "root" if not split_path else "root > " + " > ".join(split_path)


def _translate_page(
    page: PageMetadata,
    source_language: str,
    target_language: str,
    model: str,
    api_base: str,
    context_window_tokens: int,
    max_output_tokens: int,
) -> TranslatedPageMetadata:
    prompt = TRANSLATION_PROMPT.format(
        source_language=source_language, target_language=target_language
    )
    batches = batch_page_spans(
        page, prompt, model, context_window_tokens, max_output_tokens
    )
    # Ollama's configured context can be smaller than the model's advertised limit.
    provider_options = (
        {"num_ctx": context_window_tokens}
        if model.startswith(("ollama/", "ollama_chat/"))
        else {}
    )
    translations: dict[int, str] = {}
    warnings: dict[int, str] = {}
    pending_batches: list[PendingTranslationBatch] = [
        (batch, batch_number, ())
        for batch_number, batch in reversed(list(enumerate(batches, start=1)))
    ]
    request_number = 0
    while pending_batches:
        batch, batch_number, split_path = pending_batches.pop()
        current_request = (batch, batch_number, split_path)
        request_number += 1
        batch_started_at = perf_counter()
        logger.info(
            "Translation request started page: %s batch: %s/%s request: %s "
            "split_path: %s spans: %s span_ids: %s estimated_input_tokens: %s "
            "estimated_output_tokens: %s",
            page.page,
            batch_number,
            len(batches),
            request_number,
            _format_split_path(split_path),
            len(batch.spans),
            list(batch.spans),
            batch.input_tokens,
            batch.output_tokens,
        )
        try:
            response = cast(
                ModelResponse,
                completion(
                    model=model,
                    api_base=api_base,
                    messages=[
                        {
                            "role": "system",
                            "content": prompt,
                        },
                        {
                            "role": "user",
                            "content": json.dumps(
                                {"page": page.page, "spans": batch.spans},
                                ensure_ascii=False,
                            ),
                        },
                    ],
                    temperature=0,
                    stream=False,
                    response_format=build_translation_response_format(
                        set(batch.spans)
                    ),
                    max_tokens=max_output_tokens,
                    num_retries=0,
                    **provider_options,
                ),
            )
        except Exception as error:
            if not is_context_window_error(error):
                raise
            _queue_smaller_batches(
                pending_batches,
                current_request,
                request_number,
                len(batches),
                page,
                prompt,
                model,
                "provider context limit",
                perf_counter() - batch_started_at,
                error,
            )
            continue

        if not response.choices:
            _queue_smaller_batches(
                pending_batches,
                current_request,
                request_number,
                len(batches),
                page,
                prompt,
                model,
                "empty model response",
                perf_counter() - batch_started_at,
                ValueError("Translation model returned no choices"),
            )
            continue
        choice = response.choices[0]
        if choice.finish_reason in {"length", "max_tokens"}:
            _queue_smaller_batches(
                pending_batches,
                current_request,
                request_number,
                len(batches),
                page,
                prompt,
                model,
                "response truncated at the output token limit",
                perf_counter() - batch_started_at,
                ValueError("Translation response reached the output token limit"),
            )
            continue
        content = choice.message.content
        if content is None:
            _queue_smaller_batches(
                pending_batches,
                current_request,
                request_number,
                len(batches),
                page,
                prompt,
                model,
                "empty model response",
                perf_counter() - batch_started_at,
                ValueError("Translation model returned no content"),
            )
            continue
        try:
            batch_translations = parse_translations(content, set(batch.spans))
        except (TypeError, ValueError) as error:
            _queue_smaller_batches(
                pending_batches,
                current_request,
                request_number,
                len(batches),
                page,
                prompt,
                model,
                "invalid or incomplete translation JSON",
                perf_counter() - batch_started_at,
                error,
            )
            continue

        unchanged_ids = find_unchanged_text_ids(
            batch.spans,
            batch_translations,
            source_language,
            target_language,
        )
        if unchanged_ids:
            translations.update(
                {
                    span_id: translated_text
                    for span_id, translated_text in batch_translations.items()
                    if span_id not in unchanged_ids
                }
            )
            unchanged_spans = {
                span_id: batch.spans[span_id] for span_id in sorted(unchanged_ids)
            }
            if len(batch.spans) == 1:
                span_id = next(iter(batch.spans))
                translations[span_id] = batch_translations[span_id]
                warnings[span_id] = (
                    "Translation matches the source text; verify manually."
                )
                logger.warning(
                    "Translation source echo retained page: %s batch: %s/%s "
                    "request: %s split_path: %s span_id: %s warning: %s "
                    "elapsed_seconds: %.3f",
                    page.page,
                    batch_number,
                    len(batches),
                    request_number,
                    _format_split_path(split_path),
                    span_id,
                    warnings[span_id],
                    perf_counter() - batch_started_at,
                )
                continue
            unchanged_batch = estimate_translation_batch(
                unchanged_spans, page.page, prompt, model
            )
            echo_path = split_path + ("echo",)
            logger.warning(
                "Translation source echo detected page: %s batch: %s/%s "
                "request: %s split_path: %s span_ids: %s action: isolate and retry",
                page.page,
                batch_number,
                len(batches),
                request_number,
                _format_split_path(split_path),
                sorted(unchanged_ids),
            )
            if len(unchanged_batch.spans) == 1:
                pending_batches.append((unchanged_batch, batch_number, echo_path))
                logger.info(
                    "Translation source echo queued as a standalone request "
                    "page: %s batch: %s/%s split_path: %s span_ids: %s",
                    page.page,
                    batch_number,
                    len(batches),
                    _format_split_path(echo_path),
                    list(unchanged_batch.spans),
                )
            else:
                _queue_smaller_batches(
                    pending_batches,
                    (unchanged_batch, batch_number, echo_path),
                    request_number,
                    len(batches),
                    page,
                    prompt,
                    model,
                    "unchanged source text",
                    perf_counter() - batch_started_at,
                )
            continue

        translations.update(batch_translations)
        logger.info(
            "Translation request completed page: %s batch: %s/%s request: %s "
            "split_path: %s translated_spans: %s elapsed_seconds: %.3f",
            page.page,
            batch_number,
            len(batches),
            request_number,
            _format_split_path(split_path),
            len(batch_translations),
            perf_counter() - batch_started_at,
        )

    return TranslatedPageMetadata(
        page=page.page,
        text=[
            TranslatedTextMetadata(
                translation=TextTranslationMetadata(
                    source_text=span.text,
                    translation=translations.get(index, span.text),
                    warning=warnings.get(index),
                ),
                font_family=span.font_family,
                font_size=span.font_size,
                bounding_box=span.bounding_box,
            )
            for index, span in enumerate(page.text)
        ],
    )


def _queue_smaller_batches(
    pending_batches: list[PendingTranslationBatch],
    current_request: PendingTranslationBatch,
    request_number: int,
    total_batches: int,
    page: PageMetadata,
    prompt: str,
    model: str,
    reason: str,
    elapsed_seconds: float,
    cause: Exception | None = None,
) -> None:
    batch, batch_number, split_path = current_request
    split_batches = split_translation_batch(batch, page.page, prompt, model)
    if split_batches is None:
        span_id = next(iter(batch.spans))
        error = ValueError(
            f"Page {page.page} span {span_id} could not be processed after "
            f"splitting: {reason}"
        )
        if cause is not None:
            raise error from cause
        raise error

    first, second = split_batches
    logger.warning(
        "Translation request split page: %s batch: %s/%s request: %s "
        "split_path: %s reason: %s elapsed_seconds: %.3f "
        "left_span_ids: %s right_span_ids: %s",
        page.page,
        batch_number,
        total_batches,
        request_number,
        _format_split_path(split_path),
        reason,
        elapsed_seconds,
        list(first.spans),
        list(second.spans),
    )
    pending_batches.append((second, batch_number, split_path + ("right",)))
    pending_batches.append((first, batch_number, split_path + ("left",)))


def run_translate_step(
    ocr_step: Ocr2PdfMetadata,
    source_language: str,
    target_language: str,
    *,
    model: str = DEFAULT_TRANSLATION_MODEL,
    api_base: str = DEFAULT_TRANSLATION_API_BASE,
    context_window_tokens: int = DEFAULT_CONTEXT_WINDOW_TOKENS,
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
) -> TranslationMetadata:
    if (
        max_output_tokens < 1
        or context_window_tokens <= max_output_tokens + CONTEXT_SAFETY_TOKENS
    ):
        raise ValueError(
            "The context window must leave room for input and output tokens"
        )
    started_at = perf_counter()
    output_file = get_translation_path(ocr_step)
    logger.info(
        "Translation started model: %s source_language: %s target_language: %s "
        "pages: %s context_window_tokens: %s max_output_tokens: %s",
        model,
        source_language,
        target_language,
        len(ocr_step.data),
        context_window_tokens,
        max_output_tokens,
    )
    pages: list[TranslatedPageMetadata] = []
    try:
        for page in ocr_step.data:
            page_started_at = perf_counter()
            logger.info(
                "Translation page started page: %s spans: %s", page.page, len(page.text)
            )
            pages.append(
                _translate_page(
                    page,
                    source_language,
                    target_language,
                    model,
                    api_base,
                    context_window_tokens,
                    max_output_tokens,
                )
            )
            logger.info(
                "Translation page completed page: %s elapsed_seconds: %.3f progress: %s/%s",
                page.page,
                perf_counter() - page_started_at,
                len(pages),
                len(ocr_step.data),
            )

        result = write_translation_metadata(
            output_file,
            model,
            source_language,
            target_language,
            perf_counter() - started_at,
            pages,
        )
    except Exception as error:
        write_translation_step_report(
            output_file, perf_counter() - started_at, False, [type(error).__name__]
        )
        raise
    write_translation_step_report(
        output_file, result.duration_seconds, result.success, result.error_list
    )
    logger.info(
        "Translation completed pages: %s elapsed_seconds: %.3f output: %s",
        len(pages),
        result.duration_seconds,
        output_file.as_posix(),
    )
    return result
