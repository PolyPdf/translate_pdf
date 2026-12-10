from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest
from PIL import ImageFont

from translate_pdf.ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from translate_pdf.text2pdf.model.constant import UNMEASURED_LETTERING_SIZE
from translate_pdf.text2pdf.model.font_asset import FontAsset
from translate_pdf.text2pdf.model.layout_placement import LayoutPlacement
from translate_pdf.text2pdf.model.text2pdf_config import Text2PdfConfig
from translate_pdf.text2pdf.utils import (
    box_font_size,
    native_label_bounds,
    native_text_layout,
)
from translate_pdf.translate.model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
)


def _font() -> FontAsset:
    path = Path(__file__).resolve().parents[4] / "fonts" / "Noto Sans" / "NotoSans-Variable.ttf"
    return FontAsset("Noto Sans", "Regular", path, ImageFont.truetype(path, 20))


def _native_line(
    text: str = "one",
    *,
    x: float = 20,
    y: float = 20,
    baseline: float = 29,
    size: float = 10,
    font: str = "Helvetica",
    color: int = 0x123456,
) -> native_text_layout.NativeLine:
    return text, pymupdf.Rect(x, y, x + 24, y + 10), baseline, font, color, size


def _native_dict_line(
    text: str = "one", box: tuple[float, float, float, float] = (20, 20, 44, 30)
) -> dict[str, object]:
    return {
        "wmode": 0,
        "dir": (1.0, 0.0),
        "spans": [
            {
                "text": text,
                "font": "Helvetica",
                "size": 10,
                "color": 0x123456,
                "alpha": 255,
                "bbox": box,
                "origin": (20, box[3] - 1),
            }
        ],
    }


def _metadata(text: str, box: BoundingBox) -> TextMetadata:
    return TextMetadata(text, "Helvetica", "10pt", box)


def _translated(text: str, translation: str, box: BoundingBox) -> TranslatedTextMetadata:
    return TranslatedTextMetadata(TextTranslationMetadata(text, translation), None, "10pt", box)


def _placement(
    *,
    span_ids: tuple[int, ...] = (0,),
    erase: BoundingBox | None = None,
) -> LayoutPlacement:
    if erase is None:
        erase = BoundingBox(20, 20, 24, 10)
    return LayoutPlacement(
        span_ids,
        BoundingBox(20, 20, 100, 20),
        (erase,),
        0,
        10,
        "#000000",
        "#ffffff",
        "left",
        False,
        False,
        0,
    )


class NativePage:
    def __init__(self, blocks: object, rect: pymupdf.Rect | None = None) -> None:
        self.rect = rect or pymupdf.Rect(0, 0, 200, 100)
        self.blocks = blocks
        self.rotation = 0

    def get_images(self) -> list[object]:
        return []

    def get_drawings(self) -> list[object]:
        return []

    def get_text(self, *args: object, **kwargs: object) -> object:
        return self.blocks


def test_native_layout_builds_supported_plain_text_lines() -> None:
    first = _native_line("first", y=20, baseline=29)
    second = _native_line("second", y=40, baseline=49)
    box1 = BoundingBox(20, 20, 24, 10)
    box2 = BoundingBox(20, 40, 24, 10)
    ocr = PageMetadata(1, [_metadata("first", box1), _metadata("second", box2)])
    translated = TranslatedPageMetadata(
        1, [_translated("first", "primero", box1), _translated("second", "segundo", box2)]
    )
    page = NativePage({"blocks": [{"type": 0, "lines": [_native_dict_line("first"), {
        **_native_dict_line("second", (20, 40, 44, 50)),
        "spans": [{**_native_dict_line("second", (20, 40, 44, 50))["spans"][0], "origin": (20, 49)}],
    }]}]})

    result = native_text_layout.build_native_text_layout(
        page, ocr, translated, (_font(),), Text2PdfConfig(box_padding_rem=0.1)
    )

    assert result is not None
    assert [placement.span_ids for placement in result] == [(0,), (1,)]
    assert result[0].text_color == "#123456"
    assert result[0].font_size == 10
    assert first[0] == "first"
    assert second[0] == "second"


@pytest.mark.parametrize(
    ("rotation", "images", "drawings", "ocr_count", "translation_count", "fonts"),
    [
        (90, [], [], 2, 2, (object(),)),
        (0, [1], [], 2, 2, (object(),)),
        (0, [], [1], 2, 2, (object(),)),
        (0, [], [], 1, 1, (object(),)),
        (0, [], [], 2, 1, (object(),)),
        (0, [], [], 2, 2, ()),
    ],
)
def test_native_layout_rejects_unsupported_page_conditions(
    rotation: int,
    images: list[object],
    drawings: list[object],
    ocr_count: int,
    translation_count: int,
    fonts: tuple[object, ...],
) -> None:
    page = SimpleNamespace(rotation=rotation, get_images=lambda: images, get_drawings=lambda: drawings)
    ocr = PageMetadata(1, [_metadata("x", BoundingBox(1, 1, 2, 2))] * ocr_count)
    translated = TranslatedPageMetadata(
        1,
        [_translated("x", "x", BoundingBox(1, 1, 2, 2))] * translation_count,
    )

    assert not native_text_layout._supports_native_layout(page, ocr, translated, fonts)


def test_native_layout_helpers_reject_malformed_shapes() -> None:
    assert native_text_layout._read_native_lines(NativePage(None)) is None
    assert native_text_layout._read_native_lines(NativePage({"blocks": []})) is None
    assert native_text_layout._read_native_lines(NativePage({"blocks": [1]})) is None
    assert native_text_layout._native_block_lines({"type": 1, "lines": []}) is None
    assert native_text_layout._native_block_lines({"type": 0, "lines": 1}) is None
    assert native_text_layout._read_native_line(None) is None
    assert native_text_layout._read_native_line({"wmode": 1, "dir": (1, 0), "spans": []}) is None
    assert native_text_layout._read_native_line({"wmode": 0, "dir": (0, 1), "spans": []}) is None
    assert native_text_layout._read_native_line({"wmode": 0, "dir": (1, 0), "spans": []}) is None
    assert native_text_layout._read_native_line(
        {"wmode": 0, "dir": (1, 0), "spans": [{}, {}]}
    ) is None
    assert native_text_layout._read_native_span(None) is None
    assert native_text_layout._read_native_span({"text": "x"}) is None
    assert native_text_layout._read_native_lines(
        NativePage({"blocks": [{"type": 1, "lines": []}]})
    ) is None
    assert native_text_layout._read_native_lines(
        NativePage({"blocks": [{"type": 0, "lines": [_native_dict_line("x\ny")]}]})
    ) is None


@pytest.mark.parametrize(
    ("text", "font", "size", "color", "alpha", "box", "origin"),
    [
        ("", "Helvetica", 10, 0x111111, 255, pymupdf.Rect(0, 0, 1, 1), (0, 1)),
        ("x\ny", "Helvetica", 10, 0x111111, 255, pymupdf.Rect(0, 0, 1, 1), (0, 1)),
        ("x", "bold font", 10, 0x111111, 255, pymupdf.Rect(0, 0, 1, 1), (0, 1)),
        ("x", "Helvetica", 0, 0x111111, 255, pymupdf.Rect(0, 0, 1, 1), (0, 1)),
        ("x", "Helvetica", 10, True, 255, pymupdf.Rect(0, 0, 1, 1), (0, 1)),
        ("x", "Helvetica", 10, 0xFFFFFF, 255, pymupdf.Rect(0, 0, 1, 1), (0, 1)),
        ("x", "Helvetica", 10, 0x111111, 128, pymupdf.Rect(0, 0, 1, 1), (0, 1)),
        ("x", "Helvetica", 10, 0x111111, 255, None, (0, 1)),
        ("x", "Helvetica", 10, 0x111111, 255, pymupdf.Rect(0, 0, 1, 1), None),
    ],
)
def test_native_span_validation_rejects_unsupported_data(
    text: object,
    font: object,
    size: float | None,
    color: object,
    alpha: object,
    box: pymupdf.Rect | None,
    origin: tuple[float, float] | None,
) -> None:
    assert native_text_layout._native_span_value(text, font, size, color, alpha, box, origin) is None


def test_native_span_text_color_and_geometry_parsers() -> None:
    assert native_text_layout._native_span_text(" text ", "Helvetica", 10) == (" text ", "Helvetica")
    for text, font, size in ((1, "Helvetica", 10), (" ", "Helvetica", 10), ("x", "", 10), ("x", "Helvetica", None)):
        assert native_text_layout._native_span_text(text, font, size) is None
    assert native_text_layout._is_supported_native_color(1)
    for value in (True, -1, 0x1000000, 0xFFFFFF, "1"):
        assert not native_text_layout._is_supported_native_color(value)
    assert native_text_layout._is_horizontal((1, 0))
    assert not native_text_layout._is_horizontal((0, 1))
    for value in (None, (0, 1, 2), (0, "bad")):
        assert native_text_layout._read_pair(value) is None
    for value in (None, (0, 1, 2), (0, "bad", 2, 3), (0, 0, 0, 1)):
        assert native_text_layout._read_rectangle(value) is None
    assert native_text_layout._read_rectangle([0, 0, 2, 3]) == pymupdf.Rect(0, 0, 2, 3)
    assert native_text_layout._read_number(2) == 2
    for value in (True, "2", float("nan"), float("inf")):
        assert native_text_layout._read_number(value) is None


def test_native_geometry_and_placements_reject_misclassified_pages() -> None:
    page = NativePage({"blocks": []})
    base = [_native_line(y=20, baseline=29), _native_line(y=40, baseline=49)]
    config = Text2PdfConfig(box_padding_rem=0.1)
    assert native_text_layout._has_uniform_native_style(base)
    assert not native_text_layout._has_uniform_native_style([base[0], (*base[1][:3], "Other", *base[1][4:])])
    assert native_text_layout._native_text_geometry(page, base, config) is not None
    invalid = [
        [_native_line(size=10), _native_line(y=40, baseline=49, size=12)],
        [_native_line(x=10), _native_line(x=20, y=40, baseline=49)],
        [_native_line(baseline=29), _native_line(y=25, baseline=34)],
        [_native_line(baseline=29), _native_line(y=50, baseline=69), _native_line(y=80, baseline=99)],
        [_native_line(x=1), _native_line(x=1, y=40, baseline=49)],
    ]
    for lines in invalid:
        assert native_text_layout._native_text_geometry(page, lines, config) is None
    narrow_page = NativePage({"blocks": []}, pymupdf.Rect(0, 0, 30, 100))
    assert native_text_layout._native_text_geometry(
        narrow_page, [_native_line(x=20), _native_line(x=20, y=40, baseline=49)], config
    ) is None

    placements = native_text_layout._build_native_placements(page, base, config, 0, (18.8, 181.2, 20))
    assert placements is not None
    assert len(placements) == 2
    assert native_text_layout._build_native_placements(
        page, [_native_line(y=-10), base[1]], config, 0, (18.8, 181.2, 20)
    ) is None
    assert native_text_layout._build_native_placements(
        page, [_native_line(x=300), base[1]], config, 0, (18.8, 181.2, 20)
    ) is None


def test_native_layout_orchestrator_rejects_each_unproven_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    box1 = BoundingBox(20, 20, 24, 10)
    box2 = BoundingBox(20, 40, 24, 10)
    ocr = PageMetadata(1, [_metadata("one", box1), _metadata("two", box2)])
    translated = TranslatedPageMetadata(
        1, [_translated("one", "uno", box1), _translated("two", "dos", box2)]
    )
    page = NativePage(None)
    fonts = (_font(),)
    config = Text2PdfConfig()
    assert native_text_layout.build_native_text_layout(page, ocr, translated, fonts, config) is None

    one_line = {"blocks": [{"type": 0, "lines": [_native_dict_line("one")]}]}
    page.blocks = one_line
    assert native_text_layout.build_native_text_layout(page, ocr, translated, fonts, config) is None

    lines = [
        _native_dict_line("one"),
        {
            **_native_dict_line("two", (20, 40, 44, 50)),
            "spans": [{
                **_native_dict_line("two", (20, 40, 44, 50))["spans"][0],
                "font": "Courier",
                "origin": (20, 49),
            }],
        },
    ]
    page.blocks = {"blocks": [{"type": 0, "lines": lines}]}
    assert native_text_layout.build_native_text_layout(page, ocr, translated, fonts, config) is None

    lines[1] = {
        **_native_dict_line("two", (20, 40, 44, 50)),
        "spans": [{
            **_native_dict_line("two", (20, 40, 44, 50))["spans"][0],
            "origin": (20, 49),
        }],
    }
    page.blocks = {"blocks": [{"type": 0, "lines": lines}]}
    monkeypatch.setattr(native_text_layout, "_translated_native_texts", lambda *args: None)
    assert native_text_layout.build_native_text_layout(page, ocr, translated, fonts, config) is None
    monkeypatch.setattr(native_text_layout, "_translated_native_texts", lambda *args: {0: "uno", 1: "dos"})
    monkeypatch.setattr(native_text_layout, "_shared_font_index", lambda *args: None)
    assert native_text_layout.build_native_text_layout(page, ocr, translated, fonts, config) is None
    monkeypatch.setattr(native_text_layout, "_shared_font_index", lambda *args: 0)
    monkeypatch.setattr(native_text_layout, "_native_text_geometry", lambda *args: None)
    assert native_text_layout.build_native_text_layout(page, ocr, translated, fonts, config) is None


def test_native_translation_matching_and_shared_fonts(monkeypatch: pytest.MonkeyPatch) -> None:
    accent = "caf" + chr(233)
    native_lines = [_native_line(accent, y=20, baseline=29)]
    box = BoundingBox(20, 20, 24, 10)
    ocr = PageMetadata(1, [_metadata(accent, box)])
    translated = TranslatedPageMetadata(1, [_translated(accent, accent, box)])
    assert native_text_layout._matches_native_line("one two", native_lines[0][1], "onetwo", box)
    assert native_text_layout._translated_native_texts(native_lines, ocr, translated) == {0: accent}
    assert native_text_layout._translated_native_texts(
        native_lines, PageMetadata(1, [_metadata("", box)]), translated
    ) is None
    assert native_text_layout._translated_native_texts(
        native_lines, ocr, TranslatedPageMetadata(1, [_translated(accent, " ", box)])
    ) is None
    assert native_text_layout._translated_native_texts(
        [_native_line("other")], ocr, translated
    ) is None
    assert native_text_layout._translated_native_texts(
        native_lines, ocr, TranslatedPageMetadata(1, [_translated("wrong", accent, box)])
    ) is None
    assert not native_text_layout._matches_native_line(
        "other", native_lines[0][1], "cafe", box
    )
    assert not native_text_layout._matches_native_line(
        "one two", pymupdf.Rect(100, 100, 110, 110), "onetwo", box
    )

    class GlyphFont:
        def __init__(self, supported: set[int]) -> None:
            self.supported = supported

        def has_glyph(self, codepoint: int) -> bool:
            return codepoint in self.supported

    first_font = _font()
    fonts = (first_font, FontAsset("Other", "Regular", first_font.path, first_font.metrics))
    supported = [GlyphFont({ord("a")}), GlyphFont({ord("b")})]
    monkeypatch.setattr(FontAsset, "pdf_font", property(lambda asset: supported[fonts.index(asset)]))
    assert native_text_layout._shared_font_index(fonts, {0: "a", 1: "b"}) == 0
    assert native_text_layout._shared_font_index(fonts, {}) is None
    monkeypatch.setattr(FontAsset, "pdf_font", property(lambda _: GlyphFont({ord("a"), ord("b")})))
    assert native_text_layout._shared_font_index(fonts, {0: "a", 1: "b"}) == 0


def test_box_font_size_classification_and_trace_measurement() -> None:
    assert box_font_size.uses_non_latin_script("日本語")
    assert not box_font_size.uses_non_latin_script("Latin 123!")
    page = SimpleNamespace(
        get_texttrace=lambda: [
            {
                "type": 0,
                "opacity": 1,
                "size": 15,
                "bbox": (20, 20, 50, 30),
                "chars": (
                    (ord("A"), 0, (0, 0), (22, 22, 24, 24)),
                    (ord(" "), 0, (0, 0), (24, 22, 26, 24)),
                    (ord("B"), 0, (0, 0), (26, 22, 28, 24)),
                ),
            },
            {"type": 2, "opacity": 1, "size": 10, "bbox": (0, 0, 10, 10), "chars": ()},
            {"type": 0, "opacity": 1, "size": 10, "bbox": (80, 80, 90, 90), "chars": ()},
        ]
    )
    placement = _placement()
    ocr = PageMetadata(1, [_metadata("Latin", BoundingBox(20, 20, 24, 10))])
    translated = TranslatedPageMetadata(1, [_translated("Latin", "Latin", BoundingBox(20, 20, 24, 10))])
    assert box_font_size.size_visual_placements(page, [placement], ocr, translated)[0].font_size == 15
    japanese = PageMetadata(1, [_metadata("日本語", BoundingBox(20, 20, 24, 10))])
    no_traces = SimpleNamespace(get_texttrace=list)
    assert (
        box_font_size.size_visual_placements(no_traces, [placement], japanese, translated)[0].font_size
        == UNMEASURED_LETTERING_SIZE
    )
    assert box_font_size._count_overlapping_text_sizes([], []) == {}
    assert box_font_size._glyph_center_overlaps((1, 1, 2, 2), [pymupdf.Rect(0, 0, 3, 3)])
    assert not box_font_size._glyph_center_overlaps(
        (1, 1, 2, 2), [pymupdf.Rect(3, 3, 4, 4)]
    )

    tie_page = SimpleNamespace(
        get_texttrace=lambda: [
            {
                "type": 0,
                "opacity": 1,
                "size": 15,
                "bbox": (20, 20, 50, 30),
                "chars": ((ord("A"), 0, (0, 0), (22, 22, 24, 24)),),
            },
            {
                "type": 0,
                "opacity": 1,
                "size": 10,
                "bbox": (20, 20, 50, 30),
                "chars": ((ord("B"), 0, (0, 0), (26, 22, 28, 24)),),
            },
        ]
    )
    assert (
        box_font_size.size_visual_placements(tie_page, [placement], ocr, translated)[
            0
        ].font_size
        == placement.font_size
    )
    outside_glyph = {
        "type": 0,
        "opacity": 1,
        "size": 10,
        "bbox": (20, 20, 50, 30),
        "chars": ((ord("A"), 0, (0, 0), (80, 80, 82, 82)),),
    }
    assert box_font_size._count_overlapping_text_sizes(
        [outside_glyph], [pymupdf.Rect(20, 20, 50, 30)]
    ) == {}


def test_native_label_erasure_alignment_and_trace_filters() -> None:
    label = {
        "type": 0,
        "opacity": 1,
        "dir": (1.0, 0.0),
        "size": 10,
        "bbox": (20, 20, 40, 30),
        "chars": tuple(
            (ord(character), 0, (20, 29), (20, 20, 40, 30)) for character in "label"
        ),
    }
    page = SimpleNamespace(get_texttrace=lambda: [label])
    source = PageMetadata(1, [_metadata("label", BoundingBox(20, 20, 20, 10))])
    placement = _placement(erase=BoundingBox(20, 38, 24, 10))
    aligned = native_label_bounds.align_native_label_erasure(page, [placement], source)
    assert aligned[0].erase_regions == (BoundingBox(20, 20, 20, 10),)
    assert native_label_bounds._native_label_bounds({**label, "opacity": 0}) is None
    assert native_label_bounds._native_label_bounds({**label, "dir": (0.0, 1.0)}) is None
    assert native_label_bounds._matches_erasure_region(
        pymupdf.Rect(20, 45, 44, 55), pymupdf.Rect(20, 20, 40, 30)
    ) is False
    assert native_label_bounds._collect_native_labels(
        SimpleNamespace(get_texttrace=lambda: [{**label, "opacity": 0}])
    ) == {}
    assert native_label_bounds._aligned_native_label_placement(
        LayoutPlacement(
            (0, 1), placement.bounding_box, placement.erase_regions, 0, 10,
            "#000000", "#ffffff", "left", False, False, 0,
        ),
        PageMetadata(1, [source.text[0], source.text[0]]),
        {},
    ) is None
    assert native_label_bounds._aligned_native_label_placement(
        LayoutPlacement(
            (0,), placement.bounding_box,
            (placement.erase_regions[0], placement.erase_regions[0]), 0, 10,
            "#000000", "#ffffff", "left", False, False, 0,
        ),
        source,
        {},
    ) is None
