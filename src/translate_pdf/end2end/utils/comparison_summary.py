from collections.abc import Sequence

import pymupdf

from ..model.comparison_summary_row import ComparisonSummaryRow
from ..model.constant import COMPARISON_PAGE_HEIGHT, COMPARISON_PAGE_WIDTH


def append_run_summary(
    document: pymupdf.Document,
    rows: Sequence[ComparisonSummaryRow],
    *,
    suite_id: int,
    model: str,
    summary: dict[str, object] | None,
) -> None:
    raw_regressions = summary.get("regressions", []) if summary else []
    regressions = (
        {value for value in raw_regressions if isinstance(value, str)}
        if isinstance(raw_regressions, list)
        else set()
    )
    passed = _passing_attempt_count(rows, regressions)
    overall = "PASSED" if passed == len(rows) else "FAILED"
    # Fixed columns and repeated headers keep long batches readable across pages.
    boundaries = (
        24,
        275,
        335,
        415,
        505,
        585,
        680,
        780,
        875,
        965,
        COMPARISON_PAGE_WIDTH - 24,
    )
    headers = (
        "Sample",
        "Repeat",
        "OCR",
        "Translation",
        "PDF",
        "Confidence",
        "Seconds",
        "Tokens",
        "Status",
        "Assessment",
    )
    for offset in range(0, len(rows), 24):
        _append_summary_page(
            document,
            rows,
            regressions,
            offset,
            boundaries,
            headers,
            suite_id,
            model,
            overall,
            passed,
        )


def _passing_attempt_count(
    rows: Sequence[ComparisonSummaryRow], regressions: set[str]
) -> int:
    return sum(row.passed and row.case_name not in regressions for row in rows)


def _append_summary_page(
    document: pymupdf.Document,
    rows: Sequence[ComparisonSummaryRow],
    regressions: set[str],
    offset: int,
    boundaries: tuple[float, ...],
    headers: tuple[str, ...],
    suite_id: int,
    model: str,
    overall: str,
    passed: int,
) -> None:
    page = document.new_page(width=COMPARISON_PAGE_WIDTH, height=COMPARISON_PAGE_HEIGHT)
    _text(
        page,
        pymupdf.Rect(24, 20, COMPARISON_PAGE_WIDTH - 24, 48),
        f"Run summary - suite {suite_id} - {overall}",
        18,
        bold=True,
    )
    _text(page, pymupdf.Rect(24, 54, COMPARISON_PAGE_WIDTH - 24, 73), model, 10)
    _text(
        page,
        pymupdf.Rect(24, 80, COMPARISON_PAGE_WIDTH - 24, 102),
        f"{len(rows)} attempts | {passed} passed | {len(rows) - passed} failed | Scores out of 100",
        11,
    )
    _row(page, 116, headers, boundaries, heading=True)
    for index, row in enumerate(rows[offset : offset + 24]):
        _append_summary_row(page, row, index, boundaries, regressions)
    _text(
        page,
        pymupdf.Rect(24, 765, COMPARISON_PAGE_WIDTH - 24, 792),
        "Excellent: all three scores >=95 and all checks passed. Confidence is the judge's self-assessment. n/a: unavailable.",
        9,
    )


def _append_summary_row(
    page: pymupdf.Page,
    row: ComparisonSummaryRow,
    index: int,
    boundaries: tuple[float, ...],
    regressions: set[str],
) -> None:
    regression = row.case_name in regressions
    status = "PASS" if row.passed and not regression else "FAIL"
    values = (
        row.case_name,
        str(row.iteration),
        _score(row.ocr_score),
        _score(row.quality_score),
        _score(row.pdf_score),
        _score(row.confidence),
        f"{row.seconds:.2f}" if row.seconds is not None else "n/a",
        str(row.tokens) if row.tokens is not None else "n/a",
        status,
        _summary_assessment(row, regression),
    )
    _row(page, 146 + index * 25, values, boundaries, shaded=index % 2 == 0)


def _summary_assessment(row: ComparisonSummaryRow, regression: bool) -> str:
    if not row.has_pdf:
        return "No rendered output"
    if regression:
        return "Baseline regression"
    if not row.passed:
        return "Review failed checks"
    if min(row.quality_score or 0, row.pdf_score or 0, row.ocr_score or 0) >= 95:
        return "Excellent"
    return "Meets quality threshold"


def _row(
    page: pymupdf.Page,
    y: float,
    values: Sequence[str],
    boundaries: tuple[float, ...],
    *,
    heading: bool = False,
    shaded: bool = False,
) -> None:
    if heading:
        background = (0.12, 0.22, 0.34)
    elif shaded:
        background = (0.94, 0.96, 0.98)
    else:
        background = (1, 1, 1)
    color = (1.0, 1.0, 1.0) if heading else (0.12, 0.18, 0.25)
    for index, value in enumerate(values):
        bounds = pymupdf.Rect(
            boundaries[index], y, boundaries[index + 1], y + (30 if heading else 25)
        )
        page.draw_rect(bounds, fill=background, color=(0.8, 0.83, 0.87), width=0.4)
        _text(page, bounds + (5, 7, -4, 0), value, 9, bold=heading, color=color)


def _text(
    page: pymupdf.Page,
    bounds: pymupdf.Rect,
    value: str,
    size: float,
    *,
    bold: bool = False,
    color: tuple[float, float, float] = (0.12, 0.18, 0.25),
) -> None:
    font = "hebo" if bold else "helv"
    while size >= 6:
        fits_width = (
            pymupdf.get_text_length(value, fontname=font, fontsize=size) <= bounds.width
        )
        if (
            fits_width
            and page.insert_textbox(
                bounds, value, fontname=font, fontsize=size, color=color
            )
            >= 0
        ):
            return
        size -= 0.5
    raise ValueError("Summary text does not fit its table cell")


def _score(value: float | None) -> str:
    return f"{value:.1f}" if value is not None else "n/a"
