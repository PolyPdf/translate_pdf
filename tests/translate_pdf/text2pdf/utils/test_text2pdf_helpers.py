from pathlib import Path
from re import search

import pymupdf
import pytest

from translate_pdf.ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from translate_pdf.text2pdf.model.font_asset import FontAsset
from translate_pdf.text2pdf.model.layout_placement import LayoutPlacement
from translate_pdf.text2pdf.model.text2pdf_config import Text2PdfConfig
from translate_pdf.text2pdf.utils import font_coverage, lettering_fit, lettering_style


def _placement(box: BoundingBox | None = None, *, ids: tuple[int, ...] = (0,)) -> LayoutPlacement:
    bounds = box or BoundingBox(10, 10, 20, 10)
    return LayoutPlacement(
        span_ids=ids,
        bounding_box=bounds,
        erase_regions=(bounds,),
        font_index=0,
        font_size=12,
        text_color="#000000",
        background_color="#ffffff",
        alignment="center",
        bold=False,
        italic=False,
        rotation=0,
    )


def test_font_coverage_and_layout_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakePdfFont:
        def __init__(self, glyphs: set[int]) -> None:
            self.glyphs = glyphs

        def has_glyph(self, codepoint: int) -> bool:
            return codepoint in self.glyphs

    latin = FontAsset(
        "latin", "regular", Path("latin.ttf"), metrics=FakePdfFont({ord("a")})
    )
    kana = FontAsset(
        "kana", "regular", Path("kana.ttf"), metrics=FakePdfFont({ord("あ")})
    )
    fonts = (latin, kana)
    monkeypatch.setattr(FontAsset, "pdf_font", property(lambda self: self.metrics))
    controls = "\u200d\u034f\ufe0f\U000e0100"
    coverage = font_coverage.build_font_coverage(
        fonts,
        {1: "aあ", 2: "   ", 3: "z", 4: f"a{controls}", 5: "a", 6: "あ"},
    )
    assert coverage == {
        1: (0, 1),
        2: (0, 1),
        3: (0, 1),
        4: (0, 1),
        5: (0, 1),
        6: (1, 0),
    }
    assert font_coverage.missing_glyph_codepoints(fonts, f"aあz{controls}") == (
        ord("z"),
    )
    assert font_coverage.replace_unsupported_glyphs(fonts, f"aあz{controls}") == (
        f"aあ?{controls}",
        (ord("z"),),
    )
    assert font_coverage.replace_unsupported_glyphs(fonts, f"aあ{controls}") == (
        f"aあ{controls}",
        (),
    )
    assert font_coverage.missing_glyph_codepoints((), "a") == (ord("a"),)
    assert font_coverage.replace_unsupported_glyphs((), "a") == ("?", (ord("a"),))
    with pytest.raises(ValueError, match="available font"):
        font_coverage.build_font_coverage((), {1: "a"})
    assert font_coverage.build_font_coverage((), {}) == {}

    placements = [_placement(ids=(1, 2))]
    with pytest.raises(ValueError, match="fontIndex"):
        font_coverage.validate_layout_font_coverage(placements, {1: (0,), 2: ()})
    font_coverage.validate_layout_font_coverage([_placement()], {0: (0,)})


def test_lettering_candidates_and_overlap_detection() -> None:
    placement = _placement()
    page = PageMetadata(
        1,
        [TextMetadata("x", None, "12px", BoundingBox(15, 15, 6, 5))],
    )
    page_bounds = pymupdf.Rect(0, 0, 100, 100)
    config = Text2PdfConfig(box_padding_rem=0.5)
    assert len(list(lettering_fit.lettering_candidates(placement, page, page_bounds, config, (), use_ocr_bounds=False))) == 2
    candidates = list(
        lettering_fit.lettering_candidates(
            placement, page, page_bounds, config, (), use_ocr_bounds=True
        )
    )
    assert [candidate.mode for candidate in candidates] == [
        "planned",
        "reduced_padding_and_size",
        "ocr_bounds",
    ]
    assert candidates[2].placement.bounding_box == BoundingBox(15, 15, 6, 5)
    assert len(list(lettering_fit.lettering_candidates(
        placement,
        page,
        page_bounds,
        config,
        (BoundingBox(15, 15, 6, 5),),
        use_ocr_bounds=True,
    ))) == 2
    invalid_page = PageMetadata(
        1, [TextMetadata("x", None, "12px", BoundingBox(2, 2, 0, 5))]
    )
    assert len(list(lettering_fit.lettering_candidates(
        placement, invalid_page, page_bounds, config, (), use_ocr_bounds=True
    ))) == 2
    outside_page = PageMetadata(
        1, [TextMetadata("x", None, "12px", BoundingBox(200, 200, 4, 4))]
    )
    assert len(list(lettering_fit.lettering_candidates(
        placement, outside_page, page_bounds, config, (), use_ocr_bounds=True
    ))) == 2
    preserved = _placement(BoundingBox(12, 12, 2, 2))
    assert lettering_fit.overlaps_preserved_lettering(placement, [preserved])
    assert not lettering_fit.overlaps_preserved_lettering(placement, [])


def test_lettering_style_skips_unmodified_and_non_text_forms() -> None:
    class FakeDocument:
        def __init__(self, streams: dict[int, bytes], subtypes: dict[int, tuple[str, str]]) -> None:
            self.streams = streams
            self.subtypes = subtypes
            self.updated: dict[int, bytes] = {}

        def xref_length(self) -> int:
            return max(self.streams, default=0) + 1

        def xref_get_key(self, xref: int, key: str) -> tuple[str, str]:
            return self.subtypes.get(xref, ("name", "/Image"))

        def xref_stream(self, xref: int) -> bytes:
            return self.streams[xref]

        def update_stream(self, xref: int, stream: bytes) -> None:
            self.updated[xref] = stream

    document = FakeDocument(
        {1: b"BT 1 0 0 1 2 3 Tm ET", 2: b"q Q", 3: b"BT 1 0 0 1 2 3 Tm ET"},
        {1: ("name", "/Image"), 2: ("name", "/Form"), 3: ("name", "/Form")},
    )
    lettering_style.apply_lettering_emphasis(
        document, 1, bold=False, italic=False, font_size=12, color=(0, 0, 0)
    )
    assert document.updated == {}
    lettering_style.apply_lettering_emphasis(
        document, 1, bold=True, italic=True, font_size=12, color=(0.1, 0.2, 0.3)
    )
    assert document.updated[3].startswith(b"q 0.1 0.2 0.3 RG 0.24 w")
    assert b"1 0 0.2 1 2 3 Tm" in document.updated[3]
    match = search(rb"([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+Tm", document.updated[3])
    assert match is not None
    assert lettering_style._shear_text_matrix(match).endswith(b"Tm")
