from dataclasses import replace

import numpy as np
import pymupdf

from ...ocr2pdf.model.metadata import BoundingBox, PageMetadata
from ..model.constant import (
    SCAN_ERASURE_COLOR_TOLERANCE,
    SCAN_ERASURE_MINIMUM_BACKGROUND_FRACTION,
    SCAN_MAX_PIXELS,
    SCAN_SAMPLE_SCALE,
)
from ..model.layout_placement import LayoutPlacement


def align_scanned_text_erasure(
    page: pymupdf.Page, placements: list[LayoutPlacement], ocr: PageMetadata
) -> list[LayoutPlacement]:
    """Use OCR to repair an isolated erase box where the scan confirms missed ink."""
    if not page.get_images() or page.get_texttrace():
        return placements

    spans = [_rect(span.bounding_box) & page.rect for span in ocr.text]
    corrected = placements.copy()
    for index, placement in enumerate(placements):
        aligned = _align_scanned_placement(page, placement, spans)
        if aligned is not None:
            corrected[index] = replace(
                placement,
                bounding_box=_bounds(aligned[1]),
                erase_regions=(_bounds(aligned[0]),),
            )
    return corrected


def _align_scanned_placement(
    page: pymupdf.Page,
    placement: LayoutPlacement,
    spans: list[pymupdf.Rect],
) -> tuple[pymupdf.Rect, pymupdf.Rect] | None:
    if not _is_scanned_placement(placement):
        return None
    span_id = placement.span_ids[0]
    source = spans[span_id]
    erased = _rect(placement.erase_regions[0])
    if source.is_empty or erased.is_empty or erased.contains(source):
        return None
    planned_box = _rect(placement.bounding_box)
    candidate = _replacement_bounds(source, erased, planned_box, page.rect)
    if candidate is None:
        return None
    replacement, box = candidate
    if box.is_empty or _conflicts_with_other_spans(
        replacement, erased, box, planned_box, spans, span_id
    ):
        return None
    if not _contains_missed_ink(page, replacement, source, erased):
        return None
    return replacement, box


def _is_scanned_placement(placement: LayoutPlacement) -> bool:
    return (
        placement.rotation == 0
        and len(placement.span_ids) == 1
        and len(placement.erase_regions) == 1
    )


def _replacement_bounds(
    source: pymupdf.Rect,
    erased: pymupdf.Rect,
    planned_box: pymupdf.Rect,
    page_bounds: pymupdf.Rect,
) -> tuple[pymupdf.Rect, pymupdf.Rect] | None:
    if erased.intersects(source):
        return erased | source, planned_box
    offset = (source.tl + source.br - erased.tl - erased.br) / 2
    if (
        abs(offset.y) > source.height / 2
        or max(source.x0 - erased.x1, erased.x0 - source.x1) > erased.width * 2
    ):
        return None
    adjusted_box = (planned_box + (offset.x, offset.y, offset.x, offset.y)) & page_bounds
    return source, adjusted_box


def _conflicts_with_other_spans(
    replacement: pymupdf.Rect,
    erased: pymupdf.Rect,
    box: pymupdf.Rect,
    planned_box: pymupdf.Rect,
    spans: list[pymupdf.Rect],
    span_id: int,
) -> bool:
    return any(
        (replacement & neighbor).get_area() > (erased & neighbor).get_area()
        or (box & neighbor).get_area() > (planned_box & neighbor).get_area()
        for other_id, neighbor in enumerate(spans)
        if other_id != span_id
    )


def _contains_missed_ink(
    page: pymupdf.Page,
    region: pymupdf.Rect,
    source: pymupdf.Rect,
    erased: pymupdf.Rect,
) -> bool:
    if region.get_area() * SCAN_SAMPLE_SCALE**2 > SCAN_MAX_PIXELS:
        return False
    matrix = pymupdf.Matrix(SCAN_SAMPLE_SCALE, SCAN_SAMPLE_SCALE)
    pixmap = page.get_pixmap(
        matrix=matrix, clip=region, colorspace=pymupdf.csRGB, annots=False
    )
    if pixmap.width == 0 or pixmap.height == 0:
        return False
    pixels = np.frombuffer(pixmap.samples_mv, dtype=np.uint8).reshape(
        pixmap.height, pixmap.width, 3
    )
    background = np.median(pixels, axis=(0, 1))
    ink = np.any(np.abs(pixels - background) > SCAN_ERASURE_COLOR_TOLERANCE, axis=2)
    if np.mean(ink) > 1 - SCAN_ERASURE_MINIMUM_BACKGROUND_FRACTION:
        return False

    def ink_count(bounds: pymupdf.Rect) -> int:
        if bounds.is_empty:
            return 0
        clip = (bounds * matrix).irect & pixmap.irect
        rows = slice(clip.y0 - pixmap.y, clip.y1 - pixmap.y)
        columns = slice(clip.x0 - pixmap.x, clip.x1 - pixmap.x)
        return int(np.count_nonzero(ink[rows, columns]))

    return ink_count(source) - ink_count(source & erased) >= SCAN_SAMPLE_SCALE**2


def _rect(box: BoundingBox) -> pymupdf.Rect:
    return pymupdf.Rect(box.x, box.y, box.x + box.width, box.y + box.height)


def _bounds(rect: pymupdf.Rect) -> BoundingBox:
    return BoundingBox(rect.x0, rect.y0, rect.width, rect.height)
