from collections.abc import Iterable
from contextlib import ExitStack

import pymupdf

from translate_pdf.text2pdf.model.rendered_pdf import RenderedPdf

from ..model.comparison_entry import ComparisonEntry
from ..model.comparison_summary_row import ComparisonSummaryRow
from ..model.constant import (
    COMPARISON_CONTENT_BOTTOM_MARGIN,
    COMPARISON_CONTENT_TOP,
    COMPARISON_GAP,
    COMPARISON_MARGIN,
    COMPARISON_PAGE_HEIGHT,
    COMPARISON_PAGE_WIDTH,
)
from .comparison_summary import append_run_summary


def render_comparison_pdf(
    entries: Iterable[ComparisonEntry],
    *,
    suite_id: int,
    model: str,
    summary: dict[str, object] | None = None,
) -> RenderedPdf:
    """Compose paired pages from PostgreSQL bytes, preserving PDF artwork/text."""
    with pymupdf.open() as comparison:
        rows: list[ComparisonSummaryRow] = []
        for entry in entries:
            _append_comparison(comparison, entry, model)
            rows.append(
                ComparisonSummaryRow(
                    entry.case_name,
                    entry.iteration,
                    entry.ocr_score,
                    entry.quality_score,
                    entry.pdf_score,
                    entry.confidence,
                    entry.seconds,
                    entry.tokens,
                    entry.passed,
                    entry.translated_pdf is not None,
                )
            )
        if comparison.page_count == 0:
            raise ValueError("A comparison needs at least one benchmark attempt")
        append_run_summary(
            comparison, rows, suite_id=suite_id, model=model, summary=summary
        )
        for index, page in enumerate(comparison, 1):
            _label(
                page,
                pymupdf.Rect(
                    COMPARISON_MARGIN,
                    COMPARISON_PAGE_HEIGHT - 25,
                    COMPARISON_PAGE_WIDTH - COMPARISON_MARGIN,
                    COMPARISON_PAGE_HEIGHT - 8,
                ),
                f"Suite {suite_id} | Comparison page {index} of {comparison.page_count}",
                size=8,
            )
        comparison.set_metadata(
            {
                "title": f"End-to-end comparison - suite {suite_id}",
                "subject": "Original and translated PDFs, side by side",
            }
        )
        return RenderedPdf(
            comparison.tobytes(garbage=4, deflate=True), comparison.page_count
        )


def _append_comparison(
    comparison: pymupdf.Document, entry: ComparisonEntry, model: str
) -> None:
    with ExitStack() as documents:
        source = _open_pdf(entry.source_pdf)
        translated = _open_pdf(entry.translated_pdf)
        for document in (source, translated):
            if document is not None:
                documents.enter_context(document)
        count = max(
            source.page_count if source else 0,
            translated.page_count if translated else 0,
            1,
        )
        for index in range(count):
            _append_comparison_page(
                comparison, entry, model, source, translated, index, count
            )


def _append_comparison_page(
    comparison: pymupdf.Document,
    entry: ComparisonEntry,
    model: str,
    source: pymupdf.Document | None,
    translated: pymupdf.Document | None,
    page_index: int,
    page_count: int,
) -> None:
    page = comparison.new_page(
        width=COMPARISON_PAGE_WIDTH, height=COMPARISON_PAGE_HEIGHT
    )
    page.draw_rect(page.rect, color=None, fill=(0.95, 0.96, 0.98))
    _label(
        page,
        pymupdf.Rect(
            COMPARISON_MARGIN, 16, COMPARISON_PAGE_WIDTH - COMPARISON_MARGIN, 39
        ),
        f"{entry.case_name} | repetition {entry.iteration} | document page {page_index + 1} of {page_count}",
        size=13,
        bold=True,
    )
    status = "PASS" if entry.passed else "FAIL"
    scores = f"{status} | Translation: {_score(entry.quality_score)} | PDF: {_score(entry.pdf_score)}"
    _label(
        page,
        pymupdf.Rect(COMPARISON_MARGIN, 43, COMPARISON_PAGE_WIDTH / 2, 61),
        model,
        size=9,
    )
    _label(
        page,
        pymupdf.Rect(
            COMPARISON_PAGE_WIDTH / 2,
            43,
            COMPARISON_PAGE_WIDTH - COMPARISON_MARGIN,
            61,
        ),
        scores,
        size=9,
    )
    width = (COMPARISON_PAGE_WIDTH - 2 * COMPARISON_MARGIN - COMPARISON_GAP) / 2
    _append_document_column(
        page, entry, source, page_index, width, 0, "Original"
    )
    _append_document_column(
        page, entry, translated, page_index, width, 1, "Translated"
    )


def _append_document_column(
    page: pymupdf.Page,
    entry: ComparisonEntry,
    document: pymupdf.Document | None,
    page_index: int,
    width: float,
    column: int,
    title: str,
) -> None:
    left = COMPARISON_MARGIN + column * (width + COMPARISON_GAP)
    _label(
        page,
        pymupdf.Rect(left, 65, left + width, 82),
        title,
        size=10,
        bold=True,
    )
    bounds = pymupdf.Rect(
        left,
        COMPARISON_CONTENT_TOP,
        left + width,
        COMPARISON_PAGE_HEIGHT - COMPARISON_CONTENT_BOTTOM_MARGIN,
    )
    page.draw_rect(bounds, color=(0.78, 0.81, 0.86), fill=(1, 1, 1), width=0.6)
    if document is None or page_index >= document.page_count:
        message = _unavailable_page_message(entry, column)
        _label(
            page,
            pymupdf.Rect(
                left + 24,
                bounds.y0 + bounds.height / 2 - 10,
                left + width - 24,
                bounds.y0 + bounds.height / 2 + 30,
            ),
            message,
            size=14,
        )
    elif document[page_index].get_contents():
        page.show_pdf_page(
            bounds + (2, 2, -2, -2), document, page_index, keep_proportion=True
        )


def _unavailable_page_message(entry: ComparisonEntry, column: int) -> str:
    if column == 1 and entry.translated_pdf is None:
        return "PDF not produced"
    return "Page unavailable"


def _open_pdf(content: bytes | None) -> pymupdf.Document | None:
    if content is None:
        return None
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
        if document.needs_pass or document.is_repaired or document.page_count < 1:
            document.close()
            return None
        return document
    except RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase:
        return None


def _label(
    page: pymupdf.Page,
    bounds: pymupdf.Rect,
    text: str,
    *,
    size: float,
    bold: bool = False,
) -> None:
    if (
        page.insert_textbox(
            bounds,
            text,
            fontsize=size,
            fontname="hebo" if bold else "helv",
            color=(0.13, 0.2, 0.3),
        )
        < 0
    ):
        raise ValueError("Comparison label does not fit its page")


def _score(value: float | None) -> str:
    return "not evaluated" if value is None else f"{value:.1f}/100"
