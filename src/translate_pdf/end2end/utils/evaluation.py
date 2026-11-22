from time import perf_counter

import pymupdf

from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.shared.litellm.utils.token_usage import (
    empty_token_usage,
    merge_token_usage,
    track_token_usage,
)

from ..model.attempt_result import AttemptResult
from ..model.benchmark_case import BenchmarkCase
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
    ocr_pages = (
        {
            page.page: "\n".join(span.text for span in page.text)
            for page in pipeline.ocr.data
        }
        if pipeline.ocr
        else {}
    )
    translated_pages = (
        {
            page.page: "\n".join(span.translation.translation for span in page.text)
            for page in pipeline.translation.data
        }
        if pipeline.translation
        else {}
    )
    pdf_pages: dict[int, str] = {}
    errors = list(pipeline.errors)
    if pipeline.pdf is not None:
        try:
            with pymupdf.open(stream=pipeline.pdf, filetype="pdf") as document:
                if (
                    document.needs_pass
                    or document.is_repaired
                    or document.page_count < 1
                ):
                    raise ValueError("Invalid output PDF")
                pdf_pages = {
                    index: str(page.get_text(sort=True))
                    for index, page in enumerate(document, 1)
                }
        except (RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase) as error:
            errors.append(f"PDF assessment failed: {type(error).__name__}")
    page_numbers = (
        set(range(1, len(case.pages) + 1))
        | ocr_pages.keys()
        | translated_pages.keys()
        | pdf_pages.keys()
    )
    synonyms = synonym_map(case.synonyms)
    results: list[PageResult] = []
    with track_token_usage() as judge_usage:
        for page_number in sorted(page_numbers):
            reference = (
                case.pages[page_number - 1]
                if page_number <= len(case.pages)
                else ReferencePage("", ("",))
            )
            actual = translated_pages.get(page_number, "")
            actual_pdf = pdf_pages.get(page_number, "")
            judgment = None
            pdf_judgment = None
            if judge is not None and reference.source and actual.strip():
                try:
                    judgment = judge_translation(judge, reference, actual)
                except Exception as error:  # noqa: BLE001 - isolate provider failures per page
                    errors.append(
                        f"Judge failed on page {page_number}: {type(error).__name__}"
                    )
            if judge is not None and reference.source and actual_pdf.strip():
                if judgment is not None and tokenize(actual_pdf) == tokenize(actual):
                    pdf_judgment = judgment
                else:
                    try:
                        pdf_judgment = judge_translation(judge, reference, actual_pdf)
                    except Exception as error:  # noqa: BLE001 - isolate provider failures per page
                        errors.append(
                            f"PDF judge failed on page {page_number}: {type(error).__name__}"
                        )
            missing = missing_terms(
                reference.translations[0], actual, reference.required_terms
            )
            if pipeline.pdf is not None:
                missing += tuple(
                    f"PDF: {term}"
                    for term in missing_terms(
                        reference.translations[0], actual_pdf, reference.required_terms
                    )
                )
            results.append(
                PageResult(
                    page_number,
                    score_words((reference.source,), ocr_pages.get(page_number, "")),
                    score_words(reference.translations, actual, synonyms),
                    score_words(reference.translations, actual_pdf, synonyms)
                    if pipeline.pdf is not None
                    else None,
                    missing,
                    judgment,
                    pdf_judgment,
                )
            )
    word_score = combine_scores([page.translation for page in results]).score
    pdf_word_score = (
        combine_scores([page.pdf for page in results if page.pdf is not None]).score
        if pipeline.pdf is not None
        else None
    )
    if judge is None:
        quality = word_score
        pdf_score = pdf_word_score
        confidence = None
    else:
        # Empty, omitted or unjudged pages get zero; additional pages penalize the mean.
        weights = [
            max(1, len(tokenize(case.pages[page.page - 1].translations[0])))
            if page.page <= len(case.pages)
            else max(1, page.translation.output_words)
            for page in results
        ]
        quality = sum(
            (page.judgment.score if page.judgment else 0) * weight
            for page, weight in zip(results, weights, strict=True)
        ) / sum(weights)
        pdf_score = (
            sum(
                (page.pdf_judgment.score if page.pdf_judgment else 0) * weight
                for page, weight in zip(results, weights, strict=True)
            )
            / sum(weights)
            if pipeline.pdf is not None
            else None
        )
        judged = [page for page in results if page.judgment is not None]
        confidence = (
            sum(page.judgment.confidence for page in judged if page.judgment)
            / len(judged)
            if judged
            else None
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
