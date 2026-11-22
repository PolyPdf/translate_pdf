from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest
from PIL import ImageFont

from translate_pdf.ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from translate_pdf.shared.document.model.document_type import DocumentType
from translate_pdf.shared.litellm.model.llm_config import LlmConfig
from translate_pdf.text2pdf.model.font_asset import FontAsset
from translate_pdf.text2pdf.model.layout_placement import LayoutPlacement
from translate_pdf.text2pdf.model.lettering_fit import LetteringFit
from translate_pdf.text2pdf.model.lettering_fit_error import LetteringFitError
from translate_pdf.text2pdf.model.page_layout_validation_error import (
    PageLayoutValidationError,
)
from translate_pdf.text2pdf.model.text2pdf_config import Text2PdfConfig
from translate_pdf.text2pdf.utils import visual_lettering
from translate_pdf.translate.model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
)


def _font(path: Path | None = None) -> FontAsset:
    if path is None:
        path = Path(__file__).resolve().parents[4] / "fonts" / "Noto Sans" / "NotoSans-Variable.ttf"
    return FontAsset("Noto Sans", "Regular", path, ImageFont.truetype(path, 20))


def _placement(
    span_id: int = 0,
    *,
    box: BoundingBox | None = None,
    bold: bool = False,
    italic: bool = False,
    rotation: int = 0,
    background: str = "#ffffff",
) -> LayoutPlacement:
    if box is None:
        box = BoundingBox(10, 10, 80, 30)
    return LayoutPlacement(
        (span_id,),
        box,
        (box,),
        0,
        12,
        "#000000",
        background,
        "center",
        bold,
        italic,
        rotation,
    )


def _pages(*texts: str) -> tuple[PageMetadata, TranslatedPageMetadata]:
    sources = [
        TextMetadata(text, "Serif", "10px", BoundingBox(10 + index * 30, 10, 20, 20))
        for index, text in enumerate(texts)
    ]
    translated = [
        TranslatedTextMetadata(
            TextTranslationMetadata(text, f"translated {index}"),
            None,
            "10px",
            source.bounding_box,
        )
        for index, (text, source) in enumerate(zip(texts, sources, strict=True))
    ]
    return PageMetadata(1, sources), TranslatedPageMetadata(1, translated)


def _fit(
    placement: LayoutPlacement,
    config: Text2PdfConfig,
    *,
    mode: str = "planned",
) -> LetteringFit:
    return LetteringFit(placement, config, 0.6, mode, 10)


def test_visual_page_returns_empty_layout_and_handles_layout_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    ocr_page, translated = _pages("one")
    config = Text2PdfConfig()
    fonts = (_font(),)
    monkeypatch.setattr(visual_lettering, "evaluate_page_layout", lambda *args: [])

    empty = visual_lettering.render_visual_page(
        page, ocr_page, translated, config, fonts, DocumentType.MANGA, LlmConfig("layout")
    )
    assert empty == {"placements": [], "requested_placements": [], "fallbacks": []}

    placement = _placement()
    monkeypatch.setattr(
        visual_lettering,
        "evaluate_page_layout",
        lambda *args: (_ for _ in ()).throw(PageLayoutValidationError("bad layout")),
    )
    monkeypatch.setattr(visual_lettering, "build_ocr_layout_fallback", lambda *args: [placement])
    monkeypatch.setattr(visual_lettering, "_fit_lettering", lambda *args, **kwargs: None)

    result = visual_lettering.render_visual_page(
        page, ocr_page, translated, config, fonts, DocumentType.MANGA, LlmConfig("layout")
    )
    assert result["fallbacks"][0] == {"mode": "ocr_boxes", "reason": "bad layout"}
    assert result["fallbacks"][1] == {"span_ids": [0], "mode": "pdf_note"}
    assert result["fonts"][0]["family"] == "Noto Sans"
    document.close()


def test_visual_page_redacts_fitted_placement_and_records_nonplanned_fit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    ocr_page, translated = _pages("one")
    config = Text2PdfConfig(preserve_style=False, background_color="#eeeeee")
    placement = _placement(background="#123456")
    fit = _fit(placement, config, mode="reduced_padding_and_size")
    monkeypatch.setattr(visual_lettering, "evaluate_page_layout", lambda *args: [placement])
    monkeypatch.setattr(visual_lettering, "_fit_lettering", lambda *args, **kwargs: fit)
    inserted: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        visual_lettering,
        "_insert_lettering",
        lambda *args, **kwargs: inserted.append((args, kwargs)) or 10,
    )

    result = visual_lettering.render_visual_page(
        page, ocr_page, translated, config, (_font(),), DocumentType.MANGA, LlmConfig("layout")
    )

    assert inserted
    assert result["placements"][0]["background_color"] == "#123456"
    assert inserted[0][0][4].background_color == "#eeeeee"
    assert result["fallbacks"][0]["mode"] == "reduced_padding_and_size"
    assert page.first_annot is None
    document.close()


def test_visual_page_preserves_failed_and_overlapping_lettering_as_notes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    ocr_page, translated = _pages("one", "two")
    config = Text2PdfConfig()
    first = _placement(0, box=BoundingBox(10, 10, 50, 20))
    second = _placement(1, box=BoundingBox(30, 10, 50, 20))
    monkeypatch.setattr(visual_lettering, "evaluate_page_layout", lambda *args: [first, second])
    fits = iter([_fit(first, config), None])
    monkeypatch.setattr(visual_lettering, "_fit_lettering", lambda *args, **kwargs: next(fits))
    overlap_results = iter([True, False])
    monkeypatch.setattr(
        visual_lettering,
        "overlaps_preserved_lettering",
        lambda placement, notes: next(overlap_results),
    )
    monkeypatch.setattr(
        visual_lettering,
        "_insert_lettering",
        lambda *args, **kwargs: pytest.fail("fitted placements moved to notes"),
    )

    result = visual_lettering.render_visual_page(
        page, ocr_page, translated, config, (_font(),), DocumentType.MANGA, LlmConfig("layout")
    )

    fallbacks = result["fallbacks"]
    assert len(fallbacks) == 2
    assert fallbacks[1]["reason"] == "overlap_with_preserved_lettering"
    assert page.first_annot is not None
    document.close()


def test_rotation_is_removed_before_layout_and_used_for_fit_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    page.set_rotation(90)
    observed_rotation: list[int] = []
    placement = _placement()
    monkeypatch.setattr(
        visual_lettering,
        "evaluate_page_layout",
        lambda target, *args: observed_rotation.append(target.rotation) or [placement],
    )
    fit_kwargs: list[dict[str, object]] = []
    monkeypatch.setattr(
        visual_lettering,
        "_fit_lettering",
        lambda *args, **kwargs: fit_kwargs.append(kwargs) or None,
    )

    visual_lettering.render_visual_page(
        page,
        *_pages("one"),
        Text2PdfConfig(),
        (_font(),),
        DocumentType.MANGA,
        LlmConfig("layout"),
    )

    assert observed_rotation == [0]
    assert fit_kwargs[0]["use_ocr_bounds"] is False
    document.close()


def test_available_font_resolution_and_placement_text(
    tmp_path: Path,
) -> None:
    font = _font()
    assert visual_lettering._available_fonts((font,), None) == (font,)
    assert visual_lettering._available_fonts((font,), "Noto Sans") == (font,)
    assert visual_lettering._available_fonts((font,), font.path.as_posix()) == (font,)
    with pytest.raises(ValueError, match="unavailable"):
        visual_lettering._available_fonts((font,), "Missing Family")

    montserrat_path = Path(__file__).resolve().parents[4] / "fonts" / "Montserrat" / "Montserrat-Variable.ttf"
    resolved = visual_lettering._available_fonts((), montserrat_path.as_posix())
    assert len(resolved) == 1 and resolved[0].family
    different_path = visual_lettering._available_fonts((font,), montserrat_path.as_posix())
    assert len(different_path) == 1 and different_path[0].path == montserrat_path
    with pytest.raises(ValueError, match="unavailable"):
        visual_lettering._available_fonts((font,), str(tmp_path / "missing.ttf"))

    _, translated = _pages("one", "two")
    assert visual_lettering._placement_text(_placement(), translated) == "translated 0"
    assert visual_lettering._placement_text(
        _placement(), TranslatedPageMetadata(1, [translated.text[0], translated.text[1]])
    ) == "translated 0"


def test_fit_lettering_tries_candidates_and_can_fail_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = pymupdf.open()
    page = document.new_page()
    ocr_page, _ = _pages("one")
    placement = _placement()
    config = Text2PdfConfig()
    candidates = [_fit(placement, config), _fit(placement, config, mode="ocr_bounds")]
    monkeypatch.setattr(visual_lettering, "lettering_candidates", lambda *args, **kwargs: iter(candidates))
    inserts = iter([LetteringFitError("too large"), 11])

    def insert(*args, **kwargs):
        value = next(inserts)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(visual_lettering, "_insert_lettering", insert)
    fit = visual_lettering._fit_lettering(
        page, placement, "translated", (_font(),), config, ocr_page, (), use_ocr_bounds=True
    )
    assert fit is not None and fit.actual_font_size == 11

    monkeypatch.setattr(visual_lettering, "_insert_lettering", lambda *args, **kwargs: (_ for _ in ()).throw(LetteringFitError("no fit")))
    assert visual_lettering._fit_lettering(
        page, placement, "translated", (_font(),), config, ocr_page, (), use_ocr_bounds=False
    ) is None
    document.close()


def test_insert_lettering_fit_only_and_validation_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    font = _font()
    placement = _placement()
    config = Text2PdfConfig(box_padding_rem=0)

    fitted_size = visual_lettering._insert_lettering(
        page,
        placement,
        "hello",
        (font,),
        config,
        fit_only=True,
    )
    assert fitted_size > 0

    rotated = _placement(rotation=90)
    rotated_size = visual_lettering._insert_lettering(
        page,
        rotated,
        "hello",
        (font,),
        config,
        fit_only=True,
    )
    assert rotated_size > 0

    with pytest.raises(ValueError, match="minimum_scale"):
        visual_lettering._insert_lettering(
            page,
            placement,
            "hello",
            (font,),
            config,
            minimum_scale=1.1,
            fit_only=True,
        )
    with pytest.raises(LetteringFitError, match="padding"):
        visual_lettering._insert_lettering(
            page,
            placement,
            "hello",
            (font,),
            Text2PdfConfig(box_padding_rem=100),
            fit_only=True,
        )
    with pytest.raises(ValueError, match="does not support"):
        visual_lettering._insert_lettering(page, placement, "😀", (font,), config, fit_only=True)

    observed_rects: list[pymupdf.Rect] = []

    class SmallStory:
        def __init__(self, **kwargs: object) -> None:
            pass

        def fit_scale(self, rect: pymupdf.Rect, **kwargs: object) -> object:
            observed_rects.append(rect)
            return SimpleNamespace(big_enough=False, parameter=1.0)

    monkeypatch.setattr(visual_lettering.pymupdf, "Story", SmallStory)
    with pytest.raises(LetteringFitError, match="cannot fit"):
        visual_lettering._insert_lettering(
            page, rotated, "hello", (font,), config, fit_only=True
        )
    assert observed_rects[0].width == pytest.approx(30)
    assert observed_rects[0].height == pytest.approx(80)

    orphan = SimpleNamespace(parent=None)
    with pytest.raises(ValueError, match="orphan page"):
        visual_lettering._insert_lettering(orphan, placement, "hello", (font,), config)
    document.close()


def test_insert_lettering_applies_styles_and_rejects_overflow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    font = _font()
    placement = _placement(bold=True, italic=True)
    config = Text2PdfConfig(preserve_style=False, text_color="#ff0000")
    inserted: list[tuple[object, ...]] = []
    document = SimpleNamespace(xref_length=lambda: 10)
    page = SimpleNamespace(
        parent=document,
        insert_htmlbox=lambda *args, **kwargs: inserted.append((args, kwargs)) or (1.0, 0.8),
    )
    emphasis: list[dict[str, object]] = []
    monkeypatch.setattr(
        visual_lettering,
        "apply_lettering_emphasis",
        lambda *args, **kwargs: emphasis.append(kwargs),
    )

    size = visual_lettering._insert_lettering(page, placement, "<tag>\nline", (font,), config)

    assert size == pytest.approx(9.6)
    assert emphasis[0]["bold"] is True and emphasis[0]["italic"] is True
    css = inserted[0][1]["css"]
    assert "font-weight: bold" in css and "font-style: italic" in css
    assert inserted[0][0][1] == "<div>&lt;tag&gt;<br>line</div>"
    assert inserted[0][1]["rotate"] == 0

    overflow_page = SimpleNamespace(
        parent=document,
        insert_htmlbox=lambda *args, **kwargs: (-1.0, 1.0),
    )
    with pytest.raises(LetteringFitError, match="cannot fit"):
        visual_lettering._insert_lettering(overflow_page, placement, "text", (font,), config)


def test_rgb_conversion() -> None:
    assert visual_lettering._rgb("#804020") == pytest.approx((128 / 255, 64 / 255, 32 / 255))
