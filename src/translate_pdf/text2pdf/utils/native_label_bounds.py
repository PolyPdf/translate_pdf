from collections import defaultdict
from dataclasses import replace
from typing import cast
from unicodedata import normalize

import pymupdf

from ...ocr2pdf.model.metadata import BoundingBox, PageMetadata
from ..model.layout_placement import LayoutPlacement


def _label_key(text: str) -> str:
    return "".join(normalize("NFKC", text).split())


def align_native_label_erasure(
    page: pymupdf.Page, placements: list[LayoutPlacement], ocr: PageMetadata
) -> list[LayoutPlacement]:
    """Repair a misplaced erase box for a positively identified native label."""
    labels = _collect_native_labels(page)
    result = placements.copy()
    for index, placement in enumerate(placements):
        aligned = _aligned_native_label_placement(placement, ocr, labels)
        if aligned is not None:
            result[index] = aligned
    return result


def _collect_native_labels(page: pymupdf.Page) -> dict[str, list[pymupdf.Rect]]:
    labels: dict[str, list[pymupdf.Rect]] = defaultdict(list)
    for trace in page.get_texttrace():
        bounds = _native_label_bounds(trace)
        if bounds is None:
            continue
        text = "".join(chr(char[0]) for char in trace["chars"])
        labels[_label_key(text)].append(bounds)
    return labels


def _native_label_bounds(trace: dict[str, object]) -> pymupdf.Rect | None:
    bounds = pymupdf.Rect(trace["bbox"])
    trace_type = cast(int, trace["type"])
    opacity = cast(float, trace["opacity"])
    direction = cast(tuple[float, float], trace["dir"])
    size = cast(float, trace["size"])
    if (
        trace_type not in (0, 1)
        or opacity <= 0
        or direction != (1.0, 0.0)
        or bounds.is_empty
        or bounds.height > 1.5 * size
    ):
        return None
    return bounds


def _aligned_native_label_placement(
    placement: LayoutPlacement,
    ocr: PageMetadata,
    labels: dict[str, list[pymupdf.Rect]],
) -> LayoutPlacement | None:
    if len(placement.span_ids) != 1 or len(placement.erase_regions) != 1:
        return None
    box = placement.erase_regions[0]
    erased = pymupdf.Rect(box.x, box.y, box.x + box.width, box.y + box.height)
    key = _label_key(ocr.text[placement.span_ids[0]].text)
    nearby = _nearby_native_labels(erased, labels.get(key, ()))
    if len(nearby) != 1 or erased.intersects(nearby[0]):
        return None
    label = nearby[0]
    return replace(
        placement,
        erase_regions=(BoundingBox(label.x0, label.y0, label.width, label.height),),
    )


def _nearby_native_labels(
    erased: pymupdf.Rect,
    labels: list[pymupdf.Rect] | tuple[pymupdf.Rect, ...],
) -> list[pymupdf.Rect]:
    return [label for label in labels if _matches_erasure_region(erased, label)]


def _matches_erasure_region(
    erased: pymupdf.Rect,
    label: pymupdf.Rect,
) -> bool:
    # Require horizontal agreement and at most one line of vertical drift.
    overlap = min(erased.x1, label.x1) - max(erased.x0, label.x0)
    return (
        overlap >= 0.75 * label.width
        and abs(erased.y0 - label.y0) <= 2 * label.height
    )
