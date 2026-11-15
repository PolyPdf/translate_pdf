import logging
from collections.abc import Sequence
from time import perf_counter

import psycopg2

from ..ocr2pdf.model.constant import OCR2PDF_FEATURE_NAME
from ..ocr2pdf.model.metadata import PageMetadata
from ..ocr2pdf.utils.metadata import deserialize_ocr_metadata
from ..shared.database.model.translation_key import TranslationKey
from ..shared.database.utils.run_repository import (
    get_processing_run_path,
    get_processing_run_step_result,
)
from ..shared.database.utils.translation_repository import (
    begin_translation,
    fail_translation,
    get_completed_translation,
    get_target_language_id,
    get_translation_page_sources,
    hash_translation_source,
    save_translation,
)
from ..shared.litellm.utils.payload import compact_json
from ..shared.litellm.utils.token_usage import TokenUsageCollector, track_token_usage
from ..shared.model.extraction_quality import ExtractionQuality
from ..shared.model.processing_status import ProcessingStatus
from ..shared.model.translation import TranslationSpan
from .model.constant import (
    CONTEXT_SAFETY_TOKENS,
    DEFAULT_TRANSLATION_MODEL,
    TRANSLATION_PROMPT,
    TRANSLATION_PROMPT_VERSION,
)
from .model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
    TranslationMetadata,
)
from .model.text_batch import TranslationBatch
from .model.translation_provider_config import TranslationProviderConfig
from .model.translation_provider_type import TranslationProviderType
from .model.translation_request_error import TranslationRequestError
from .model.translation_response_error import TranslationResponseError
from .providers.translation_provider import TranslationProvider
from .providers.translation_provider_factory import TranslationProviderFactory
from .utils.batching import (
    batch_page_spans,
    estimate_translation_batch,
    split_translation_batch,
)
from .utils.echo import find_unchanged_text_ids
from .utils.error_details import format_translation_request_error
from .utils.metadata import get_translation_path, write_translation_metadata
from .utils.retry import is_context_window_error, is_output_repetition_error
from .utils.step_report import write_translation_step_report

logger = logging.getLogger(__name__)
type PendingTranslationBatch = tuple[TranslationBatch, int, tuple[str, ...]]


def _format_split_path(split_path: tuple[str, ...]) -> str:
    return "root" if not split_path else "root > " + " > ".join(split_path)


def _translate_page(
    page: PageMetadata,
    source_language: str,
    target_language: str,
    provider: TranslationProvider,
) -> TranslatedPageMetadata:
    if source_language == target_language:
        return _build_translated_page(page, {}, {})
    prompt = TRANSLATION_PROMPT.format(
        source_language=source_language, target_language=target_language
    )
    batches = batch_page_spans(
        page,
        prompt,
        provider.model,
        provider.context_window_tokens,
        provider.max_output_tokens,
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
        request_prompt = batch.prompt or prompt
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
            try:
                batch_translations = provider.translate_batch(
                    page.page,
                    batch.spans,
                    request_prompt,
                )
            except TranslationResponseError as response_error:
                if (
                    not response_error.retryable
                    or not response_error.translations
                    or not response_error.translations.keys() < batch.spans.keys()
                ):
                    raise
                batch_translations = response_error.translations
                missing_spans = {
                    span_id: text
                    for span_id, text in batch.spans.items()
                    if span_id not in batch_translations
                }
                retry_prompt = (
                    request_prompt
                    + "\nUse this source context for meaning and terminology. "
                    "Translate only IDs in the user's spans.\n"
                    + compact_json(
                        {
                            "source_context": {
                                span_id: batch.spans[span_id]
                                for span_id in batch_translations
                            }
                        }
                    )
                )
                pending_batches.append(
                    (
                        estimate_translation_batch(
                            missing_spans, page.page, retry_prompt, provider.model
                        ),
                        batch_number,
                        split_path + ("incomplete",),
                    )
                )
                logger.warning(
                    "Translation response partially recovered page: %s batch: %s/%s "
                    "request: %s retained_spans: %s retry_span_ids: %s",
                    page.page,
                    batch_number,
                    len(batches),
                    request_number,
                    len(batch_translations),
                    list(missing_spans),
                )
        except Exception as error:
            if is_context_window_error(error):
                reason = "provider context limit"
            elif is_output_repetition_error(error):
                reason = "provider output repetition limit"
            elif isinstance(error, TranslationResponseError) and error.retryable:
                reason = error.reason
            else:
                request_error = format_translation_request_error(
                    error,
                    page_number=page.page,
                    batch_number=batch_number,
                    total_batches=len(batches),
                    request_number=request_number,
                    split_path=_format_split_path(split_path),
                    span_count=len(batch.spans),
                    estimated_input_tokens=batch.input_tokens,
                    estimated_output_tokens=batch.output_tokens,
                    elapsed_seconds=perf_counter() - batch_started_at,
                    provider_name=provider.name,
                    model=provider.model,
                    reason="provider request failed",
                    source_texts=tuple(batch.spans.values()),
                )
                logger.error("%s", request_error)
                raise request_error from error
            try:
                _queue_smaller_batches(
                    pending_batches,
                    current_request,
                    request_number,
                    len(batches),
                    page,
                    request_prompt,
                    provider,
                    reason,
                    perf_counter() - batch_started_at,
                    error,
                )
            except ValueError as split_error:
                request_error = format_translation_request_error(
                    error,
                    page_number=page.page,
                    batch_number=batch_number,
                    total_batches=len(batches),
                    request_number=request_number,
                    split_path=_format_split_path(split_path),
                    span_count=len(batch.spans),
                    estimated_input_tokens=batch.input_tokens,
                    estimated_output_tokens=batch.output_tokens,
                    elapsed_seconds=perf_counter() - batch_started_at,
                    provider_name=provider.name,
                    model=provider.model,
                    reason=f"{reason}; {split_error}",
                    source_texts=tuple(batch.spans.values()),
                )
                logger.error("%s", request_error)
                raise request_error from error
            continue

        unchanged_ids = find_unchanged_text_ids(
            {span_id: batch.spans[span_id] for span_id in batch_translations},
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
                unchanged_spans, page.page, request_prompt, provider.model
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
                    request_prompt,
                    provider,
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

    return _build_translated_page(page, translations, warnings)


def _build_translated_page(
    page: PageMetadata,
    translations: dict[int, str],
    warnings: dict[int, str],
) -> TranslatedPageMetadata:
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


def _restore_cached_page(
    page: PageMetadata,
    span_translations: Sequence[TranslationSpan],
) -> TranslatedPageMetadata | None:
    expected_indices = list(range(len(page.text)))
    if [span["index"] for span in span_translations] != expected_indices:
        return None
    if any(
        source.text.strip() and not stored["translation"].strip()
        for source, stored in zip(page.text, span_translations, strict=True)
    ):
        return None
    translations = {
        int(span["index"]): str(span["translation"]) for span in span_translations
    }
    warnings = {
        int(span["index"]): str(span["warning"])
        for span in span_translations
        if span["warning"] is not None
    }
    return _build_translated_page(page, translations, warnings)


def _queue_smaller_batches(
    pending_batches: list[PendingTranslationBatch],
    current_request: PendingTranslationBatch,
    request_number: int,
    total_batches: int,
    page: PageMetadata,
    prompt: str,
    provider: TranslationProvider,
    reason: str,
    elapsed_seconds: float,
    cause: Exception | None = None,
) -> None:
    batch, batch_number, split_path = current_request
    split_batches = split_translation_batch(batch, page.page, prompt, provider.model)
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
    run_id: int,
    source_language: str,
    target_language: str,
    *,
    provider: TranslationProvider | None = None,
    model: str = DEFAULT_TRANSLATION_MODEL,
    api_base: str | None = None,
    context_window_tokens: int | None = None,
    max_output_tokens: int | None = None,
    no_cache: bool = False,
    write_artifacts: bool = True,
) -> TranslationMetadata:
    with track_token_usage() as token_usage:
        return _run_translate_step(
            run_id,
            source_language,
            target_language,
            provider=provider,
            model=model,
            api_base=api_base,
            context_window_tokens=context_window_tokens,
            max_output_tokens=max_output_tokens,
            no_cache=no_cache,
            write_artifacts=write_artifacts,
            token_usage=token_usage,
        )


def _run_translate_step(
    run_id: int,
    source_language: str,
    target_language: str,
    *,
    provider: TranslationProvider | None = None,
    model: str = DEFAULT_TRANSLATION_MODEL,
    api_base: str | None = None,
    context_window_tokens: int | None = None,
    max_output_tokens: int | None = None,
    no_cache: bool = False,
    write_artifacts: bool,
    token_usage: TokenUsageCollector,
) -> TranslationMetadata:
    translation_provider = provider or TranslationProviderFactory.create(
        TranslationProviderType.LITELLM,
        TranslationProviderConfig(
            model=model,
            api_base=api_base,
            context_window_tokens=context_window_tokens,
            max_output_tokens=max_output_tokens,
        ),
    )
    if (
        translation_provider.max_output_tokens is not None
        and translation_provider.context_window_tokens is not None
        and translation_provider.context_window_tokens
        <= translation_provider.max_output_tokens + CONTEXT_SAFETY_TOKENS
    ):
        raise ValueError(
            "The context window must leave room for input and output tokens"
        )
    started_at = perf_counter()
    run_path = get_processing_run_path(run_id)
    output_file = get_translation_path(run_path)
    ocr_step = deserialize_ocr_metadata(
        get_processing_run_step_result(run_id, OCR2PDF_FEATURE_NAME),
        run_id,
    )
    logger.info(
        "Translation started provider: %s model: %s source_language: %s "
        "target_language: %s "
        "pages: %s context_window_tokens: %s max_output_tokens: %s no_cache: %s",
        translation_provider.name,
        translation_provider.model,
        source_language,
        target_language,
        len(ocr_step.data),
        translation_provider.context_window_tokens,
        translation_provider.max_output_tokens,
        no_cache,
    )
    pages: list[TranslatedPageMetadata] = []
    cached_pages = 0
    translated_pages = 0
    try:
        page_sources = get_translation_page_sources(ocr_step.document_id)
        missing_page_sources = [
            page.page for page in ocr_step.data if page.page not in page_sources
        ]
        if missing_page_sources:
            raise RuntimeError(
                "OCR page records are missing for pages: "
                + ", ".join(str(page) for page in missing_page_sources)
            )
        ineligible_pages = [
            page.page
            for page in ocr_step.data
            if page_sources[page.page].extraction_status
            is not ProcessingStatus.COMPLETED
            or page_sources[page.page].quality_status is not ExtractionQuality.PASSED
        ]
        if ineligible_pages:
            raise ValueError(
                "OCR pages are not eligible for translation: "
                + ", ".join(str(page) for page in ineligible_pages)
            )

        normalized_target_language = target_language.strip().casefold()
        language_id = get_target_language_id(normalized_target_language)
        normalized_source_language = source_language.strip().casefold()
        if (
            not normalized_source_language
            or len(normalized_source_language) > 35
            or not normalized_source_language.isascii()
        ):
            raise ValueError("Source language must be an ASCII language tag")

        for page in ocr_step.data:
            page_started_at = perf_counter()
            logger.info(
                "Translation page started page: %s spans: %s", page.page, len(page.text)
            )
            source_page = page_sources[page.page]
            key = TranslationKey(
                page_id=source_page.id,
                language_id=language_id,
                source_language=normalized_source_language,
                source_sha256=hash_translation_source(page),
                provider_sha256=translation_provider.cache_identity,
                llm_model=translation_provider.model,
                prompt_version=TRANSLATION_PROMPT_VERSION,
            )
            cached_translation = None if no_cache else get_completed_translation(key)
            cached_page = (
                _restore_cached_page(page, cached_translation.span_translations)
                if cached_translation is not None
                else None
            )
            if cached_page is not None:
                pages.append(cached_page)
                cached_pages += 1
                logger.info(
                    "Translation page reused page: %s progress: %s/%s",
                    page.page,
                    len(pages),
                    len(ocr_step.data),
                )
                continue

            begin_translation(key)
            try:
                translated_page = _translate_page(
                    page,
                    normalized_source_language,
                    normalized_target_language,
                    translation_provider,
                )
                save_translation(key, translated_page)
            except Exception as error:
                failure_detail = (
                    str(error)
                    if isinstance(error, TranslationRequestError)
                    else type(error).__name__
                )
                try:
                    fail_translation(key, failure_detail)
                except psycopg2.Error as persistence_error:
                    logger.error(
                        "Failed to store translation failure error_type: %s",
                        type(persistence_error).__name__,
                    )
                raise
            pages.append(translated_page)
            translated_pages += 1
            logger.info(
                "Translation page completed page: %s elapsed_seconds: %.3f progress: %s/%s",
                page.page,
                perf_counter() - page_started_at,
                len(pages),
                len(ocr_step.data),
            )

        result = write_translation_metadata(
            output_file,
            translation_provider.model,
            source_language,
            target_language,
            perf_counter() - started_at,
            cached_pages,
            translated_pages,
            pages,
            write_artifact=write_artifacts,
            token_usage=token_usage.snapshot(),
        )
    except Exception as error:
        failure_detail = (
            str(error)
            if isinstance(error, TranslationRequestError)
            else type(error).__name__
        )
        write_translation_step_report(
            run_id,
            output_file,
            perf_counter() - started_at,
            False,
            [failure_detail],
            cached_pages,
            translated_pages,
            token_usage=token_usage.snapshot(),
            write_artifacts=write_artifacts,
        )
        raise
    write_translation_step_report(
        run_id,
        output_file,
        result.duration_seconds,
        result.success,
        result.error_list,
        result.cached_pages,
        result.translated_pages,
        result=result,
        token_usage=token_usage.snapshot(),
        write_artifacts=write_artifacts,
    )
    logger.info(
        "Translation completed pages: %s cached_pages: %s translated_pages: %s "
        "elapsed_seconds: %.3f output: %s",
        len(pages),
        cached_pages,
        translated_pages,
        result.duration_seconds,
        output_file.as_posix(),
    )
    return result
