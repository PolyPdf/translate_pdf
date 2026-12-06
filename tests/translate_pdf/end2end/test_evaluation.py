
from typing import Self

import pymupdf
import pytest

from translate_pdf.end2end.model.judgment import Judgment
from translate_pdf.end2end.model.pipeline_result import PipelineResult
from translate_pdf.end2end.utils import evaluation
from translate_pdf.end2end.utils.evaluation import evaluate
from translate_pdf.ocr2pdf.model.metadata import (
    BoundingBox,
    Ocr2PdfMetadata,
    PageMetadata,
    TextMetadata,
)
from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.shared.litellm.utils.token_usage import empty_token_usage
from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf
from translate_pdf.translate.model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
    TranslationMetadata,
)

from .helpers import make_case, make_pdf


def _ocr(text: str) -> Ocr2PdfMetadata:
    return Ocr2PdfMetadata(
        7,
        8,
        "pymupdf",
        0.2,
        True,
        True,
        "completed",
        [],
        [],
        empty_token_usage(),
        [
            PageMetadata(
                1,
                [TextMetadata(text, "helv", "12", BoundingBox(20, 30, 100, 20))],
            )
        ],
    )


def _translation(text: str, *, page: int = 1) -> TranslationMetadata:
    return TranslationMetadata(
        "model",
        "eng",
        "spa",
        0.3,
        True,
        "completed",
        [],
        [],
        empty_token_usage(),
        0,
        1,
        [
            TranslatedPageMetadata(
                page,
                [
                    TranslatedTextMetadata(
                        TextTranslationMetadata("hello", text),
                        "helv",
                        "12",
                        BoundingBox(20, 30, 100, 20),
                    )
                ],
            )
        ],
    )


def _step(tokens: int = 2) -> dict[str, object]:
    usage = empty_token_usage()
    usage["promptTokens"] = tokens
    usage["totalTokens"] = tokens
    usage["calls"] = 1
    usage["reportedCalls"] = 1
    return {
        "step": "translation",
        "success": True,
        "status": "completed",
        "errorList": [],
        "artifacts": [],
        "tokenUsage": usage,
    }


def _pipeline(
    *,
    ocr: Ocr2PdfMetadata | None = None,
    translation: TranslationMetadata | None = None,
    pdf: bytes | None = None,
    success: bool = True,
    errors: list[str] | None = None,
) -> PipelineResult:
    return PipelineResult(7, success, 1.5, ocr, translation, pdf, [_step()], errors or [])


def test_evaluate_passes_exact_text_and_reports_tokens(tmp_path) -> None:
    case = make_case(tmp_path, required_terms=("Hola",))
    result = evaluate(
        case,
        _pipeline(ocr=_ocr("Hello world"), translation=_translation("Hola mundo"), pdf=make_pdf(("Hola mundo",))),
        3,
        1,
        90,
        None,
    )
    assert result.passed is True
    assert result.ocr_score == 100
    assert result.word_score == 100
    assert result.pdf_word_score == 100
    assert result.pipeline_tokens["totalTokens"] == 2
    assert result.judge_confidence is None
    assert result.pages[0].missing_terms == ()


def test_evaluate_handles_missing_metadata_without_pdf(tmp_path) -> None:
    case = make_case(tmp_path, required_terms=("Hola",))
    result = evaluate(case, _pipeline(ocr=None, translation=None, pdf=None, success=False, errors=["error"]), 4, 1, 95, None)
    assert result.passed is False
    assert result.pdf_score is None
    assert result.pdf_word_score is None
    assert result.ocr_score == 0
    assert result.errors == ["error"]
    assert result.pages[0].missing_terms == ("Hola",)


def test_evaluate_judge_reuses_identical_pdf_judgment(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    case = make_case(tmp_path, required_terms=("Hola",))
    calls: list[str] = []
    judgment = Judgment(96, 88, "Faithful")

    def judge(config: LlmConfig, reference, candidate: str) -> Judgment:
        calls.append(candidate)
        return judgment

    monkeypatch.setattr(evaluation, "judge_translation", judge)
    result = evaluate(
        case,
        _pipeline(ocr=_ocr("Hello world"), translation=_translation("Hola mundo"), pdf=make_pdf(("Hola mundo",))),
        5,
        1,
        90,
        LlmConfig("judge"),
    )
    assert calls == ["Hola mundo"]
    assert result.quality_score == 96
    assert result.pdf_score == 96
    assert result.judge_confidence == 88
    assert result.passed is True


def test_evaluate_judges_different_pdf_and_collects_provider_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    case = make_case(tmp_path)
    calls: list[str] = []

    def judge(config: LlmConfig, reference, candidate: str) -> Judgment:
        calls.append(candidate)
        if candidate == "PDF text":
            raise RuntimeError("private provider detail")
        return Judgment(90, 75, "OK")

    monkeypatch.setattr(evaluation, "judge_translation", judge)
    result = evaluate(
        case,
        _pipeline(ocr=_ocr("Hello world"), translation=_translation("Hola mundo"), pdf=make_pdf(("PDF text",))),
        6,
        1,
        90,
        LlmConfig("judge"),
    )
    assert calls == ["Hola mundo", "PDF text"]
    assert result.errors == ["PDF judge failed on page 1: RuntimeError"]
    assert result.judge_confidence == 75
    assert result.pdf_score == 0
    assert result.passed is False


def test_evaluate_handles_translation_judge_error_and_extra_pages(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    case = make_case(tmp_path)

    def fail_judge(config: LlmConfig, reference, candidate: str) -> Judgment:
        raise RuntimeError("private content")

    monkeypatch.setattr(evaluation, "judge_translation", fail_judge)
    result = evaluate(
        case,
        _pipeline(
            ocr=_ocr("Hello world"),
            translation=_translation("Hola mundo"),
            pdf=make_pdf(("PDF text", "extra page")),
        ),
        7,
        1,
        90,
        LlmConfig("judge"),
    )
    assert result.passed is False
    assert result.judge_confidence is None
    assert result.errors == [
        "Judge failed on page 1: RuntimeError",
        "PDF judge failed on page 1: RuntimeError",
    ]
    assert len(result.pages) == 2


def test_evaluate_rejects_unreadable_pdf_and_records_page_counts(tmp_path) -> None:
    case = make_case(tmp_path)
    result = evaluate(
        case,
        _pipeline(ocr=_ocr("Hello world"), translation=_translation("Hola mundo"), pdf=b"not a PDF"),
        8,
        1,
        90,
        None,
    )
    assert result.passed is False
    assert result.errors[0].startswith("PDF assessment failed:")
    assert result.pdf_score == 0


def test_evaluate_checks_password_protected_pdf(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    case = make_case(tmp_path)
    original_open = pymupdf.open

    class LockedDocument:
        needs_pass = True
        is_repaired = False
        page_count = 1

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr(evaluation.pymupdf, "open", lambda **kwargs: LockedDocument())
    result = evaluate(case, _pipeline(translation=_translation("Hola mundo"), pdf=b"locked"), 9, 1, 90, None)
    assert result.errors[0] == "PDF assessment failed: ValueError"
    monkeypatch.setattr(evaluation.pymupdf, "open", original_open)


def test_rendered_pdf_dataclass_is_used_for_fixture_types() -> None:
    assert RenderedPdf(b"pdf", 1).page_count == 1
