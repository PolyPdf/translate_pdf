from translate_pdf.ocr2pdf.model.metadata import TextSpan
from translate_pdf.ocr2pdf.utils.line_spans import merge_line_spans


def _span(text: str, x0: float, x1: float, *, font: str = "Serif") -> TextSpan:
    return {"text": text, "font": font, "size": 10.0, "bbox": (x0, 10.0, x1, 20.0)}


def test_merge_line_spans_joins_words_with_the_dominant_style() -> None:
    line = [
        _span("A", 10, 15, font="Bold"),
        _span(" ", 15, 20),
        _span("sentence ", 20, 70),
        _span("  ", 70, 90),
    ]

    assert merge_line_spans(line) == [
        {"text": "A sentence", "font": "Serif", "size": 10.0, "bbox": (10, 10.0, 70, 20.0)}
    ]


def test_merge_line_spans_keeps_distant_fragments_apart() -> None:
    cells = [_span("Name", 10, 40), _span("Total", 200, 230)]

    assert merge_line_spans(cells) == cells
    assert merge_line_spans([]) == []


def test_merge_line_spans_keeps_the_box_of_a_blank_run() -> None:
    line = [_span(" ", 10, 15), _span(" ", 15, 20)]

    assert merge_line_spans(line) == [
        {"text": "", "font": "Serif", "size": 10.0, "bbox": (10, 10.0, 20, 20.0)}
    ]
