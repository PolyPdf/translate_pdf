from math import ceil, floor, sqrt
from typing import cast

import cv2
import numpy as np
import pymupdf
from numpy.typing import NDArray

from ...ocr2pdf.model.metadata import BoundingBox
from ..model.constant import (
    ENCLOSURE_COLOR_TOLERANCE,
    ENCLOSURE_EDGE_INSET,
    ENCLOSURE_HEIGHT_FRACTIONS,
    ENCLOSURE_MAX_PIXELS,
    ENCLOSURE_PIXELS_PER_POINT,
)
from ..model.layout_placement import LayoutPlacement


def enclosed_text_boxes(
    page: pymupdf.Page, placements: list[LayoutPlacement]
) -> dict[int, list[BoundingBox]]:
    """Find usable rectangles inside isolated labels, cells and speech bubbles."""
    scale = min(
        ENCLOSURE_PIXELS_PER_POINT, sqrt(ENCLOSURE_MAX_PIXELS / page.rect.get_area())
    )
    matrix = pymupdf.Matrix(scale, scale)
    pix = _background_pixmap(page, placements, matrix)
    pixels = np.frombuffer(pix.samples_mv, dtype=np.uint8).reshape(
        pix.height, pix.width, 3
    )
    origin = pymupdf.Point(pix.x, pix.y)

    def pixel_box(box: BoundingBox) -> pymupdf.IRect:
        rect = (
            pymupdf.Rect(box.x, box.y, box.x + box.width, box.y + box.height) * matrix
        )
        return (rect - (origin.x, origin.y, origin.x, origin.y)).irect

    sources = [[pixel_box(box) for box in p.erase_regions] for p in placements]
    result: dict[int, list[BoundingBox]] = {}
    for index, placement in enumerate(placements):
        area = pixel_box(placement.bounding_box)
        for region in sources[index]:
            area |= region
        # A component which reaches this window's edge is unbounded or ambiguous.
        dx, dy = max(32, area.width), max(32, area.height)
        window = (area + (-dx, -dy, dx, dy)) & pymupdf.IRect(
            0, 0, pix.width, pix.height
        )
        if window.is_empty:
            continue
        offset = (window.x0, window.y0, window.x0, window.y0)
        local = [r - offset for r in sources[index]]
        if any(r.is_empty or not window.contains(r) for r in sources[index]):
            continue
        crop = pixels[window.y0 : window.y1, window.x0 : window.x1]
        found = _interior(crop, local, placement.background_color)
        if found is None:
            continue
        bounds, clear = found
        bounds = bounds + offset
        if any(
            bounds.intersects(region)
            for other, regions in enumerate(sources)
            if index != other
            for region in regions
        ):
            continue
        result[index] = [
            BoundingBox(
                (bounds.x0 + r.x0 + origin.x) / scale,
                (bounds.y0 + r.y0 + origin.y) / scale,
                r.width / scale,
                r.height / scale,
            )
            for r in _centered_rectangles(clear, scale, placement.rotation)
        ]
    return result


def _background_pixmap(
    page: pymupdf.Page, placements: list[LayoutPlacement], matrix: pymupdf.Matrix
) -> pymupdf.Pixmap:
    # A redaction removes a native glyph when its bounds intersect the region.
    # Measure that same background, including the artwork under glyph overhangs.
    if not page.get_texttrace():
        return page.get_pixmap(
            matrix=matrix, colorspace=pymupdf.csRGB, alpha=False, annots=False
        )
    with pymupdf.open() as scratch:
        scratch.insert_pdf(
            page.parent,
            from_page=page.number,
            to_page=page.number,
            links=False,
            annots=False,
            widgets=False,
        )
        background = scratch[0]
        for placement in placements:
            for b in placement.erase_regions:
                background.add_redact_annot(
                    (b.x, b.y, b.x + b.width, b.y + b.height),
                    fill=False,
                    cross_out=False,
                )
        background.apply_redactions(
            images=pymupdf.PDF_REDACT_IMAGE_NONE,
            graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        )
        return background.get_pixmap(
            matrix=matrix, colorspace=pymupdf.csRGB, alpha=False, annots=False
        )


def _interior(
    pixels: NDArray[np.uint8], regions: list[pymupdf.IRect], color: str
) -> tuple[pymupdf.IRect, NDArray[np.uint8]] | None:
    rgb = [int(color[i : i + 2], 16) for i in (1, 3, 5)]
    mask = cv2.inRange(
        pixels,
        tuple(max(0, c - ENCLOSURE_COLOR_TOLERANCE) for c in rgb),
        tuple(min(255, c + ENCLOSURE_COLOR_TOLERANCE) for c in rgb),
    )
    _, labels, stats, _ = cv2.connectedComponentsWithStats(
        mask, connectivity=4, ltype=cv2.CV_32S
    )
    # CV_32S is int32; OpenCV's stubs allow floating-point labels too.
    labels = cast(NDArray[np.int32], labels)
    owner = 0
    for r in regions:
        if (
            r.is_empty
            or r.x0 < 0
            or r.y0 < 0
            or r.x1 > mask.shape[1]
            or r.y1 > mask.shape[0]
        ):
            return None
        counts = np.bincount(labels[r.y0 : r.y1, r.x0 : r.x1].ravel())
        counts[0] = 0
        label = int(counts.argmax())
        if not label or (owner and label != owner) or counts[label] < r.get_area() / 3:
            return None
        owner = label
    x, y, w, h, _ = (int(value) for value in stats[owner])
    if x == 0 or y == 0 or x + w == mask.shape[1] or y + h == mask.shape[0]:
        return None
    bounds = pymupdf.IRect(x, y, x + w, y + h)
    clear = (labels[y : y + h, x : x + w] == owner).astype(np.uint8)
    contours, _ = cv2.findContours(clear, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    outline = cv2.drawContours(np.zeros_like(clear), contours, -1, 1, cv2.FILLED)
    for r in regions:
        if not bounds.contains(r):
            return None
        ys, xs = slice(r.y0 - y, r.y1 - y), slice(r.x0 - x, r.x1 - x)
        if not outline[ys, xs].all():
            return None
        # Only the source lettering scheduled for erasure becomes usable space.
        clear[ys, xs] = 1
    return bounds, clear


def _centered_rectangles(
    clear: NDArray[np.uint8], scale: float, rotation: int
) -> list[pymupdf.IRect]:
    inset = ceil(ENCLOSURE_EDGE_INSET * scale)
    kernel = np.ones((2 * inset + 1, 2 * inset + 1), np.uint8)
    safe = cv2.erode(clear, kernel, borderType=cv2.BORDER_CONSTANT, borderValue=0)
    sideways = rotation in (90, 270)
    if sideways:
        safe = safe.T
    height, width = safe.shape
    rects: list[pymupdf.IRect] = []
    for fraction in ENCLOSURE_HEIGHT_FRACTIONS:
        top = max(inset, floor(height * (1 - fraction) / 2))
        if height <= 2 * top:
            continue
        blocked = np.flatnonzero(~safe[top : height - top].all(axis=0))
        left = blocked[blocked < width / 2]
        right = blocked[blocked >= width / 2]
        margin = max(
            int(left[-1]) + 1 if left.size else 0,
            width - int(right[0]) if right.size else 0,
        )
        if width <= 2 * margin:
            continue
        rect = pymupdf.IRect(margin, top, width - margin, height - top)
        if sideways:
            rect = pymupdf.IRect(rect.y0, rect.x0, rect.y1, rect.x1)
        if not any(previous.contains(rect) for previous in rects):
            rects.append(rect)
    return list(reversed(rects))
