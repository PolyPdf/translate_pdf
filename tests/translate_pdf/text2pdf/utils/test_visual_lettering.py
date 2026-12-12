from dataclasses import replace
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
    monkeypatch.setattr(visual_lettering, "evaluate_page_layout", lambda *args, **kwargs: [])

    empty = visual_lettering.render_visual_page(
        page, ocr_page, translated, config, fonts, DocumentType.MANGA, LlmConfig("layout")
    )
    assert empty == {"placements": [], "requested_placements": [], "fallbacks": []}

    placement = _placement()
    monkeypatch.setattr(
        visual_lettering,
        "evaluate_page_layout",
        lambda *args, **kwargs: (_ for _ in ()).throw(PageLayoutValidationError("bad layout")),
    )
    monkeypatch.setattr(visual_lettering, "build_ocr_layout_fallback", lambda *args: [placement])
    monkeypatch.setattr(visual_lettering, "_fit_lettering", lambda *args, **kwargs: None)

    result = visual_lettering.render_visual_page(
        page, ocr_page, translated, config, fonts, DocumentType.MANGA, LlmConfig("layout")
    )
    assert result["fallbacks"][0] == {"mode": "ocr_boxes", "reason": "bad layout"}
    assert result["fallbacks"][1] == {
        "span_ids": [0],
        "mode": "compact",
        "font_size": 12.0,
        "padding_rem": 0.0,
    }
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
    monkeypatch.setattr(visual_lettering, "evaluate_page_layout", lambda *args, **kwargs: [placement])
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
    monkeypatch.setattr(visual_lettering, "evaluate_page_layout", lambda *args, **kwargs: [first, second])
    fits = iter([_fit(first, config), None])
    monkeypatch.setattr(visual_lettering, "_fit_lettering", lambda *args, **kwargs: next(fits))
    monkeypatch.setattr(visual_lettering, "_fit_compact_lettering", lambda *args, **kwargs: None)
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
    assert fallbacks[0]["mode"] == "source_preserved"
    assert fallbacks[1]["reason"] == "overlap_with_preserved_lettering"
    assert fallbacks[1]["mode"] == "source_preserved"
    assert page.first_annot is None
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
        lambda target, *args, **kwargs: observed_rotation.append(target.rotation) or [placement],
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


def test_font_fallback_chain_keeps_preferred_fonts_first() -> None:
    primary = _font()
    montserrat_path = (
        Path(__file__).resolve().parents[4]
        / "fonts"
        / "Montserrat"
        / "Montserrat-Variable.ttf"
    )
    fallback = FontAsset(
        "Montserrat", "Regular", montserrat_path, ImageFont.truetype(montserrat_path, 20)
    )

    assert visual_lettering._font_fallback_chain((primary, fallback), (fallback,)) == (
        fallback,
        primary,
    )
    assert visual_lettering._font_fallback_chain((primary, fallback), (primary,)) == (
        primary,
        fallback,
    )
    assert visual_lettering._font_fallback_chain((primary,), ()) == (primary,)


def test_vertical_lettering_checks_glyph_fallbacks_with_space_separator() -> None:
    _, translated = _pages("one", "two")
    placement = replace(_placement(), span_ids=(0, 1))
    fit = _fit(placement, Text2PdfConfig())

    assert visual_lettering._font_glyph_fallbacks(
        [fit], translated, (_font(),), 1, "native_vertical_columns"
    ) == []


def test_visual_page_records_unavailable_glyph_fallback(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    ocr_page, translated = _pages("one")
    unsupported_text = "translated \U0010ffff"
    translated_span = TranslatedTextMetadata(
        TextTranslationMetadata("one", unsupported_text),
        None,
        "10px",
        translated.text[0].bounding_box,
    )
    translated_page = TranslatedPageMetadata(1, [translated_span])
    placement = _placement()
    fit = _fit(placement, Text2PdfConfig())
    fonts = (_font(),)
    inserted: list[tuple[object, ...]] = []

    monkeypatch.setattr(
        visual_lettering,
        "_select_page_layout",
        lambda *args, **kwargs: ([placement], "visual", None),
    )
    monkeypatch.setattr(
        visual_lettering,
        "_refine_page_layout",
        lambda *args, **kwargs: ([placement], "visual", {}),
    )
    monkeypatch.setattr(visual_lettering, "_fit_lettering", lambda *args, **kwargs: fit)
    monkeypatch.setattr(visual_lettering, "_erase_source_lettering", lambda *args: None)
    monkeypatch.setattr(
        visual_lettering,
        "_insert_lettering",
        lambda *args, **kwargs: inserted.append((args, kwargs)) or 12,
    )

    result = visual_lettering.render_visual_page(
        page,
        ocr_page,
        translated_page,
        Text2PdfConfig(),
        fonts,
        DocumentType.MANGA,
        LlmConfig("layout"),
    )

    assert result["fallbacks"] == [
        {
            "mode": "replacement_glyph",
            "span_ids": [0],
            "codepoints": ["U+10FFFF"],
            "replacement": "?",
        }
    ]
    assert inserted
    assert "U+10FFFF" in caplog.text
    assert unsupported_text not in caplog.text
    document.close()


def test_lettering_uses_font_stack_and_archives_every_font() -> None:
    primary_path = (
        Path(__file__).resolve().parents[4]
        / "fonts"
        / "Montserrat"
        / "Montserrat-Variable.ttf"
    )
    fallback_path = (
        Path(__file__).resolve().parents[4]
        / "fonts"
        / "Noto Sans JP"
        / "NotoSansJP-Variable.ttf"
    )
    fonts = (
        FontAsset(
            "Montserrat", "Regular", primary_path, ImageFont.truetype(primary_path, 20)
        ),
        FontAsset(
            "Noto Sans JP", "Regular", fallback_path, ImageFont.truetype(fallback_path, 20)
        ),
    )
    inserted: list[tuple[tuple[object, ...], dict[str, object]]] = []
    document = SimpleNamespace(xref_length=lambda: 10)
    page = SimpleNamespace(
        parent=document,
        insert_htmlbox=lambda *args, **kwargs: inserted.append((args, kwargs))
        or (1.0, 1.0),
    )

    size = visual_lettering._insert_lettering(
        page,
        _placement(),
        "Mixed あ \U0010ffff",
        fonts,
        Text2PdfConfig(box_padding_rem=0),
    )

    assert size == 12
    assert inserted[0][0][1] == "<div>Mixed あ ?</div>"
    assert "font-family: Lettering0, Lettering1" in inserted[0][1]["css"]
    archive = inserted[0][1]["archive"]
    assert isinstance(archive, pymupdf.Archive)
    assert archive.has_entry("font-0/Montserrat-Variable.ttf")
    assert archive.has_entry("font-1/NotoSansJP-Variable.ttf")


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
    assert len(resolved) == 1
    assert resolved[0].family
    different_path = visual_lettering._available_fonts((font,), montserrat_path.as_posix())
    assert len(different_path) == 1
    assert different_path[0].path == montserrat_path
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
    assert fit is not None
    assert fit.actual_font_size == 11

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
    replacement_size = visual_lettering._insert_lettering(
        page, placement, "😀", (font,), config, fit_only=True
    )
    assert replacement_size > 0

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
    assert emphasis[0]["bold"] is True
    assert emphasis[0]["italic"] is True
    css = inserted[0][1]["css"]
    assert "font-weight: bold" in css
    assert "font-style: italic" in css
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


def test_layout_refinement_routes_all_supported_modes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    ocr, translated = _pages("one")
    placement = _placement()
    config = Text2PdfConfig()
    fonts = (_font(),)

    unchanged, source, enclosures = visual_lettering._refine_page_layout(
        page, ocr, translated, [placement], config, fonts, "text", original_rotation=0
    )
    assert unchanged == [placement]
    assert source == "text"
    assert enclosures == {}
    assert visual_lettering._align_page_erasure(page, [placement], ocr, "other", 0) == [placement]
    assert visual_lettering._page_enclosures(page, [placement], "other") == {}

    monkeypatch.setattr(visual_lettering, "measured_scan_layout", lambda *args: [placement])
    monkeypatch.setattr(visual_lettering, "_all_placements_fit", lambda *args: True)
    assert visual_lettering._refine_scan_layout(
        page, ocr, translated, [placement], config, fonts, "visual", 0
    ) == ([placement], "measured_scan_rows")
    assert visual_lettering._refine_scan_layout(
        page, ocr, translated, [placement], config, fonts, "visual", 90
    ) == ([placement], "visual")

    monkeypatch.setattr(visual_lettering, "native_vertical_columns", lambda *args: [placement])
    assert visual_lettering._apply_vertical_layout(
        page, ocr, translated, [placement], config, fonts, "visual"
    ) == ([placement], "native_vertical_columns")
    monkeypatch.setattr(visual_lettering, "native_vertical_columns", lambda *args: None)
    sizes: list[object] = []
    monkeypatch.setattr(
        visual_lettering,
        "size_visual_placements",
        lambda *args: sizes.append(args) or [placement],
    )
    assert visual_lettering._apply_vertical_layout(
        page, ocr, translated, [placement], config, fonts, "visual"
    ) == ([placement], "visual")
    assert sizes
    assert visual_lettering._apply_vertical_layout(
        page, ocr, translated, [placement], Text2PdfConfig(font_size=20), fonts, "visual"
    ) == ([placement], "visual")
    document.close()


def test_layout_selection_fit_checks_and_response_limit_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    ocr, translated = _pages("one")
    placement = _placement()
    config = Text2PdfConfig()
    fonts = (_font(),)
    monkeypatch.setattr(visual_lettering, "build_native_text_layout", lambda *args: [placement])
    assert visual_lettering._select_page_layout(
        page, ocr, translated, config, fonts, DocumentType.MANGA, LlmConfig("m"),
        original_rotation=0, layout_cache_enabled=True,
    ) == ([placement], "native_text", None)

    monkeypatch.setattr(visual_lettering, "build_native_text_layout", lambda *args: None)
    monkeypatch.setattr(
        visual_lettering,
        "evaluate_page_layout",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            visual_lettering.PageLayoutResponseLimitError("too many tokens")
        ),
    )
    monkeypatch.setattr(visual_lettering, "build_ocr_layout_fallback", lambda *args: [placement])
    assert visual_lettering._select_page_layout(
        page, ocr, translated, config, fonts, DocumentType.MANGA, LlmConfig("m"),
        original_rotation=90, layout_cache_enabled=False,
    ) == ([placement], "ocr_boxes", "too many tokens")

    monkeypatch.setattr(visual_lettering, "_insert_lettering", lambda *args, **kwargs: 12)
    assert visual_lettering._all_placements_fit(page, [placement], translated, fonts, config)
    monkeypatch.setattr(
        visual_lettering,
        "_insert_lettering",
        lambda *args, **kwargs: (_ for _ in ()).throw(LetteringFitError("no room")),
    )
    assert not visual_lettering._all_placements_fit(page, [placement], translated, fonts, config)
    document.close()


def test_fit_helpers_record_placements_and_preserve_overlaps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    ocr, translated = _pages("one", "two")
    config = Text2PdfConfig()
    first, second = _placement(0), _placement(1)
    first_fit = _fit(first, config)
    enclosure_fit = _fit(second, config, mode="enclosure")
    monkeypatch.setattr(visual_lettering, "_fit_lettering", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        visual_lettering, "_fit_enclosure", lambda *args: enclosure_fit
    )
    assert visual_lettering._fit_page_placement(
        page, second, 1, [first, second], (_font(),), config, ocr, translated, "\n",
        [BoundingBox(5, 5, 50, 20)], use_ocr_bounds=True,
    ) is enclosure_fit

    fitted: list[LetteringFit] = []
    preserved: list[LayoutPlacement] = []
    fallbacks: list[dict[str, object]] = []
    visual_lettering._record_placement_fit(
        None, first, 1, fitted, preserved, fallbacks
    )
    visual_lettering._record_placement_fit(
        first_fit, first, 1, fitted, preserved, fallbacks
    )
    visual_lettering._record_placement_fit(
        _fit(second, config, mode="reduced_padding_and_size"),
        second,
        1,
        fitted,
        preserved,
        fallbacks,
    )
    assert preserved == [first]
    assert fallbacks[-1]["mode"] == "reduced_padding_and_size"

    conflicts = iter([True, True, False])
    monkeypatch.setattr(
        visual_lettering,
        "overlaps_preserved_lettering",
        lambda *args: next(conflicts),
    )
    kept, overlap_fallbacks = visual_lettering._preserve_overlapping_placements(
        [first_fit, enclosure_fit], [first], [], 1
    )
    assert kept == []
    assert len(overlap_fallbacks) == 2
    document.close()


def test_enclosure_fitting_and_compact_fallback_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    placement = _placement()
    config = Text2PdfConfig(box_padding_rem=0.2)
    fitting_calls: list[Text2PdfConfig] = []
    original_fit_enclosure_padding = visual_lettering._fit_enclosure_padding

    def full_fit(*args):
        fitting_calls.append(args[5])
        return _fit(args[1], args[5], mode="enclosure"), 12

    monkeypatch.setattr(visual_lettering, "_fit_enclosure_padding", full_fit)
    assert visual_lettering._fit_enclosure(
        page, placement, [BoundingBox(10, 10, 70, 30)], "hello", (_font(),), config, None
    ) is not None
    assert len(fitting_calls) == 1

    monkeypatch.setattr(visual_lettering, "_fit_enclosure_padding", lambda *args: (None, 0))
    assert visual_lettering._fit_enclosure(
        page, placement, [BoundingBox(10, 10, 70, 30)], "hello", (_font(),), config, None
    ) is None
    monkeypatch.setattr(
        visual_lettering,
        "_fit_enclosure_padding",
        original_fit_enclosure_padding,
    )
    assert visual_lettering._fit_enclosure_padding(
        page, placement, [], "hello", (_font(),), config, 0.5, 12, None, 0
    ) == (None, 0)

    original_fit_enclosure_box = visual_lettering._fit_enclosure_box
    values = iter([None, 9, 7, 12])
    monkeypatch.setattr(visual_lettering, "_fit_enclosure_box", lambda *args: next(values))
    result, size = visual_lettering._fit_enclosure_padding(
        page,
        placement,
            [
                BoundingBox(10, 10, 20, 10),
                BoundingBox(10, 10, 30, 15),
                BoundingBox(10, 10, 35, 18),
                BoundingBox(10, 10, 40, 20),
            ],
        "hello",
        (_font(),),
        config,
        0.5,
        12,
        None,
        0,
    )
    assert result is not None
    assert size == 12

    monkeypatch.setattr(
        visual_lettering,
        "_fit_enclosure_box",
        original_fit_enclosure_box,
    )
    monkeypatch.setattr(visual_lettering, "_insert_lettering", lambda *args, **kwargs: 10)
    assert visual_lettering._fit_enclosure_box(
        page, placement, "hello", (_font(),), config, 0.5
    ) == 10
    compact = visual_lettering._fit_compact_lettering(
        page, placement, "hello", (_font(),), config
    )
    assert compact is not None
    assert compact.mode == "compact"
    monkeypatch.setattr(
        visual_lettering,
        "_insert_lettering",
        lambda *args, **kwargs: (_ for _ in ()).throw(LetteringFitError("no fit")),
    )
    assert visual_lettering._fit_enclosure_box(
        page, placement, "hello", (_font(),), config, 0.5
    ) is None
    assert visual_lettering._fit_compact_lettering(
        page, placement, "hello", (_font(),), config
    ) is None
    document.close()


def test_lettering_anchors_redaction_and_insertion_helpers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    placement = _placement(box=BoundingBox(10, 10, 80, 30))
    config = Text2PdfConfig(preserve_style=False)
    fit = _fit(placement, config)
    assert visual_lettering._placement_anchor(
        _fit(placement, config, mode="enclosure"), "text"
    ) == pymupdf.Point(50, 25)
    assert visual_lettering._placement_anchor(fit, "native_vertical_columns") == pymupdf.Point(50, 25)
    assert visual_lettering._placement_anchor(fit, "other") is None
    assert visual_lettering._placement_anchor(fit, "visual") == pymupdf.Point(50, 25)
    assert visual_lettering._placement_anchor(
        _fit(replace(_placement(), alignment="left"), config), "visual"
    ) is None

    visual_lettering._erase_source_lettering(page, [], config)
    visual_lettering._erase_source_lettering(page, [fit], config)
    inserted: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        visual_lettering,
        "_insert_lettering",
        lambda *args, **kwargs: inserted.append((args, kwargs)),
    )
    visual_lettering._insert_fitted_lettering(
        page, [_fit(placement, config, mode="compact")], *_pages("one")[1:], (_font(),),
        "native_vertical_columns",
    )
    assert inserted[0][1]["compact"] is True
    assert inserted[0][1]["block_anchor"] == pymupdf.Point(50, 25)
    document.close()


def test_layout_refinement_prefers_native_source_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, translated = _pages("hello")
    native = [_placement(bold=True)]
    monkeypatch.setattr(
        visual_lettering, "align_native_source_bounds", lambda *args: native
    )
    with pymupdf.open() as document:
        result = visual_lettering._refine_page_layout(
            document.new_page(width=200, height=100),
            source,
            translated,
            [_placement()],
            Text2PdfConfig(),
            (_font(),),
            "visual",
            original_rotation=0,
        )

    assert result == (native, "native_source_bounds", {})
