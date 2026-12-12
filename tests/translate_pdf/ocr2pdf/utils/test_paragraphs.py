import pytest

from translate_pdf.ocr2pdf.model.metadata import TextSpan
from translate_pdf.ocr2pdf.utils.paragraphs import has_wide_characters, join_paragraphs


def _span(
    text: str,
    y: float = 10,
    *,
    x0: float = 10,
    x1: float = 200,
    size: float = 10,
    font: str = "Serif",
) -> TextSpan:
    return {"text": text, "font": font, "size": size, "bbox": (x0, y, x1, y + size)}


def _texts(spans: list[TextSpan]) -> list[str]:
    return [span["text"] for span in spans]


def test_has_wide_characters_detects_east_asian_text() -> None:
    assert has_wide_characters("word 漢")
    assert not has_wide_characters("word")


def test_join_paragraphs_leaves_east_asian_and_blank_pages_alone() -> None:
    columns = [[_span("漢")], [_span("字", 22)]]

    assert join_paragraphs(columns) == [columns[0][0], columns[1][0]]
    assert join_paragraphs([]) == []
    assert join_paragraphs([[_span("  ")]]) == []


def test_join_paragraphs_ends_a_paragraph_at_a_short_line() -> None:
    block = [
        _span("A first line that fills."),
        _span("Then it ends.", 22, x1=80),
        _span("A second paragraph starts.", 34),
    ]

    paragraphs = join_paragraphs([block])

    assert _texts(paragraphs) == [
        "A first line that fills. Then it ends.",
        "A second paragraph starts.",
    ]
    assert paragraphs[0]["bbox"] == (10, 10, 200, 32)


def test_join_paragraphs_joins_blocks_only_mid_sentence() -> None:
    wrapped = [[_span("this sentence wraps onto")], [_span("the next line.", 22)]]
    dialogue = [[_span("Where are you going?")], [_span("home.", 22)]]

    assert _texts(join_paragraphs(wrapped)) == [
        "this sentence wraps onto the next line."
    ]
    assert _texts(join_paragraphs(dialogue)) == ["Where are you going?", "home."]


def test_join_paragraphs_rejoins_a_row_split_by_justification() -> None:
    block = [_span("Justified words", x1=80), _span("split apart", x0=95, x1=170)]

    paragraphs = join_paragraphs([block])

    assert _texts(paragraphs) == ["Justified words split apart"]
    assert paragraphs[0]["bbox"] == (10, 10, 170, 20)


@pytest.mark.parametrize(
    "row",
    [
        _span("in another font.", 22, font="Sans"),
        _span("in a larger size.", 22, size=14),
        _span("far below the first.", 50),
        _span("above the first row.", -30),
        _span("indented from the margin.", 22, x0=30),
        _span("beside the first column.", 22, x0=-100, x1=0),
        _span("a) a list entry.", 22),
    ],
)
def test_join_paragraphs_keeps_unrelated_rows_apart(row: TextSpan) -> None:
    first = _span("this sentence wraps onto")

    assert join_paragraphs([[first], [row]]) == [first, row]


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("this word is hyphen­", "ated here.", "this word is hyphenated here."),
        ("this word is hyphen-", "ated here.", "this word is hyphenated here."),
        ("we count from 1-", "to ten.", "we count from 1- to ten."),
    ],
)
def test_join_paragraphs_repairs_split_words(
    first: str, second: str, expected: str
) -> None:
    block = [_span(first), _span(second, 22)]

    assert _texts(join_paragraphs([block])) == [expected]
