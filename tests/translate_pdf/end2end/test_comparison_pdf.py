import pymupdf
import pytest

from translate_pdf.end2end.model.comparison_entry import ComparisonEntry
from translate_pdf.end2end.model.comparison_summary_row import ComparisonSummaryRow
from translate_pdf.end2end.utils import comparison_pdf
from translate_pdf.end2end.utils.comparison_pdf import (
    _label,
    _open_pdf,
    _score,
    render_comparison_pdf,
)
from translate_pdf.end2end.utils.comparison_summary import _text, append_run_summary

from .helpers import make_pdf


def _entry(
    case: str,
    *,
    source: bytes | None = None,
    translated: bytes | None = None,
    no_output: bool = False,
    passed: bool = True,
    quality: float | None = 98,
    pdf_score: float | None = 97,
) -> ComparisonEntry:
    return ComparisonEntry(
        case,
        1,
        source if source is not None else make_pdf(("Source text",)),
        None if no_output else translated if translated is not None else make_pdf(("Translated text",)),
        quality,
        pdf_score,
        passed,
        99,
        90,
        1.5,
        120,
    )


def test_render_comparison_pdf_pairs_pages_and_appends_summary() -> None:
    entries = [
        _entry("content", passed=True),
        _entry("missing", source=make_pdf(("source", "second")), no_output=True, passed=False, quality=None, pdf_score=None),
        _entry("invalid-source", source=b"invalid", translated=make_pdf(("",)), passed=False),
        _entry("page-gap", source=make_pdf(("source",)), translated=make_pdf(("translated", "extra"))),
    ]
    output = render_comparison_pdf(
        entries,
        suite_id=5,
        model="test-model",
        summary={"passed": False, "regressions": ["page-gap"]},
    )
    with pymupdf.open(stream=output.content, filetype="pdf") as document:
        assert document.page_count == 7
        assert "Suite 5" in document[0].get_text()
        assert "PDF not produced" in document[1].get_text()
        assert "Page unavailable" in document[3].get_text()
        assert "Run summary" in document[-1].get_text()
        assert document.metadata["title"] == "End-to-end comparison - suite 5"
    assert output.page_count == 7


def test_render_comparison_pdf_rejects_empty_attempts() -> None:
    with pytest.raises(ValueError, match="at least one"):
        render_comparison_pdf([], suite_id=1, model="model")


def test_open_pdf_handles_null_invalid_empty_and_password_protected_pdfs() -> None:
    assert _open_pdf(None) is None
    assert _open_pdf(b"bad") is None
    valid = _open_pdf(make_pdf())
    assert valid is not None
    valid.close()


def test_comparison_label_and_summary_text_fit_or_raise() -> None:
    with pymupdf.open() as document:
        page = document.new_page()
        _label(page, pymupdf.Rect(20, 20, 400, 60), "short", size=10)
        with pytest.raises(ValueError, match="label does not fit"):
            _label(page, pymupdf.Rect(0, 0, 1, 1), "a very long string", size=12)
        _text(page, pymupdf.Rect(20, 80, 300, 110), "short text", 10)
        with pytest.raises(ValueError, match="Summary text"):
            _text(page, pymupdf.Rect(0, 0, 1, 1), "x" * 1000, 9)


def test_summary_table_covers_assessments_regressions_and_pagination() -> None:
    rows = [
        ComparisonSummaryRow("no-output", 1, 100, 100, 100, None, None, None, True, False),
        ComparisonSummaryRow("regression", 1, 99, 99, 99, 80, 4.2, 20, True, True),
        ComparisonSummaryRow("failed", 1, 90, 90, 90, 70, 2.1, 10, False, True),
        ComparisonSummaryRow("excellent", 1, 98, 99, 100, 90, 1.2, 42, True, True),
        ComparisonSummaryRow("threshold", 1, 94, 92, 91, None, None, None, True, True),
        ComparisonSummaryRow("unknown", 1, None, None, None, None, None, None, True, True),
    ]
    with pymupdf.open() as document:
        append_run_summary(
            document,
            rows,
            suite_id=4,
            model="model",
            summary={"regressions": ["regression", 3]},
        )
        page_text = document[0].get_text()
        assert "FAILED" in page_text
        assert "No rendered output" in page_text
        assert "Baseline regression" in page_text
        assert "Review failed checks" in page_text
        assert "Excellent" in page_text
        assert "Meets quality threshold" in page_text
        assert "n/a" in page_text

    long_rows = [
        ComparisonSummaryRow(f"case-{index}", 1, 100, 100, 100, 100, 1, 10, True, True)
        for index in range(25)
    ]
    with pymupdf.open() as document:
        append_run_summary(document, long_rows, suite_id=8, model="model", summary={"regressions": "bad"})
        assert document.page_count == 2
        assert "case-24" in document[1].get_text()

    with pymupdf.open() as document:
        append_run_summary(document, [], suite_id=9, model="model", summary=None)
        assert document.page_count == 0


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, "not evaluated"), (96.25, "96.2/100")],
)
def test_comparison_score_labels(value: float | None, expected: str) -> None:
    assert _score(value) == expected


def test_internal_open_failure_branch_for_password(monkeypatch: pytest.MonkeyPatch) -> None:
    class PasswordDocument:
        def __init__(self, needs_pass: bool, repaired: bool, page_count: int) -> None:
            self.needs_pass = needs_pass
            self.is_repaired = repaired
            self.page_count = page_count
            self.closed = False

        def close(self) -> None:
            self.closed = True

    for needs_pass, repaired, count in (
        (True, False, 1),
        (False, True, 1),
        (False, False, 0),
    ):
        document = PasswordDocument(needs_pass, repaired, count)
        monkeypatch.setattr(
            comparison_pdf.pymupdf,
            "open",
            lambda _document=document, **kwargs: _document,
        )
        assert comparison_pdf._open_pdf(b"closed") is None
        assert document.closed is True
