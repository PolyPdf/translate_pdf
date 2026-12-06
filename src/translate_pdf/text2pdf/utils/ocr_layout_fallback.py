from math import isfinite

import pymupdf

from ...ocr2pdf.model.metadata import BoundingBox, PageMetadata
from ...translate.model.metadata import TranslatedPageMetadata
from ..model.font_asset import FontAsset
from ..model.layout_placement import LayoutPlacement
from ..model.text2pdf_config import Text2PdfConfig
from .background_color import sample_background_color
from .font_coverage import build_font_coverage


def build_ocr_layout_fallback(
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    fonts: tuple[FontAsset, ...],
    config: Text2PdfConfig,
) -> list[LayoutPlacement]:
    coverage = build_font_coverage(
        fonts,
        {
            index: translated.translation.translation
            for index, (source, translated) in enumerate(
                zip(ocr_page.text, translated_page.text, strict=True)
            )
            if source.text.strip() and translated.translation.translation.strip()
        },
    )
    placements: list[LayoutPlacement] = []
    for span_id, (source, translated) in enumerate(
        zip(ocr_page.text, translated_page.text, strict=True)
    ):
        text = translated.translation.translation
        if not source.text.strip() or not text.strip():
            continue
        bounds = source.bounding_box
        rect = (
            pymupdf.Rect(
                bounds.x,
                bounds.y,
                bounds.x + bounds.width,
                bounds.y + bounds.height,
            )
            & page.rect
        )
        if rect.is_empty:
            raise ValueError("OCR layout fallback has an out-of-page source span")
        if config.preserve_style:
            color = sample_background_color(page, rect)
            text_color = "#000000" if _luminance(color) > 0.5 else "#ffffff"
        else:
            color = config.background_color
            text_color = config.text_color
        placements.append(
            LayoutPlacement(
                span_ids=(span_id,),
                bounding_box=BoundingBox(rect.x0, rect.y0, rect.width, rect.height),
                erase_regions=(BoundingBox(rect.x0, rect.y0, rect.width, rect.height),),
                font_index=coverage[span_id][0],
                font_size=_read_font_size(source.font_size),
                text_color=text_color,
                background_color=color,
                alignment="center",
                bold=False,
                italic=False,
                rotation=0,
            )
        )
    return placements


def _read_font_size(value: str) -> float:
    normalized = value.strip()
    for unit in ("px", "pt"):
        if normalized.endswith(unit):
            normalized = normalized[: -len(unit)].strip()
            break
    integer, decimal_point, fractional = normalized.partition(".")
    if not integer.isdecimal() or (decimal_point and not fractional.isdecimal()):
        return 12.0
    size = float(normalized)
    return size if isfinite(size) and size > 0 else 12.0


def _luminance(color: str) -> float:
    red, green, blue = (int(color[index : index + 2], 16) / 255 for index in (1, 3, 5))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue
