"""Place lettering on born-digital pages from extracted text geometry."""

from dataclasses import replace

import pymupdf

from ...ocr2pdf.model.metadata import BoundingBox, PageMetadata
from ...ocr2pdf.utils.paragraphs import has_wide_characters
from ..model.constant import PDF_POINTS_PER_REM
from ..model.layout_placement import LayoutPlacement
from ..model.text2pdf_config import Text2PdfConfig
from .text_line_grouping import _read_font_size


def align_native_source_bounds(
    page: pymupdf.Page,
    placements: list[LayoutPlacement],
    ocr: PageMetadata,
    config: Text2PdfConfig,
) -> list[LayoutPlacement] | None:
    """Replace estimated boxes with source boxes when the PDF has a text layer.

    Each source paragraph gets its own placement, so a model grouping cannot
    run paragraphs together. The model still decides their style. Returns
    ``None`` for pages with images, East Asian text or no native text.
    """
    if (
        page.get_images()
        or not page.get_texttrace()
        or any(has_wide_characters(span.text) for span in ocr.text)
    ):
        return None
    return [
        _aligned_placement(page, replace(placement, span_ids=(span_id,)), ocr, config)
        for placement in placements
        for span_id in placement.span_ids
    ]


def _aligned_placement(
    page: pymupdf.Page,
    placement: LayoutPlacement,
    ocr: PageMetadata,
    config: Text2PdfConfig,
) -> LayoutPlacement:
    padding = config.box_padding_rem * PDF_POINTS_PER_REM
    span_id = placement.span_ids[0]
    item = ocr.text[span_id]
    size = config.font_size or _read_font_size(item.font_size)
    source, column, others = _page_geometry(span_id, ocr)
    area = _widened_area(placement.alignment, source, column, others)
    # Replacement fonts often need more height than the source. Borrow up to one
    # font size from the gap below, stopping before the next line of text.
    next_top = min(
        (
            other.y0
            for other in others
            if other.y0 > area.y0 and other.x0 < area.x1 and other.x1 > area.x0
        ),
        default=page.rect.y1,
    )
    bottom = max(area.y1, min(area.y1 + padding + size, next_top))
    # The renderer insets by the padding, leaving the source area for the text.
    bounds = (
        pymupdf.Rect(area.x0 - padding, area.y0 - padding, area.x1 + padding, bottom)
        & page.rect
    )
    return replace(
        placement,
        bounding_box=BoundingBox(bounds.x0, bounds.y0, bounds.width, bounds.height),
        erase_regions=(item.bounding_box,),
        font_size=size,
    )


def _page_geometry(
    span_id: int, ocr: PageMetadata
) -> tuple[pymupdf.Rect, pymupdf.Rect, list[pymupdf.Rect]]:
    """Return this text's area, the page's text column and all other text."""
    source = pymupdf.Rect()
    column = pymupdf.Rect()
    others: list[pymupdf.Rect] = []
    for index, span in enumerate(ocr.text):
        if not span.text.strip():
            continue
        box = span.bounding_box
        rect = pymupdf.Rect(box.x, box.y, box.x + box.width, box.y + box.height)
        column |= rect
        if index == span_id:
            source |= rect
        else:
            others.append(rect)
    return source, column, others


def _widened_area(
    alignment: str,
    source: pymupdf.Rect,
    column: pymupdf.Rect,
    others: list[pymupdf.Rect],
) -> pymupdf.Rect:
    """Widen a short line into the free part of the page's text column.

    A translated title or closing line is often wider than its source, and
    keeping the source width would shrink it.
    """
    widened = pymupdf.Rect(source)
    if alignment == "center":
        center = (source.x0 + source.x1) / 2
        half_width = min(center - column.x0, column.x1 - center)
        widened.x0 = min(source.x0, center - half_width)
        widened.x1 = max(source.x1, center + half_width)
    elif alignment == "right":
        widened.x0 = column.x0
    else:
        widened.x1 = column.x1
    # Never grow into text that sits beside this group, such as a second column.
    return source if any(widened.intersects(other) for other in others) else widened
