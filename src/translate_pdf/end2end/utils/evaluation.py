from time import perf_counter

import pymupdf
from litellm.exceptions import APIError

from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.shared.litellm.utils.token_usage import (
    empty_token_usage,
    merge_token_usage,
    track_token_usage,
)

from ..model.attempt_result import AttemptResult
from ..model.benchmark_case import BenchmarkCase
from ..model.judgment import Judgment
from ..model.page_result import PageResult
from ..model.pipeline_result import PipelineResult
from ..model.reference_page import ReferencePage
from .judge import judge_translation
from .scoring import combine_scores, missing_terms, score_words, synonym_map, tokenize


def evaluate(
    case: BenchmarkCase,
    pipeline: PipelineResult,
    attempt_id: int,
    iteration: int,
    minimum_score: float,
    judge: LlmConfig | None,
) -> AttemptResult:
    started = perf_counter()
    ocr_pages = _ocr_text_by_page(pipeline)
    translated_pages = _translation_text_by_page(pipeline)
    errors = list(pipeline.errors)
    pdf_pages = _read_output_pdf(pipeline.pdf, errors)
    page_numbers = (
        set(range(1, len(case.pages) + 1))
        | ocr_pages.keys()
        | translated_pages.keys()
        | pdf_pages.keys()
    )
    synonyms = synonym_map(case.synonyms)
    with track_token_usage() as judge_usage:
        results = [
            _evaluate_page(
                case,
                page_number,
                ocr_pages,
                translated_pages,
                pdf_pages,
                synonyms,
                judge,
                errors,
                has_pdf=pipeline.pdf is not None,
            )
            for page_number in sorted(page_numbers)
        ]

    word_score = combine_scores([page.translation for page in results]).score
    pdf_word_score = (
        combine_scores([page.pdf for page in results if page.pdf is not None]).score
        if pipeline.pdf is not None
        else None
    )
    quality, pdf_score, confidence = _quality_scores(
        case, results, judge, word_score, pdf_word_score
    )
    tokens = empty_token_usage()
    for step in pipeline.steps:
        tokens = merge_token_usage(tokens, step["tokenUsage"])
    ocr_score = combine_scores([page.ocr for page in results]).score
    passed = (
        pipeline.success
        and not errors
        and quality >= minimum_score
        and pdf_score is not None
        and pdf_score >= minimum_score
        and ocr_score >= minimum_score
        and all(not page.missing_terms for page in results)
        and len(pdf_pages) == len(case.pages)
    )
    return AttemptResult(
        attempt_id,
        case.name,
        iteration,
        pipeline.run_id,
        pipeline.success,
        passed,
        round(quality, 3),
        ocr_score,
        word_score,
        pdf_word_score,
        round(pdf_score, 3) if pdf_score is not None else None,
        confidence,
        pipeline.duration_seconds,
        perf_counter() - started,
        tokens,
        judge_usage.snapshot(),
        pipeline.steps,
        results,
        errors,
    )


def _ocr_text_by_page(pipeline: PipelineResult) -> dict[int, str]:
    if pipeline.ocr is None:
        return {}
    return {
        page.page: "\n".join(span.text for span in page.text)
        for page in pipeline.ocr.data
    }


def _translation_text_by_page(pipeline: PipelineResult) -> dict[int, str]:
    if pipeline.translation is None:
        return {}
    return {
        page.page: "\n".join(span.translation.translation for span in page.text)
        for page in pipeline.translation.data
    }


def _read_output_pdf(pdf: bytes | None, errors: list[str]) -> dict[int, str]:
    if pdf is None:
        return {}
    try:
        with pymupdf.open(stream=pdf, filetype="pdf") as document:
            if document.needs_pass or document.is_repaired or document.page_count < 1:
                raise ValueError("Invalid output PDF")
            return {
                index: str(page.get_text(sort=True))
                for index, page in enumerate(document, 1)
            }
    except (RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase) as error:
        errors.append(f"PDF assessment failed: {type(error).__name__}")
        return {}


def _evaluate_page(
    case: BenchmarkCase,
    page_number: int,
    ocr_pages: dict[int, str],
    translated_pages: dict[int, str],
    pdf_pages: dict[int, str],
    synonyms: dict[str, int],
    judge: LlmConfig | None,
    errors: list[str],
    *,
    has_pdf: bool,
) -> PageResult:
    reference = (
        case.pages[page_number - 1]
        if page_number <= len(case.pages)
        else ReferencePage("", ("",))
    )
    actual = translated_pages.get(page_number, "")
    actual_pdf = pdf_pages.get(page_number, "")
    judgment = _judge_page_text(
        judge, reference, actual, page_number, errors, "Judge failed"
    )
    pdf_judgment = None
    if judge is not None and reference.source and actual_pdf.strip():
        if judgment is not None and tokenize(actual_pdf) == tokenize(actual):
            pdf_judgment = judgment
        else:
            pdf_judgment = _judge_page_text(
                judge, reference, actual_pdf, page_number, errors, "PDF judge failed"
            )

    missing = missing_terms(reference.translations[0], actual, reference.required_terms)
    if has_pdf:
        missing += tuple(
            f"PDF: {term}"
            for term in missing_terms(
                reference.translations[0], actual_pdf, reference.required_terms
            )
        )
    return PageResult(
        page_number,
        score_words((reference.source,), ocr_pages.get(page_number, "")),
        score_words(reference.translations, actual, synonyms),
        score_words(reference.translations, actual_pdf, synonyms) if has_pdf else None,
        missing,
        judgment,
        pdf_judgment,
    )


def _judge_page_text(
    judge: LlmConfig | None,
    reference: ReferencePage,
    text: str,
    page_number: int,
    errors: list[str],
    failure_label: str,
) -> Judgment | None:
    if judge is None or not reference.source or not text.strip():
        return None
    try:
        return judge_translation(judge, reference, text)
    except (APIError, OSError, RuntimeError, TypeError, ValueError) as error:
        errors.append(f"{failure_label} on page {page_number}: {type(error).__name__}")
        return None


def _quality_scores(
    case: BenchmarkCase,
    results: list[PageResult],
    judge: LlmConfig | None,
    word_score: float,
    pdf_word_score: float | None,
) -> tuple[float, float | None, float | None]:
    if judge is None:
        return word_score, pdf_word_score, None

    # Empty, omitted or unjudged pages get zero; additional pages penalize the mean.
    weights = [
        max(1, len(tokenize(case.pages[page.page - 1].translations[0])))
        if page.page <= len(case.pages)
        else max(1, page.translation.output_words)
        for page in results
    ]
    total_weight = sum(weights)
    quality = sum(
        (page.judgment.score if page.judgment else 0) * weight
        for page, weight in zip(results, weights, strict=True)
    ) / total_weight
    pdf_score = (
        sum(
            (page.pdf_judgment.score if page.pdf_judgment else 0) * weight
            for page, weight in zip(results, weights, strict=True)
        )
        / total_weight
        if pdf_word_score is not None
        else None
    )
    judged = [page.judgment for page in results if page.judgment is not None]
    confidence = (
        sum(result.confidence for result in judged) / len(judged) if judged else None
    )
    return quality, pdf_score, confidence
