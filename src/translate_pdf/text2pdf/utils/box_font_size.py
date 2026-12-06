from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from math import isfinite
from typing import cast
from unicodedata import name

import pymupdf

from ...ocr2pdf.model.metadata import PageMetadata
from ...translate.model.metadata import TranslatedPageMetadata
from ..model.constant import UNMEASURED_LETTERING_SIZE
from ..model.layout_placement import LayoutPlacement

type TextTraceCharacter = tuple[
    int, int, tuple[float, float], tuple[float, float, float, float]
]


def uses_non_latin_script(text: str) -> bool:
    """Classify the letters in a span, ignoring spaces, numbers and punctuation."""
    latin = non_latin = 0
    for character in text:
        if character.isalpha():
            if "LATIN" in name(character, ""):
                latin += 1
            else:
                non_latin += 1
    return non_latin > 0 and non_latin >= latin


def size_visual_placements(
    page: pymupdf.Page,
    placements: list[LayoutPlacement],
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
) -> list[LayoutPlacement]:
    """Set a preferred size before the renderer fits the translation in its box."""
    traces = page.get_texttrace()
    result: list[LayoutPlacement] = []
    for placement in placements:
        regions = _placement_regions(placement)
        counts = _count_overlapping_text_sizes(traces, regions)
        preferred = placement.font_size
        if any(
            uses_non_latin_script(ocr_page.text[i].text)
            or uses_non_latin_script(translated_page.text[i].translation.translation)
            for i in placement.span_ids
        ):
            preferred = UNMEASURED_LETTERING_SIZE
        if counts:
            size, count = counts.most_common(1)[0]
            if count * 2 > counts.total():
                preferred = size
        result.append(replace(placement, font_size=preferred))
    return result


def _placement_regions(placement: LayoutPlacement) -> list[pymupdf.Rect]:
    return [
        pymupdf.Rect(box.x, box.y, box.x + box.width, box.y + box.height)
        for box in placement.erase_regions
    ]


def _count_overlapping_text_sizes(
    traces: Sequence[object], regions: list[pymupdf.Rect]
) -> Counter[float]:
    counts: Counter[float] = Counter()
    for raw_trace in traces:
        sample = _overlapping_trace(raw_trace, regions)
        if sample is None:
            continue
        size, characters, overlaps = sample
        for codepoint, _, _, character_bounds in characters:
            if chr(codepoint).isspace():
                continue
            if _glyph_center_overlaps(character_bounds, overlaps):
                counts[size] += 1
    return counts


def _overlapping_trace(
    raw_trace: object,
    regions: list[pymupdf.Rect],
) -> tuple[float, Sequence[TextTraceCharacter], list[pymupdf.Rect]] | None:
    trace = cast(dict[str, object], raw_trace)
    size = float(cast(float, trace["size"]))
    if not _is_supported_trace(trace, size):
        return None
    bounds = pymupdf.Rect(cast(Sequence[float], trace["bbox"]))
    overlaps = [region for region in regions if region.intersects(bounds)]
    if not overlaps:
        return None
    characters = cast(Sequence[TextTraceCharacter], trace["chars"])
    return size, characters, overlaps


def _is_supported_trace(trace: dict[str, object], size: float) -> bool:
    return (
        trace["type"] in (0, 1)
        and cast(float, trace["opacity"]) > 0
        and isfinite(size)
        and size > 0
    )


def _glyph_center_overlaps(
    bounds: tuple[float, float, float, float],
    regions: list[pymupdf.Rect],
) -> bool:
    x0, y0, x1, y1 = bounds
    center_x, center_y = (x0 + x1) / 2, (y0 + y1) / 2
    return any(
        region.x0 <= center_x <= region.x1
        and region.y0 <= center_y <= region.y1
        for region in regions
    )
