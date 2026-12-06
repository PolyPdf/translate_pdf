from dataclasses import replace
from math import isfinite
from statistics import median
from typing import cast

import pymupdf

from ...ocr2pdf.model.metadata import BoundingBox, PageMetadata
from ...translate.model.metadata import TranslatedPageMetadata
from ..model.font_asset import FontAsset
from ..model.layout_placement import LayoutPlacement
from .box_font_size import uses_non_latin_script
from .font_coverage import build_font_coverage

type TraceCharacter = tuple[
    int, tuple[int, int], tuple[float, float], tuple[float, float, float, float]
]


def native_vertical_columns(
    page: pymupdf.Page,
    placements: list[LayoutPlacement],
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    fonts: tuple[FontAsset, ...],
) -> list[LayoutPlacement] | None:
    """Set Latin translations along the measured columns of a plain vertical page."""
    styles = {i: placement for placement in placements for i in placement.span_ids}
    if not _supports_vertical_layout(page, styles, ocr_page):
        return None
    # A model placement can group several distinct columns. Retain its styling,
    # but locate each translation independently using the source span.
    columns = _printed_columns(page)
    if not columns:
        return None
    grouped = _group_source_spans_by_column(
        page, columns, styles, ocr_page, translated_page
    )
    if grouped is None:
        return None
    members, source_extents = grouped
    return _build_vertical_placements(
        page, columns, members, source_extents, styles, ocr_page, translated_page, fonts
    )


def _supports_vertical_layout(
    page: pymupdf.Page,
    styles: dict[int, LayoutPlacement],
    ocr_page: PageMetadata,
) -> bool:
    return bool(styles) and not (page.first_annot or page.first_widget or page.first_link) and any(
        uses_non_latin_script(ocr_page.text[span_id].text) for span_id in styles
    )


def _build_vertical_placements(
    page: pymupdf.Page,
    columns: list[tuple[pymupdf.Rect, float]],
    members: list[list[int]],
    source_extents: list[pymupdf.Rect],
    styles: dict[int, LayoutPlacement],
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    fonts: tuple[FontAsset, ...],
) -> list[LayoutPlacement] | None:
    result: list[LayoutPlacement] = []
    centers = [(ink.x0 + ink.x1) / 2 for ink, _ in columns]
    for index, (ink, size) in enumerate(columns):
        ids = members[index]
        extent = source_extents[index]
        half_width = _column_half_width(
            page, columns, centers, index, ink, size, extent, ids, ocr_page
        )
        if half_width is None:
            return None
        font_index = _column_font_index(ids, styles, translated_page, fonts)
        if font_index is None:
            return None
        result.append(_vertical_column_placement(
            ink, size, ids, styles[ids[0]], centers[index], half_width, font_index
        ))
    return sorted(result, key=lambda placement: placement.span_ids[0])


def _vertical_column_placement(
    ink: pymupdf.Rect,
    size: float,
    span_ids: list[int],
    style: LayoutPlacement,
    center: float,
    half_width: float,
    font_index: int,
) -> LayoutPlacement:
    return replace(
        style,
        span_ids=tuple(span_ids),
        rotation=90,
        alignment="center",
        font_size=size,
        font_index=font_index,
        bounding_box=BoundingBox(
            center - half_width, ink.y0, 2 * half_width, ink.height
        ),
        erase_regions=(BoundingBox(ink.x0, ink.y0, ink.width, ink.height),),
    )


def _group_source_spans_by_column(
    page: pymupdf.Page,
    columns: list[tuple[pymupdf.Rect, float]],
    styles: dict[int, LayoutPlacement],
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
) -> tuple[list[list[int]], list[pymupdf.Rect]] | None:
    members: list[list[int]] = [[] for _ in columns]
    source_extents = [pymupdf.Rect() for _ in columns]
    for span_id in sorted(styles):
        source = ocr_page.text[span_id]
        target = translated_page.text[span_id].translation.translation
        bounds = source.bounding_box
        hint = pymupdf.Rect(
            bounds.x, bounds.y, bounds.x + bounds.width, bounds.y + bounds.height
        )
        if uses_non_latin_script(target) or hint.is_empty or not page.rect.contains(hint):
            return None
        owners = [
            index
            for index, (ink, _) in enumerate(columns)
            if (ink & hint).get_area() >= 0.5 * hint.get_area()
        ]
        if len(owners) != 1:
            return None
        owner = owners[0]
        members[owner].append(span_id)
        source_extents[owner] |= hint
    return members, source_extents


def _column_half_width(
    page: pymupdf.Page,
    columns: list[tuple[pymupdf.Rect, float]],
    centers: list[float],
    index: int,
    ink: pymupdf.Rect,
    size: float,
    extent: pymupdf.Rect,
    span_ids: list[int],
    ocr_page: PageMetadata,
) -> float | None:
    if (
        not uses_non_latin_script("".join(ocr_page.text[i].text for i in span_ids))
        or extent.y0 > ink.y0 + size
        or extent.y1 < ink.y1 - size
    ):
        return None
    center = centers[index]
    half_width = min(center - page.rect.x0, page.rect.x1 - center)
    if index:
        half_width = min(half_width, (center - centers[index - 1]) / 2)
    if index + 1 < len(columns):
        half_width = min(half_width, (centers[index + 1] - center) / 2)
    if half_width < ink.width / 2:
        return None
    return half_width


def _column_font_index(
    span_ids: list[int],
    styles: dict[int, LayoutPlacement],
    translated_page: TranslatedPageMetadata,
    fonts: tuple[FontAsset, ...],
) -> int | None:
    font_index = styles[span_ids[0]].font_index
    if all(styles[span_id].font_index == font_index for span_id in span_ids):
        return font_index
    text = "".join(
        translated_page.text[span_id].translation.translation for span_id in span_ids
    )
    try:
        supported = build_font_coverage(fonts, {0: text})[0]
    except ValueError:
        return None
    return font_index if font_index in supported else supported[0]


def _printed_columns(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, float]]:
    """Group upright glyphs by their horizontal projection, including punctuation."""
    if not _has_only_text_operations(page):
        return []
    glyphs = _read_printed_glyphs(page)
    if glyphs is None:
        return []
    return _group_printed_glyphs(glyphs)


def _has_only_text_operations(page: pymupdf.Page) -> bool:
    return all(
        entry[0] in {"fill-text", "stroke-text"} for entry in page.get_bboxlog()
    )


def _read_printed_glyphs(
    page: pymupdf.Page,
) -> list[tuple[pymupdf.Rect, float]] | None:
    glyphs: list[tuple[pymupdf.Rect, float]] = []
    for trace in page.get_texttrace():
        trace_glyphs = _read_trace_glyphs(page, cast(dict[str, object], trace))
        if trace_glyphs is None:
            return None
        glyphs.extend(trace_glyphs)
    return glyphs


def _read_trace_glyphs(
    page: pymupdf.Page, trace: dict[str, object]
) -> list[tuple[pymupdf.Rect, float]] | None:
    size = cast(float, trace["size"])
    opacity = cast(float, trace["opacity"])
    writing_mode = cast(int, trace["wmode"])
    characters = cast(tuple[TraceCharacter, ...], trace["chars"])
    if not _is_supported_text_trace(size, opacity, writing_mode, characters):
        return None
    glyphs: list[tuple[pymupdf.Rect, float]] = []
    for codepoint, _, _, bounds in characters:
        if chr(codepoint).isspace():
            continue
        glyph = pymupdf.Rect(bounds)
        if glyph.is_empty or not page.rect.contains(glyph):
            return None
        glyphs.append((glyph, size))
    return glyphs


def _is_supported_text_trace(
    size: float,
    opacity: float,
    writing_mode: int,
    characters: tuple[TraceCharacter, ...],
) -> bool:
    return (
        isfinite(size)
        and size > 0
        and opacity > 0
        and (writing_mode != 0 or len(characters) <= 1)
    )


def _group_printed_glyphs(
    glyphs: list[tuple[pymupdf.Rect, float]],
) -> list[tuple[pymupdf.Rect, float]]:
    columns: list[pymupdf.Rect] = []
    groups: list[list[tuple[pymupdf.Rect, float]]] = []
    for glyph, size in sorted(glyphs, key=lambda item: item[0].x0):
        _add_printed_glyph(glyph, size, columns, groups)
    result: list[tuple[pymupdf.Rect, float]] = []
    for ink, group in zip(columns, groups, strict=True):
        column = _build_printed_column(ink, group)
        if column is None:
            return []
        result.append(column)
    return result


def _add_printed_glyph(
    glyph: pymupdf.Rect,
    size: float,
    columns: list[pymupdf.Rect],
    groups: list[list[tuple[pymupdf.Rect, float]]],
) -> None:
    if not columns or glyph.x0 >= columns[-1].x1:
        columns.append(pymupdf.Rect(glyph))
        groups.append([])
    else:
        columns[-1] |= glyph
    groups[-1].append((glyph, size))


def _build_printed_column(
    ink: pymupdf.Rect,
    group: list[tuple[pymupdf.Rect, float]],
) -> tuple[pymupdf.Rect, float] | None:
    if len(group) < 2 or ink.height < 2.5 * ink.width:
        return None
    size = median(font_size for _, font_size in group)
    if not _is_continuous_glyph_run(group, size, ink.y0):
        return None
    return ink, size


def _is_continuous_glyph_run(
    group: list[tuple[pymupdf.Rect, float]],
    size: float,
    start_y: float,
) -> bool:
    # Separate blocks can share an x coordinate, for example a header above
    # a paragraph. Only join a continuous run of printed glyphs.
    bottom = start_y
    for glyph, _ in sorted(group, key=lambda item: item[0].y0):
        if glyph.y0 > bottom + size:
            return False
        bottom = max(bottom, glyph.y1)
    return True
