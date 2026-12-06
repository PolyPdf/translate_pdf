from collections.abc import Iterator
from dataclasses import replace
from math import isfinite

import pymupdf

from ...ocr2pdf.model.metadata import BoundingBox, PageMetadata
from ..model.constant import LAYOUT_MINIMUM_FONT_SIZE, LAYOUT_MINIMUM_TEXT_SCALE
from ..model.layout_placement import LayoutPlacement
from ..model.lettering_fit import LetteringFit
from ..model.text2pdf_config import Text2PdfConfig


def lettering_candidates(
    placement: LayoutPlacement,
    ocr_page: PageMetadata,
    page_bounds: pymupdf.Rect,
    config: Text2PdfConfig,
    other_boxes: tuple[BoundingBox, ...],
    *,
    use_ocr_bounds: bool,
) -> Iterator[LetteringFit]:
    size = config.font_size or placement.font_size
    minimum_scale = min(1.0, LAYOUT_MINIMUM_FONT_SIZE / size)
    yield LetteringFit(
        placement, config, max(LAYOUT_MINIMUM_TEXT_SCALE, minimum_scale), "planned"
    )
    reduced_padding = replace(config, box_padding_rem=0.0)
    yield LetteringFit(
        placement, reduced_padding, minimum_scale, "reduced_padding_and_size"
    )
    if not use_ocr_bounds:
        return
    source_boxes = [ocr_page.text[index].bounding_box for index in placement.span_ids]
    if not source_boxes or not all(_valid_box(box) for box in source_boxes):
        return
    rect = (
        pymupdf.Rect(
            min(box.x for box in source_boxes),
            min(box.y for box in source_boxes),
            max(box.x + box.width for box in source_boxes),
            max(box.y + box.height for box in source_boxes),
        )
        & page_bounds
    )
    if rect.is_empty or any(
        rect.intersects(
            pymupdf.Rect(box.x, box.y, box.x + box.width, box.y + box.height)
        )
        for box in other_boxes
    ):
        return
    yield LetteringFit(
        replace(
            placement,
            bounding_box=BoundingBox(rect.x0, rect.y0, rect.width, rect.height),
        ),
        reduced_padding,
        minimum_scale,
        "ocr_bounds",
    )


def _valid_box(box: BoundingBox) -> bool:
    return (
        all(isfinite(value) for value in (box.x, box.y, box.width, box.height))
        and box.width > 0
        and box.height > 0
    )


def overlaps_preserved_lettering(
    placement: LayoutPlacement, preserved_placements: list[LayoutPlacement]
) -> bool:
    return any(
        pymupdf.Rect(box.x, box.y, box.x + box.width, box.y + box.height).intersects(
            pymupdf.Rect(
                region.x, region.y, region.x + region.width, region.y + region.height
            )
        )
        for box in (placement.bounding_box, *placement.erase_regions)
        for preserved in preserved_placements
        for region in preserved.erase_regions
    )
