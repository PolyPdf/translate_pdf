from types import SimpleNamespace

import numpy as np
import pymupdf

from translate_pdf.ocr2pdf.model.metadata import BoundingBox
from translate_pdf.text2pdf.model.layout_placement import LayoutPlacement
from translate_pdf.text2pdf.utils import text_enclosures


def _placement(
    box: BoundingBox | None = None,
    erase: BoundingBox | None = None,
    *,
    rotation: int = 0,
) -> LayoutPlacement:
    if box is None:
        box = BoundingBox(35, 35, 30, 30)
    if erase is None:
        erase = BoundingBox(50, 50, 10, 5)
    return LayoutPlacement(
        (0,),
        box,
        (erase,),
        0,
        10,
        "#000000",
        "#f0f0f0",
        "center",
        False,
        False,
        rotation,
    )


class Pixmap:
    def __init__(self, pixels: np.ndarray) -> None:
        self.width = pixels.shape[1]
        self.height = pixels.shape[0]
        self.samples_mv = memoryview(pixels.astype(np.uint8).tobytes())
        self.x = 0
        self.y = 0


def _pixels() -> np.ndarray:
    pixels = np.zeros((200, 200, 3), dtype=np.uint8)
    pixels[30:170, 30:170] = 240
    return pixels


def test_background_pixmap_uses_current_page_when_there_is_no_native_text() -> None:
    pixmap = object()
    calls: list[dict[str, object]] = []
    page = SimpleNamespace(
        get_texttrace=list,
        get_pixmap=lambda **kwargs: calls.append(kwargs) or pixmap,
    )

    assert text_enclosures._background_pixmap(page, [], pymupdf.Matrix(2, 2)) is pixmap
    assert calls[0]["alpha"] is False
    assert calls[0]["annots"] is False


def test_background_pixmap_redacts_native_text_on_a_scratch_copy() -> None:
    with pymupdf.open() as document:
        page = document.new_page(width=100, height=100)
        page.insert_text((30, 40), "source")
        placement = _placement()
        pixmap = text_enclosures._background_pixmap(
            page, [placement], pymupdf.Matrix(1, 1)
        )
        assert pixmap.width > 0
        assert page.get_text().strip() == "source"


def test_interior_finds_a_closed_component_and_rejects_ambiguous_regions() -> None:
    pixels = np.zeros((20, 20, 3), dtype=np.uint8)
    pixels[3:17, 3:17] = 240
    found = text_enclosures._interior(
        pixels, [pymupdf.IRect(7, 7, 10, 10)], "#f0f0f0"
    )
    assert found is not None
    bounds, clear = found
    assert bounds == pymupdf.IRect(3, 3, 17, 17)
    assert clear[4:7, 4:7].all()

    assert text_enclosures._interior(
        pixels, [pymupdf.IRect(0, 0, 2, 2)], "#f0f0f0"
    ) is None
    assert text_enclosures._interior(
        np.full_like(pixels, 240), [pymupdf.IRect(7, 7, 10, 10)], "#f0f0f0"
    ) is None
    assert text_enclosures._interior(
        pixels, [pymupdf.IRect(2, 7, 10, 10)], "#f0f0f0"
    ) is None
    assert text_enclosures._interior(
        pixels, [pymupdf.IRect(30, 30, 33, 33)], "#f0f0f0"
    ) is None
    assert text_enclosures._interior(
        pixels, [pymupdf.IRect(7, 7, 7, 10)], "#f0f0f0"
    ) is None


def test_centered_enclosure_rectangles_respect_clearance_and_rotation() -> None:
    clear = np.ones((100, 160), dtype=np.uint8)
    normal = text_enclosures._centered_rectangles(clear, 2, 0)
    sideways = text_enclosures._centered_rectangles(clear, 2, 90)
    assert normal
    assert sideways
    assert all(rect.width > rect.height for rect in normal)
    assert sideways == normal
    assert text_enclosures._centered_rectangles(np.zeros((1, 1), dtype=np.uint8), 1, 0) == []
    pinched = np.ones((100, 100), dtype=np.uint8)
    pinched[:, 49:51] = 0
    assert text_enclosures._centered_rectangles(pinched, 1, 0) == []


def test_enclosed_boxes_handles_empty_windows_missing_interiors_overlaps_and_success(
    monkeypatch,
) -> None:
    page = SimpleNamespace(rect=pymupdf.Rect(0, 0, 100, 100))
    pixmap = Pixmap(_pixels())
    monkeypatch.setattr(text_enclosures, "_background_pixmap", lambda *args: pixmap)

    outside = _placement(
        box=BoundingBox(500, 500, 1, 1), erase=BoundingBox(500, 500, 1, 1)
    )
    assert text_enclosures.enclosed_text_boxes(page, [outside]) == {}
    outside_erase = _placement(erase=BoundingBox(500, 500, 1, 1))
    assert text_enclosures.enclosed_text_boxes(page, [outside_erase]) == {}

    monkeypatch.setattr(text_enclosures, "_interior", lambda *args: None)
    assert text_enclosures.enclosed_text_boxes(page, [_placement()]) == {}

    monkeypatch.setattr(
        text_enclosures,
        "_interior",
        lambda crop, regions, color: (
            pymupdf.IRect(10, 10, 110, 110),
            np.ones((100, 100), dtype=np.uint8),
        ),
    )
    first = _placement()
    second = _placement(erase=BoundingBox(50, 50, 10, 5))
    second = LayoutPlacement(
        (1,), second.bounding_box, (BoundingBox(50, 50, 10, 5),), 0, 10,
        "#000000", "#f0f0f0", "center", False, False, 0,
    )
    assert text_enclosures.enclosed_text_boxes(page, [first, second]) == {}

    result = text_enclosures.enclosed_text_boxes(page, [_placement()])
    assert 0 in result
    assert result[0]


def test_interior_requires_region_fill_and_one_shared_background_component() -> None:
    pixels = np.zeros((30, 30, 3), dtype=np.uint8)
    pixels[3:27, 3:14] = 240
    pixels[3:27, 16:27] = 240
    assert text_enclosures._interior(
        pixels,
        [pymupdf.IRect(6, 8, 10, 12), pymupdf.IRect(18, 8, 22, 12)],
        "#f0f0f0",
    ) is None

    concave = np.zeros((30, 30, 3), dtype=np.uint8)
    concave[3:27, 3:27] = 240
    concave[9:27, 9:27] = 0
    assert text_enclosures._interior(
        concave, [pymupdf.IRect(5, 5, 11, 11)], "#f0f0f0"
    ) is None

