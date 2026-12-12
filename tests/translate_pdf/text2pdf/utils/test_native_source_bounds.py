from typing import Literal

import pymupdf
import pytest

from translate_pdf.ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from translate_pdf.text2pdf.model.layout_placement import LayoutPlacement
from translate_pdf.text2pdf.model.text2pdf_config import Text2PdfConfig
from translate_pdf.text2pdf.utils.native_source_bounds import (
    align_native_source_bounds,
)

type Alignment = Literal["left", "center", "right", "justify"]


def _placement(
    span_ids: tuple[int, ...], alignment: Alignment = "left"
) -> LayoutPlacement:
    box = BoundingBox(0, 0, 10, 10)
    return LayoutPlacement(
        span_ids, box, (box,), 0, 12, "#000000", "#ffffff", alignment, False, False, 0
    )


def _ocr(*spans: tuple[str, BoundingBox]) -> PageMetadata:
    return PageMetadata(
        1, [TextMetadata(text, "Serif", "10px", box) for text, box in spans]
    )


def _text_page(document: pymupdf.Document) -> pymupdf.Page:
    page = document.new_page(width=300, height=200)
    page.insert_text((20, 30), "Source")
    return page


def test_align_native_source_bounds_needs_a_plain_latin_text_layer() -> None:
    config = Text2PdfConfig()
    ocr = _ocr(("Title", BoundingBox(20, 20, 60, 10)))
    with pymupdf.open() as document:
        blank = document.new_page(width=300, height=200)
        assert align_native_source_bounds(blank, [], ocr, config) is None

        illustrated = _text_page(document)
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 2, 2), False)
        illustrated.insert_image(pymupdf.Rect(0, 0, 10, 10), pixmap=pixmap)
        assert align_native_source_bounds(illustrated, [], ocr, config) is None

        east_asian = _ocr(("漢字", BoundingBox(20, 20, 60, 10)))
        page = _text_page(document)
        assert align_native_source_bounds(page, [], east_asian, config) is None


@pytest.mark.parametrize(
    ("alignment", "expected"),
    [
        ("center", BoundingBox(20, 20, 260, 20)),
        ("right", BoundingBox(20, 20, 180, 20)),
        ("left", BoundingBox(100, 20, 180, 20)),
        ("justify", BoundingBox(100, 20, 180, 20)),
    ],
)
def test_align_native_source_bounds_widens_into_the_free_column(
    alignment: Alignment, expected: BoundingBox
) -> None:
    title = BoundingBox(100, 20, 100, 10)
    ocr = _ocr(
        ("Title", title),
        ("Body", BoundingBox(20, 60, 260, 10)),
        ("  ", BoundingBox(0, 0, 300, 200)),
    )
    with pymupdf.open() as document:
        aligned = align_native_source_bounds(
            _text_page(document),
            [_placement((0,), alignment)],
            ocr,
            Text2PdfConfig(box_padding_rem=0),
        )

    assert aligned is not None
    assert aligned[0].bounding_box == expected
    assert aligned[0].erase_regions == (title,)
    assert aligned[0].font_size == 10


def test_align_native_source_bounds_splits_groups_and_respects_neighbours() -> None:
    left = BoundingBox(20, 20, 60, 10)
    right = BoundingBox(120, 20, 60, 10)
    with pymupdf.open() as document:
        aligned = align_native_source_bounds(
            _text_page(document),
            [_placement((0, 1))],
            _ocr(("Left", left), ("Right", right)),
            Text2PdfConfig(box_padding_rem=0, font_size=8),
        )

    assert aligned is not None
    assert [item.span_ids for item in aligned] == [(0,), (1,)]
    assert [item.bounding_box for item in aligned] == [
        BoundingBox(20, 20, 60, 18),
        BoundingBox(120, 20, 60, 18),
    ]
    assert [item.font_size for item in aligned] == [8, 8]
