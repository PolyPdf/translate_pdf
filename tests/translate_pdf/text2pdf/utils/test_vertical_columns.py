from pathlib import Path

import pymupdf
import pytest
from PIL import ImageFont

from translate_pdf.ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from translate_pdf.text2pdf.model.font_asset import FontAsset
from translate_pdf.text2pdf.model.layout_placement import LayoutPlacement
from translate_pdf.text2pdf.utils import vertical_columns
from translate_pdf.translate.model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
)


def _font(family: str = "Noto Sans") -> FontAsset:
    path = Path(__file__).resolve().parents[4] / "fonts" / family / f"{family.replace(' ', '')}-Variable.ttf"
    return FontAsset(family, "Regular", path, ImageFont.truetype(path, 20))


def _placement(
    span_ids: tuple[int, ...] = (0,), *, font_index: int = 0
) -> LayoutPlacement:
    return LayoutPlacement(
        span_ids,
        BoundingBox(10, 10, 50, 40),
        (BoundingBox(20, 10, 10, 30),),
        font_index,
        12,
        "#000000",
        "#ffffff",
        "center",
        True,
        False,
        0,
    )


def _pages(
    sources: tuple[str, ...] = ("日本語",),
    targets: tuple[str, ...] = ("translated",),
    boxes: tuple[BoundingBox, ...] = (BoundingBox(20, 10, 10, 30),),
) -> tuple[PageMetadata, TranslatedPageMetadata]:
    return (
        PageMetadata(
            1,
            [TextMetadata(text, None, "10pt", box) for text, box in zip(sources, boxes, strict=True)],
        ),
        TranslatedPageMetadata(
            1,
            [
                TranslatedTextMetadata(TextTranslationMetadata(source, target), None, "10pt", box)
                for source, target, box in zip(sources, targets, boxes, strict=True)
            ],
        ),
    )


def _trace(
    *,
    glyphs: tuple[tuple[int, tuple[int, int], tuple[float, float], tuple[float, float, float, float]], ...] | None = None,
    size: float = 10,
    opacity: float = 1,
    wmode: int = 1,
) -> dict[str, object]:
    if glyphs is None:
        glyphs = tuple(
            (
                ord(character),
                (0, 0),
                (20, 10 + index * 10),
                (20, 10 + index * 10, 28, 20 + index * 10),
            )
            for index, character in enumerate("日本語")
        )
    return {"size": size, "opacity": opacity, "wmode": wmode, "chars": glyphs}


class Page:
    def __init__(self, traces: list[dict[str, object]] | None = None) -> None:
        self.rect = pymupdf.Rect(0, 0, 100, 100)
        self.first_annot = None
        self.first_widget = None
        self.first_link = None
        self.traces = traces or []

    def get_bboxlog(self) -> list[tuple[str, object]]:
        return [("fill-text", object())]

    def get_texttrace(self) -> list[dict[str, object]]:
        return self.traces


def test_vertical_columns_group_printed_glyphs_and_rebuild_translations() -> None:
    page = Page([_trace()])
    ocr, translated = _pages()
    result = vertical_columns.native_vertical_columns(
        page, [_placement()], ocr, translated, (_font(),)
    )

    assert result is not None
    assert result[0].rotation == 90
    assert result[0].alignment == "center"
    assert result[0].font_size == 10
    assert result[0].span_ids == (0,)


def test_vertical_layout_requires_nonlatin_sources_without_page_annotations() -> None:
    ocr, _ = _pages(("latin",), ("latin",))
    assert not vertical_columns._supports_vertical_layout(Page(), {0: _placement()}, ocr)
    assert not vertical_columns._supports_vertical_layout(
        Page(), {}, PageMetadata(1, [TextMetadata("日本語", None, "10", BoundingBox(0, 0, 1, 1))])
    )
    page = Page()
    page.first_link = object()
    ocr, _ = _pages()
    assert not vertical_columns._supports_vertical_layout(page, {0: _placement()}, ocr)
    page.first_link = None
    assert vertical_columns._supports_vertical_layout(page, {0: _placement()}, ocr)


def test_vertical_layout_returns_none_when_columns_or_sources_are_unusable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = Page([_trace()])
    ocr, translated = _pages()
    monkeypatch.setattr(vertical_columns, "_printed_columns", lambda _: [])
    assert vertical_columns.native_vertical_columns(
        page, [_placement()], ocr, translated, (_font(),)
    ) is None

    monkeypatch.setattr(
        vertical_columns,
        "_printed_columns",
        lambda _: [(pymupdf.Rect(20, 10, 28, 40), 10)],
    )
    monkeypatch.setattr(vertical_columns, "_group_source_spans_by_column", lambda *args: None)
    assert vertical_columns.native_vertical_columns(
        page, [_placement()], ocr, translated, (_font(),)
    ) is None


def test_printed_column_reader_rejects_nontext_and_invalid_traces() -> None:
    page = Page()
    assert vertical_columns._printed_columns(page) == []
    page.traces = [_trace()]
    page.get_bboxlog = lambda: [("fill-path", object())]
    assert vertical_columns._printed_columns(page) == []
    page.get_bboxlog = lambda: [("fill-text", object())]
    assert vertical_columns._printed_columns(page)
    assert vertical_columns._read_printed_glyphs(Page()) == []

    page = Page([_trace(size=0)])
    assert vertical_columns._printed_columns(page) == []
    page = Page([_trace(opacity=0)])
    assert vertical_columns._printed_columns(page) == []
    page = Page([_trace(wmode=0)])
    assert vertical_columns._printed_columns(page) == []
    outside = _trace(
        glyphs=((ord("字"), (0, 0), (101, 10), (101, 10, 110, 20)),)
    )
    assert vertical_columns._read_trace_glyphs(Page(), outside) is None
    whitespace = _trace(
        glyphs=((ord(" "), (0, 0), (20, 10), (20, 10, 28, 20)),)
    )
    assert vertical_columns._read_trace_glyphs(Page(), whitespace) == []


def test_printed_column_grouping_rejects_short_wide_and_discontinuous_runs() -> None:
    short = [(pymupdf.Rect(10, 10, 20, 20), 10)]
    assert vertical_columns._group_printed_glyphs(short) == []
    wide = [
        (pymupdf.Rect(10, 10, 20, 20), 10),
        (pymupdf.Rect(20, 20, 30, 30), 10),
    ]
    assert vertical_columns._group_printed_glyphs(wide) == []
    separated = [
        (pymupdf.Rect(10, 10, 18, 18), 10),
        (pymupdf.Rect(10, 40, 18, 48), 10),
    ]
    assert vertical_columns._group_printed_glyphs(separated) == []
    vertical = [
        (pymupdf.Rect(10, 10, 18, 18), 10),
        (pymupdf.Rect(10, 18, 18, 26), 10),
        (pymupdf.Rect(10, 26, 18, 34), 10),
        (pymupdf.Rect(40, 10, 48, 18), 10),
        (pymupdf.Rect(40, 18, 48, 26), 10),
        (pymupdf.Rect(40, 26, 48, 34), 10),
    ]
    groups = vertical_columns._group_printed_glyphs(vertical)
    assert len(groups) == 2
    assert vertical_columns._is_continuous_glyph_run(vertical[:3], 10, 10)
    assert not vertical_columns._is_continuous_glyph_run(separated, 10, 10)


def test_vertical_source_grouping_rejects_ambiguous_spans() -> None:
    page = Page()
    columns = [(pymupdf.Rect(20, 10, 28, 40), 10)]
    styles = {0: _placement()}
    ocr, translated = _pages()
    assert vertical_columns._group_source_spans_by_column(
        page, columns, styles, ocr, translated
    ) is not None
    nonlatin_targets = TranslatedPageMetadata(
        1,
        [TranslatedTextMetadata(TextTranslationMetadata("日本語", "日本語"), None, "10", BoundingBox(20, 10, 10, 30))],
    )
    assert vertical_columns._group_source_spans_by_column(
        page, columns, styles, ocr, nonlatin_targets
    ) is None
    outside, target = _pages(boxes=(BoundingBox(110, 10, 10, 30),))
    assert vertical_columns._group_source_spans_by_column(
        page, columns, styles, outside, target
    ) is None
    assert vertical_columns._group_source_spans_by_column(
        page, [], styles, ocr, translated
    ) is None
    overlapping = [(pymupdf.Rect(20, 10, 28, 40), 10), (pymupdf.Rect(20, 10, 28, 40), 10)]
    assert vertical_columns._group_source_spans_by_column(
        page, overlapping, styles, ocr, translated
    ) is None


def test_vertical_column_width_and_font_selection_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    ocr, translated = _pages()
    styles = {0: _placement()}
    ink = pymupdf.Rect(20, 10, 28, 40)
    assert vertical_columns._column_half_width(
        Page(), [(ink, 10)], [24], 0, ink, 10, pymupdf.Rect(20, 10, 30, 40), [0], ocr
    ) is not None
    assert vertical_columns._column_half_width(
        Page(), [(ink, 10)], [24], 0, ink, 10, pymupdf.Rect(20, 10, 30, 40), [0],
        PageMetadata(1, [TextMetadata("latin", None, "10", BoundingBox(20, 10, 10, 30))]),
    ) is None
    assert vertical_columns._column_half_width(
        Page(), [(ink, 10)], [24], 0, ink, 10, pymupdf.Rect(20, 21, 30, 29), [0], ocr
    ) is None
    assert vertical_columns._column_half_width(
        Page(), [(ink, 10)], [2], 0, ink, 10, pymupdf.Rect(20, 10, 30, 40), [0], ocr
    ) is None
    assert vertical_columns._column_half_width(
        Page(),
        [(pymupdf.Rect(8, 10, 16, 40), 10), (ink, 10), (pymupdf.Rect(48, 10, 56, 40), 10)],
        [12, 24, 52],
        1,
        ink,
        10,
        pymupdf.Rect(20, 10, 30, 40),
        [0],
        ocr,
    ) == 6

    assert vertical_columns._column_font_index([0], styles, translated, ()) == 0
    differing = {0: _placement(font_index=0), 1: _placement((1,), font_index=1)}
    ocr2, translated2 = _pages(
        ("日本語", "漢字"),
        ("alpha", "beta"),
        (BoundingBox(20, 10, 10, 30), BoundingBox(20, 10, 10, 30)),
    )
    first = _font()
    fonts = (first, FontAsset("Other", "Regular", first.path, first.metrics))
    assert vertical_columns._column_font_index([0, 1], differing, translated2, fonts) == 0
    monkeypatch.setattr(vertical_columns, "build_font_coverage", lambda *args: (_ for _ in ()).throw(ValueError()))
    assert vertical_columns._column_font_index([0, 1], differing, translated2, ()) is None
    assert ocr2.text


def test_vertical_placement_builder_stops_on_failed_measurements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = Page()
    ocr, translated = _pages()
    ink = pymupdf.Rect(20, 10, 28, 40)
    columns = [(ink, 10)]
    members = [[0]]
    extents = [pymupdf.Rect(20, 10, 30, 40)]
    styles = {0: _placement()}
    monkeypatch.setattr(vertical_columns, "_column_half_width", lambda *args: None)
    assert vertical_columns._build_vertical_placements(
        page, columns, members, extents, styles, ocr, translated, (_font(),)
    ) is None
    monkeypatch.setattr(vertical_columns, "_column_half_width", lambda *args: 10)
    monkeypatch.setattr(vertical_columns, "_column_font_index", lambda *args: None)
    assert vertical_columns._build_vertical_placements(
        page, columns, members, extents, styles, ocr, translated, (_font(),)
    ) is None
