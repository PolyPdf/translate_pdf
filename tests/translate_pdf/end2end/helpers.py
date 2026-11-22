import json
from pathlib import Path
from typing import cast

import pymupdf

from translate_pdf.end2end.model.attempt_result import AttemptResult
from translate_pdf.end2end.model.benchmark_case import BenchmarkCase, SampleStyle
from translate_pdf.end2end.model.page_result import PageResult
from translate_pdf.end2end.model.reference_page import ReferencePage
from translate_pdf.end2end.model.word_score import WordScore
from translate_pdf.ocr2pdf.model.ocr_language import OCRLanguage
from translate_pdf.shared.litellm.model.token_usage import TokenUsage


def make_pdf(texts: tuple[str, ...] = ("source",)) -> bytes:
    with pymupdf.open() as document:
        for text in texts:
            page = document.new_page()
            if text:
                page.insert_text((40, 60), text)
        return document.tobytes()


def make_case(
    directory: Path,
    *,
    name: str = "sample",
    source: str = "Hello world",
    translations: tuple[str, ...] = ("Hola mundo",),
    required_terms: tuple[str, ...] = (),
    synonyms: tuple[tuple[str, ...], ...] = (),
    source_language: OCRLanguage = OCRLanguage.ENGLISH,
    style: str = "text",
    artwork_sha256: str | None = None,
    pages: tuple[ReferencePage, ...] | None = None,
) -> BenchmarkCase:
    directory.mkdir(parents=True, exist_ok=True)
    pdf = directory / f"{name}.pdf"
    pdf.write_bytes(make_pdf(tuple(page.source for page in pages) if pages else (source,)))
    return BenchmarkCase(
        name,
        pdf,
        source_language,
        pages if pages is not None else (ReferencePage(source, translations, required_terms),),
        synonyms,
        cast(SampleStyle, style),
        artwork_sha256,
    )


def write_manifest(directory: Path, cases: list[dict[str, object]]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "suite.json"
    path.write_text(json.dumps({"cases": cases}, ensure_ascii=False), encoding="utf-8")
    return path


def make_attempt(
    *,
    attempt_id: int = 1,
    case_name: str = "sample",
    iteration: int = 1,
    passed: bool = True,
    pipeline_success: bool = True,
    quality: float = 98,
    ocr: float = 99,
    pdf: float | None = 97,
    seconds: float = 1.25,
    pipeline_tokens: TokenUsage | None = None,
    judge_tokens: TokenUsage | None = None,
) -> AttemptResult:
    empty: TokenUsage = {
        "promptTokens": 0,
        "completionTokens": 0,
        "totalTokens": 0,
        "calls": 0,
        "reportedCalls": 0,
    }
    return AttemptResult(
        attempt_id,
        case_name,
        iteration,
        7 if pipeline_success else None,
        pipeline_success,
        passed,
        quality,
        ocr,
        quality,
        pdf,
        pdf,
        90.0 if judge_tokens is not None else None,
        seconds,
        0.1,
        pipeline_tokens or empty,
        judge_tokens or empty,
        [],
        [PageResult(1, WordScore(), WordScore(), WordScore(), (), None, None)],
        [],
    )


def manifest_case(
    *,
    name: str = "sample",
    pdf: str = "sample.pdf",
    source: str = "Hello world",
    translations: tuple[str, ...] = ("Hola mundo",),
    source_language: str = "eng",
    required_terms: tuple[str, ...] = (),
    synonyms: tuple[tuple[str, ...], ...] = (),
    style: str = "text",
    artwork_sha256: object = None,
    pages: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    record: dict[str, object] = {
        "name": name,
        "pdf": pdf,
        "source_language": source_language,
        "pages": pages if pages is not None else [
            {
                "source": source,
                "translations": list(translations),
                "required_terms": list(required_terms),
            }
        ],
        "synonyms": [list(group) for group in synonyms],
        "style": style,
    }
    if artwork_sha256 is not None:
        record["artwork_sha256"] = artwork_sha256
    return record
