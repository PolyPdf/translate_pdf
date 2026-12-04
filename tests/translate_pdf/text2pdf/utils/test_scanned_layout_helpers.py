from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pymupdf
import pytest
from PIL import ImageFont

from translate_pdf.ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from translate_pdf.text2pdf.model.font_asset import FontAsset
from translate_pdf.text2pdf.model.layout_placement import LayoutPlacement
from translate_pdf.text2pdf.model.text2pdf_config import Text2PdfConfig
from translate_pdf.text2pdf.utils import scanned_rows, scanned_text_erasure
from translate_pdf.translate.model.metadata import (
    TextTranslationMetadata,
    TranslatedPageMetadata,
    TranslatedTextMetadata,
)


def _placement(
    *,
    box: BoundingBox | None = None,
    erase: BoundingBox | None = None,
    span_ids: tuple[int, ...] = (0,),
    rotation: int = 0,
) -> LayoutPlacement:
    if box is None:
        box = BoundingBox(10, 10, 40, 20)
    if erase is None:
        erase = BoundingBox(10, 10, 20, 10)
    return LayoutPlacement(
        span_ids,
        box,
        (erase,),
        0,
        10,
        "#000000",
        "#ffffff",
        "left",
        False,
        False,
        rotation,
    )


def _page_metadata(texts: tuple[str, ...], boxes: tuple[BoundingBox, ...]) -> PageMetadata:
    return PageMetadata(
        1,
        [TextMetadata(text, None, "10pt", box) for text, box in zip(texts, boxes, strict=True)],
    )


def _translated(texts: tuple[str, ...], boxes: tuple[BoundingBox, ...]) -> TranslatedPageMetadata:
    return TranslatedPageMetadata(
        1,
        [
            TranslatedTextMetadata(
                TextTranslationMetadata(source, target), None, "10pt", box
            )
            for source, target, box in zip(texts, texts, boxes, strict=True)
        ],
    )


def _font() -> FontAsset:
    path = Path(__file__).resolve().parents[4] / "fonts" / "Noto Sans" / "NotoSans-Variable.ttf"
    return FontAsset("Noto Sans", "Regular", path, ImageFont.truetype(path, 20))


class GrayPixmap:
    def __init__(self, pixels: np.ndarray) -> None:
        self.width = pixels.shape[1]
        self.height = pixels.shape[0]
        self.samples = bytes(np.repeat(pixels[:, :, None], 3, axis=2).astype(np.uint8).tobytes())


class ColorPixmap:
    def __init__(self, pixels: np.ndarray) -> None:
        self.height, self.width, _ = pixels.shape
        self.samples_mv = memoryview(pixels.astype(np.uint8).tobytes())
        self.x = 0
        self.y = 0
        self.irect = pymupdf.IRect(0, 0, self.width, self.height)


def test_ink_rows_extracts_grayscale_bands_and_rejects_bad_rasters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = SimpleNamespace(rect=pymupdf.Rect(0, 0, 10, 10))
    pixels = np.full((10, 10), 255, dtype=np.uint8)
    pixels[2:4, 2:8] = 0
    monkeypatch.setattr(
        page, "get_pixmap", lambda **kwargs: GrayPixmap(pixels), raising=False
    )
    rows = scanned_rows._ink_rows(page)
    assert len(rows) == 1
    assert rows[0].y0 == 1
    assert rows[0].y1 == 2
    assert rows[0].x0 == 1
    assert rows[0].x1 == 4

    monkeypatch.setattr(
        page,
        "get_pixmap",
        lambda **kwargs: SimpleNamespace(
            width=10,
            height=10,
            samples=bytes([0, 255, 0] * 100),
        ),
    )
    assert scanned_rows._ink_rows(page) == []

    mostly_ink = np.zeros((10, 10), dtype=np.uint8)
    monkeypatch.setattr(page, "get_pixmap", lambda **kwargs: GrayPixmap(mostly_ink))
    assert scanned_rows._ink_rows(page) == []

    huge_page = SimpleNamespace(rect=pymupdf.Rect(0, 0, 100000, 100000))
    assert scanned_rows._ink_rows(huge_page) == []


def test_scan_row_measurement_validates_text_geometry_and_style() -> None:
    row = pymupdf.Rect(10, 10, 50, 20)
    text = TextMetadata("hello", None, "10pt", BoundingBox(10, 10, 40, 10))
    reference = pymupdf.Font("helv")
    assert scanned_rows._scan_row_font_size(row, text, reference) is not None
    assert scanned_rows._scan_row_font_size(
        row, TextMetadata("日本語", None, "10pt", text.bounding_box), reference
    ) is None
    assert scanned_rows._scan_row_font_size(
        row, TextMetadata("two\nlines", None, "10pt", text.bounding_box), reference
    ) is None
    assert scanned_rows._scan_row_font_size(
        row, TextMetadata("hello", None, "10pt", BoundingBox(30, 30, 20, 10)), reference
    ) is None
    assert scanned_rows._scan_row_font_size(
        pymupdf.Rect(10, 10, 15, 20), text, reference
    ) is None
    assert scanned_rows._scan_line_sizes(
        [row, row + (0, 20, 0, 20)],
        _page_metadata(
            ("hello", "world"),
            (text.bounding_box, BoundingBox(10, 30, 40, 10)),
        ),
        [_placement(), _placement(span_ids=(1,))],
    ) is not None
    assert scanned_rows._scan_line_sizes(
        [row], _page_metadata(("hello",), (text.bounding_box,)), [_placement()]
    ) is not None
    assert scanned_rows._scan_line_sizes(
        [row],
        _page_metadata(("hello",), (BoundingBox(40, 40, 40, 10),)),
        [_placement()],
    ) is None

    class ZeroAdvanceFont:
        def text_length(self, line: str, *, fontsize: float) -> float:
            return 0

    assert scanned_rows._scan_row_font_size(row, text, ZeroAdvanceFont()) is None
    assert scanned_rows._is_single_latin_line("abc 123!")
    assert not scanned_rows._is_single_latin_line("")

    first, second = _placement(), _placement(span_ids=(1,))
    assert scanned_rows._placements_support_scan_measurement([first, second])
    for changed in (
        _placement(rotation=90),
        LayoutPlacement((0,), first.bounding_box, first.erase_regions, 0, 10, "#000000", "#eeeeee", "left", False, False, 0),
        LayoutPlacement((0,), first.bounding_box, first.erase_regions, 0, 10, "#ff0000", "#ffffff", "left", False, False, 0),
        LayoutPlacement((0,), first.bounding_box, first.erase_regions, 0, 10, "#000000", "#ffffff", "center", False, False, 0),
    ):
        assert not scanned_rows._placements_support_scan_measurement([changed])


def test_scan_geometry_and_placement_bounds_cover_accept_and_reject_paths() -> None:
    rows = [pymupdf.Rect(10, 10, 50, 20), pymupdf.Rect(10, 30, 50, 40)]
    assert scanned_rows._consistent_scan_geometry(rows, [10, 10]) is not None
    assert scanned_rows._consistent_scan_geometry(rows, [10, 12]) is None
    assert scanned_rows._consistent_scan_geometry(
        [rows[0], pymupdf.Rect(30, 30, 50, 40)], [10, 10]
    ) is None
    assert scanned_rows._consistent_scan_geometry(
        [rows[0], pymupdf.Rect(10, 30, 50, 50), pymupdf.Rect(10, 90, 50, 100)],
        [10, 10, 10],
    ) is None
    assert scanned_rows._consistent_scan_geometry(
        [rows[0], pymupdf.Rect(10, 80, 50, 90)], [10, 10]
    ) is None

    page = SimpleNamespace(rect=pymupdf.Rect(0, 0, 100, 100))
    placements = [_placement(), _placement(span_ids=(1,))]
    built = scanned_rows._build_scan_placements(
        page, rows, placements, Text2PdfConfig(box_padding_rem=0.1), (10, 20, 10)
    )
    assert built is not None
    assert built[0].font_size == 10
    assert scanned_rows._build_scan_placements(
        page,
        [pymupdf.Rect(10, 10, 50, 30), pymupdf.Rect(10, 25, 50, 40)],
        placements,
        Text2PdfConfig(),
        (10, 20, 10),
    ) is None


def test_measured_scan_layout_uses_its_guards_and_builders(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = SimpleNamespace(
        rect=pymupdf.Rect(0, 0, 100, 100),
        get_images=lambda: [1],
        get_text=lambda _: "",
    )
    placements = [_placement(), _placement(span_ids=(1,))]
    ocr = _page_metadata(("a", "b"), (BoundingBox(10, 10, 20, 10), BoundingBox(10, 30, 20, 10)))
    config = Text2PdfConfig()
    assert scanned_rows.measured_scan_layout(page, ocr, placements[:1], config) is None
    assert scanned_rows.measured_scan_layout(page, ocr, [placements[0], _placement(rotation=90)], config) is None
    page.get_images = list
    assert scanned_rows.measured_scan_layout(page, ocr, placements, config) is None
    page.get_images = lambda: [1]
    page.get_text = lambda _: "native text"
    assert scanned_rows.measured_scan_layout(page, ocr, placements, config) is None
    page.get_text = lambda _: ""
    monkeypatch.setattr(scanned_rows, "_ink_rows", lambda _: [pymupdf.Rect(1, 1, 2, 2)])
    assert scanned_rows.measured_scan_layout(page, ocr, placements, config) is None
    monkeypatch.setattr(
        scanned_rows,
        "_ink_rows",
        lambda _: [pymupdf.Rect(10, 10, 30, 20), pymupdf.Rect(10, 30, 30, 40)],
    )
    monkeypatch.setattr(scanned_rows, "_scan_line_sizes", lambda *args: None)
    assert scanned_rows.measured_scan_layout(page, ocr, placements, config) is None
    monkeypatch.setattr(scanned_rows, "_scan_line_sizes", lambda *args: [10, 10])
    monkeypatch.setattr(scanned_rows, "_consistent_scan_geometry", lambda *args: None)
    assert scanned_rows.measured_scan_layout(page, ocr, placements, config) is None
    monkeypatch.setattr(scanned_rows, "_consistent_scan_geometry", lambda *args: (10, 20, 10))
    monkeypatch.setattr(scanned_rows, "_build_scan_placements", lambda *args: [placements[0]])
    assert scanned_rows.measured_scan_layout(page, ocr, placements, config) == [placements[0]]


def test_scanned_erasure_replacement_conflicts_and_alignment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = SimpleNamespace(
        rect=pymupdf.Rect(0, 0, 100, 100),
        get_images=lambda: [1],
        get_texttrace=list,
    )
    source_box = BoundingBox(20, 20, 5, 5)
    ocr = _page_metadata(("text",), (source_box,))
    placement = _placement(box=BoundingBox(10, 20, 30, 10), erase=BoundingBox(10, 20, 9, 5))
    monkeypatch.setattr(scanned_text_erasure, "_contains_missed_ink", lambda *args: True)
    aligned = scanned_text_erasure.align_scanned_text_erasure(page, [placement], ocr)
    assert aligned[0].erase_regions[0] == source_box
    assert scanned_text_erasure.align_scanned_text_erasure(
        SimpleNamespace(get_images=list, get_texttrace=list), [placement], ocr
    ) == [placement]
    assert scanned_text_erasure.align_scanned_text_erasure(
        SimpleNamespace(get_images=lambda: [1], get_texttrace=lambda: [1]), [placement], ocr
    ) == [placement]

    source = pymupdf.Rect(20, 20, 25, 25)
    erased = pymupdf.Rect(10, 20, 19, 25)
    planned = pymupdf.Rect(10, 10, 50, 30)
    bounds = pymupdf.Rect(0, 0, 100, 100)
    assert scanned_text_erasure._replacement_bounds(source, source, planned, bounds) == (source, planned)
    shifted = scanned_text_erasure._replacement_bounds(source, erased, planned, bounds)
    assert shifted is not None
    assert shifted[0] == source
    assert scanned_text_erasure._replacement_bounds(
        pymupdf.Rect(50, 50, 55, 55), erased, planned, bounds
    ) is None
    assert scanned_text_erasure._conflicts_with_other_spans(
        pymupdf.Rect(20, 20, 30, 30), erased, planned, planned,
        [pymupdf.Rect(20, 20, 30, 30)], 1,
    )
    assert not scanned_text_erasure._conflicts_with_other_spans(
        erased, erased, planned, planned, [], 0
    )


def test_missed_ink_sampling_checks_size_raster_and_actual_unerased_ink() -> None:
    class Page:
        def __init__(self, pixmap: object) -> None:
            self.pixmap = pixmap

        def get_pixmap(self, **kwargs: object) -> object:
            return self.pixmap

    source = pymupdf.Rect(1, 1, 3, 3)
    erased = pymupdf.Rect(1, 1, 2, 3)
    region = pymupdf.Rect(1, 1, 3, 3)
    assert not scanned_text_erasure._contains_missed_ink(
        Page(object()), pymupdf.Rect(0, 0, 5000, 5000), source, erased
    )
    assert not scanned_text_erasure._contains_missed_ink(
        Page(SimpleNamespace(width=0, height=2)), region, source, erased
    )

    uniform = np.full((8, 8, 3), 255, dtype=np.uint8)
    assert not scanned_text_erasure._contains_missed_ink(
        Page(ColorPixmap(uniform)), region, source, erased
    )
    high_variance = np.zeros((8, 8, 3), dtype=np.uint8)
    high_variance[:, 4:] = 255
    assert not scanned_text_erasure._contains_missed_ink(
        Page(ColorPixmap(high_variance)), pymupdf.Rect(0, 0, 4, 4), source, erased
    )
    pixels = np.full((8, 8, 3), 255, dtype=np.uint8)
    pixels[2:6, 4:6] = 0
    assert scanned_text_erasure._contains_missed_ink(
        Page(ColorPixmap(pixels)), region, source, erased
    )
    assert not scanned_text_erasure._contains_missed_ink(
        Page(ColorPixmap(pixels)), region, pymupdf.Rect(), erased
    )


def test_scanned_erasure_skips_complex_placement_and_empty_regions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = SimpleNamespace(rect=pymupdf.Rect(0, 0, 100, 100))
    assert not scanned_text_erasure._is_scanned_placement(
        _placement(span_ids=(0, 1))
    )
    assert scanned_text_erasure._is_scanned_placement(_placement())
    assert scanned_text_erasure._align_scanned_placement(
        page, _placement(rotation=90), []
    ) is None
    assert scanned_text_erasure._align_scanned_placement(
        page, _placement(), [pymupdf.Rect()]
    ) is None

    source = pymupdf.Rect(20, 20, 25, 25)
    planned = pymupdf.Rect(10, 10, 50, 30)
    page.rect = pymupdf.Rect(0, 0, 100, 100)
    placement = _placement(
        box=BoundingBox(10, 10, 40, 20), erase=BoundingBox(10, 20, 9, 5)
    )
    assert scanned_text_erasure._align_scanned_placement(
        page, placement, [pymupdf.Rect(80, 80, 85, 85)]
    ) is None
    monkeypatch.setattr(
        scanned_text_erasure,
        "_replacement_bounds",
        lambda *args: (source, pymupdf.Rect()),
    )
    assert scanned_text_erasure._align_scanned_placement(
        page, placement, [source]
    ) is None
    monkeypatch.setattr(
        scanned_text_erasure,
        "_replacement_bounds",
        lambda *args: (source, planned),
    )
    monkeypatch.setattr(scanned_text_erasure, "_conflicts_with_other_spans", lambda *args: True)
    assert scanned_text_erasure._align_scanned_placement(page, placement, [source]) is None
    monkeypatch.setattr(scanned_text_erasure, "_conflicts_with_other_spans", lambda *args: False)
    monkeypatch.setattr(scanned_text_erasure, "_contains_missed_ink", lambda *args: False)
    assert scanned_text_erasure._align_scanned_placement(page, placement, [source]) is None
    scanned_page = SimpleNamespace(
        rect=page.rect,
        get_images=lambda: [1],
        get_texttrace=list,
    )
    assert scanned_text_erasure.align_scanned_text_erasure(
        scanned_page,
        [placement],
        _page_metadata(("text",), (BoundingBox(20, 20, 5, 5),)),
    ) == [placement]
