from dataclasses import replace
from itertools import groupby, pairwise
from statistics import median
from unicodedata import name

import pymupdf
from PIL import Image, ImageChops

from ...ocr2pdf.model.metadata import BoundingBox, PageMetadata, TextMetadata
from ..model.constant import (
    PDF_POINTS_PER_REM,
    SCAN_BOX_TOLERANCE,
    SCAN_MAX_PIXELS,
    SCAN_SAMPLE_SCALE,
    SCAN_WHITE_THRESHOLD,
)
from ..model.layout_placement import LayoutPlacement
from ..model.text2pdf_config import Text2PdfConfig


def _ink_rows(page: pymupdf.Page) -> list[pymupdf.Rect]:
    scale = SCAN_SAMPLE_SCALE
    if page.rect.get_area() * scale**2 > SCAN_MAX_PIXELS:
        return []
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB)
    red, green, blue = Image.frombytes(
        "RGB", (pix.width, pix.height), pix.samples
    ).split()
    if (
        ImageChops.difference(red, green).getbbox()
        or ImageChops.difference(red, blue).getbbox()
    ):
        return []
    if red.histogram()[255] < pix.width * pix.height / 2:
        return []
    ink = red.point([255 if v < SCAN_WHITE_THRESHOLD else 0 for v in range(256)])
    rows = []
    for filled, group in groupby(
        enumerate(ink.getprojection()[1]), key=lambda item: bool(item[1])
    ):
        if not filled:
            continue
        indices = [y for y, _ in group]
        top, bottom = indices[0], indices[-1] + 1
        extent = ink.crop((0, top, pix.width, bottom)).getbbox()
        assert extent is not None
        rows.append(
            pymupdf.Rect(
                extent[0] / scale, top / scale, extent[2] / scale, bottom / scale
            )
        )
    return rows


def measured_scan_layout(
    page: pymupdf.Page,
    ocr: PageMetadata,
    placements: list[LayoutPlacement],
    config: Text2PdfConfig,
) -> list[LayoutPlacement] | None:
    """Use measured line bands only when all page ink agrees with a single column."""
    if len(placements) < 2 or len(placements) != len(ocr.text):
        return None
    if not _placements_support_scan_measurement(placements):
        return None
    if not page.get_images() or page.get_text("text").strip():
        return None
    rows = _ink_rows(page)
    if len(rows) != len(placements):
        return None

    sizes = _scan_line_sizes(rows, ocr, placements)
    if sizes is None:
        return None
    geometry = _consistent_scan_geometry(rows, sizes)
    if geometry is None:
        return None
    return _build_scan_placements(page, rows, placements, config, geometry)


def _placements_support_scan_measurement(
    placements: list[LayoutPlacement],
) -> bool:
    return all(
        len(placement.span_ids) == 1
        and placement.alignment == "left"
        and not placement.rotation
        and not placement.bold
        and not placement.italic
        and placement.background_color.lower() == "#ffffff"
        and placement.text_color.lower() == "#000000"
        for placement in placements
    )


def _scan_line_sizes(
    rows: list[pymupdf.Rect],
    ocr: PageMetadata,
    placements: list[LayoutPlacement],
) -> list[float] | None:
    reference = pymupdf.Font("helv")
    sizes: list[float] = []
    for row, placement in zip(rows, placements, strict=True):
        source = ocr.text[placement.span_ids[0]]
        size = _scan_row_font_size(row, source, reference)
        if size is None:
            return None
        sizes.append(size)

    return sizes


def _scan_row_font_size(
    row: pymupdf.Rect,
    source: TextMetadata,
    reference: pymupdf.Font,
) -> float | None:
    line = source.text.strip()
    if not _is_single_latin_line(line):
        return None
    box = source.bounding_box
    hint = pymupdf.Rect(box.x, box.y, box.x + box.width, box.y + box.height)
    if max(abs(row[index] - hint[index]) for index in range(4)) > SCAN_BOX_TOLERANCE:
        return None
    advance = reference.text_length(line, fontsize=1)
    if advance <= 0 or row.width <= row.height:
        return None
    return row.width / advance


def _is_single_latin_line(line: str) -> bool:
    return bool(line) and len(line.splitlines()) == 1 and not any(
        character.isalpha() and "LATIN" not in name(character, "")
        for character in line
    )


def _consistent_scan_geometry(
    rows: list[pymupdf.Rect], sizes: list[float]
) -> tuple[float, float, float] | None:
    # Require consistent type size, left margin and line spacing. Mixed headings,
    # columns, pictures and incomplete OCR stay on the ordinary visual layout.
    size = median(sizes)
    steps = [b.y0 - a.y0 for a, b in pairwise(rows)]
    pitch = median(steps)
    if (
        max(sizes) - min(sizes) > size * 0.1
        or max(r.x0 for r in rows) - min(r.x0 for r in rows) > SCAN_BOX_TOLERANCE
        or max(steps) - min(steps) > pitch * 0.1
        or pitch > size * 3
    ):
        return None
    left = min(row.x0 for row in rows)
    return size, pitch, left


def _build_scan_placements(
    page: pymupdf.Page,
    rows: list[pymupdf.Rect],
    placements: list[LayoutPlacement],
    config: Text2PdfConfig,
    geometry: tuple[float, float, float],
) -> list[LayoutPlacement] | None:
    size, pitch, left = geometry
    padding = config.box_padding_rem * PDF_POINTS_PER_REM
    result: list[LayoutPlacement] = []
    for i, (row, placement) in enumerate(zip(rows, placements, strict=True)):
        # Use the same offset for every row, including the last one. The white
        # space to the right is available because every foreground pixel was
        # assigned to a source line above.
        top = max(page.rect.y0, row.y0 - padding)
        next_top = rows[i + 1].y0 if i + 1 < len(rows) else row.y0 + pitch
        bottom = min(page.rect.y1, next_top - padding)
        x = max(page.rect.x0, left - padding)
        if bottom <= top or bottom < row.y1:
            return None
        erase = (row + (-1, -1, 1, 1)) & page.rect
        result.append(
            replace(
                placement,
                font_size=config.font_size or max(0.5, round(size * 2) / 2),
                bounding_box=BoundingBox(x, top, page.rect.x1 - x, bottom - top),
                erase_regions=(
                    BoundingBox(erase.x0, erase.y0, erase.width, erase.height),
                ),
            )
        )
    return result
