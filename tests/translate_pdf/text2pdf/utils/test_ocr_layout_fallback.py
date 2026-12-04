from pathlib import Path

import pymupdf
import pytest
from PIL import ImageFont

from translate_pdf.ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from translate_pdf.text2pdf.model.font_asset import FontAsset
from translate_pdf.text2pdf.model.text2pdf_config import Text2PdfConfig
from translate_pdf.text2pdf.utils import ocr_layout_fallback as fallback
from translate_pdf.text2pdf.utils.background_color import sample_background_color
from translate_pdf.translate.model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
)


class FakePixmap:
    def __init__(self, width: int, height: int, color: tuple[int, int, int]) -> None:
        self.width = width
        self.height = height
        self.stride = width * 3
        self.samples = bytes(color * (width * height))


class FakePage:
    def __init__(self, rect: pymupdf.Rect, pixmap: FakePixmap) -> None:
        self.rect = rect
        self.pixmap = pixmap
        self.clips: list[pymupdf.Rect] = []

    def get_pixmap(
        self,
        *,
        clip: pymupdf.Rect,
        dpi: int,
        colorspace: object,
        alpha: bool,
        annots: bool,
    ) -> FakePixmap:
        self.clips.append(clip)
        return self.pixmap


def _font() -> FontAsset:
    path = Path(__file__).resolve().parents[4] / "fonts" / "Noto Sans" / "NotoSans-Variable.ttf"
    return FontAsset("Noto Sans", "Regular", path, ImageFont.truetype(path, 20))


def _pages(
    source_text: str = "hello",
    translated_text: str = "hola",
    box: BoundingBox | None = None,
    font_size: str = "13.5pt",
) -> tuple[PageMetadata, TranslatedPageMetadata]:
    if box is None:
        box = BoundingBox(1, 2, 20, 10)
    return (
        PageMetadata(1, [TextMetadata(source_text, "Serif", font_size, box)]),
        TranslatedPageMetadata(
            1,
            [TranslatedTextMetadata(TextTranslationMetadata(source_text, translated_text), None, font_size, box)],
        ),
    )


def test_fallback_uses_ocr_bounds_and_samples_border_background() -> None:
    page = FakePage(pymupdf.Rect(0, 0, 100, 100), FakePixmap(10, 10, (240, 240, 240)))
    ocr_page, translated_page = _pages()

    placements = fallback.build_ocr_layout_fallback(
        page,
        ocr_page,
        translated_page,
        (_font(),),
        Text2PdfConfig(preserve_style=True),
    )

    placement = placements[0]
    assert placement.bounding_box == BoundingBox(1, 2, 20, 10)
    assert placement.font_size == 13.5
    assert placement.background_color == "#f0f0f0"
    assert placement.text_color == "#000000"
    assert page.clips


def test_fallback_clips_to_page_and_uses_configured_colors_without_style() -> None:
    page = FakePage(pymupdf.Rect(0, 0, 100, 100), FakePixmap(1, 1, (0, 0, 0)))
    ocr_page, translated_page = _pages(box=BoundingBox(-5, 5, 20, 10), font_size="0px")

    placement = fallback.build_ocr_layout_fallback(
        page,
        ocr_page,
        translated_page,
        (_font(),),
        Text2PdfConfig(
            preserve_style=False,
            background_color="#123456",
            text_color="#abcdef",
        ),
    )[0]

    assert placement.bounding_box == BoundingBox(0, 5, 15, 10)
    assert placement.background_color == "#123456"
    assert placement.text_color == "#abcdef"
    assert placement.font_size == 12


def test_fallback_skips_empty_text_and_rejects_outside_or_mismatched_spans() -> None:
    page = FakePage(pymupdf.Rect(0, 0, 100, 100), FakePixmap(2, 2, (255, 255, 255)))
    ocr_page, translated_page = _pages(" ", " ")
    assert fallback.build_ocr_layout_fallback(
        page, ocr_page, translated_page, (), Text2PdfConfig()
    ) == []

    outside, translated = _pages(box=BoundingBox(200, 200, 10, 10))
    fonts = (_font(),)
    config = Text2PdfConfig()
    with pytest.raises(ValueError, match="out-of-page"):
        fallback.build_ocr_layout_fallback(page, outside, translated, fonts, config)

    mismatched_page = PageMetadata(1, [])
    with pytest.raises(ValueError):
        fallback.build_ocr_layout_fallback(
            page,
            mismatched_page,
            translated_page,
            fonts,
            config,
        )


def test_font_size_and_background_color_helpers() -> None:
    assert fallback._read_font_size(" 14.25px ") == 14.25
    assert fallback._read_font_size("12 pt") == 12
    assert fallback._read_font_size("0px") == 12
    assert fallback._read_font_size("invalid") == 12
    assert sample_background_color(
        FakePage(pymupdf.Rect(0, 0, 1, 1), FakePixmap(0, 2, (0, 0, 0))),
        pymupdf.Rect(0, 0, 1, 1),
    ) == "#ffffff"
    assert fallback._luminance("#ffffff") > 0.5
    assert fallback._luminance("#000000") == 0
    assert sample_background_color(
        FakePage(pymupdf.Rect(0, 0, 1, 1), FakePixmap(1, 1, (0, 0, 0))),
        pymupdf.Rect(2, 2, 3, 3),
    ) == "#ffffff"
