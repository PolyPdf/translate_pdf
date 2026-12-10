from itertools import pairwise
from math import isfinite
from statistics import median
from typing import cast
from unicodedata import normalize

import pymupdf

from ...ocr2pdf.model.metadata import BoundingBox, PageMetadata
from ...translate.model.metadata import TranslatedPageMetadata
from ..model.constant import (
    NATIVE_TEXT_ALIGNMENT_TOLERANCE,
    NATIVE_TEXT_ERASURE_PADDING,
    NATIVE_TEXT_LINE_PITCH_TOLERANCE,
    NATIVE_TEXT_MINIMUM_LINE_PITCH_RATIO,
    NATIVE_TEXT_SIZE_TOLERANCE,
    PDF_POINTS_PER_REM,
)
from ..model.font_asset import FontAsset
from ..model.layout_placement import LayoutPlacement
from ..model.text2pdf_config import Text2PdfConfig
from .font_coverage import build_font_coverage

NativeLine = tuple[str, pymupdf.Rect, float, str, int, float]


def build_native_text_layout(
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    fonts: tuple[FontAsset, ...],
    config: Text2PdfConfig,
) -> list[LayoutPlacement] | None:
    """Use native PDF geometry when OCR confirms the lines of a plain text page."""
    if not _supports_native_layout(page, ocr_page, translated_page, fonts):
        return None

    native_lines = _read_native_lines(page)
    if (
        native_lines is None
        or len(native_lines) != len(ocr_page.text)
        or not _has_uniform_native_style(native_lines)
    ):
        return None

    translations = _translated_native_texts(native_lines, ocr_page, translated_page)
    if translations is None:
        return None
    font_index = _shared_font_index(fonts, translations)
    if font_index is None:
        return None
    geometry = _native_text_geometry(page, native_lines, config)
    if geometry is None:
        return None
    return _build_native_placements(
        page, native_lines, config, font_index, geometry
    )


def _supports_native_layout(
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    fonts: tuple[FontAsset, ...],
) -> bool:
    return not (
        page.rotation
        or page.get_images()
        or page.get_drawings()
        or len(ocr_page.text) < 2
        or len(ocr_page.text) != len(translated_page.text)
        or not fonts
    )


def _has_uniform_native_style(native_lines: list[NativeLine]) -> bool:
    return len({line[3] for line in native_lines}) == 1 and len(
        {line[4] for line in native_lines}
    ) == 1


def _translated_native_texts(
    native_lines: list[NativeLine],
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
) -> dict[int, str] | None:
    texts: dict[int, str] = {}
    for index, (native_line, source, translated) in enumerate(
        zip(native_lines, ocr_page.text, translated_page.text, strict=True)
    ):
        native_text, native_box, _, _, _, _ = native_line
        if (
            not source.text.strip()
            or not translated.translation.translation.strip()
            or not _matches_native_line(
                native_text, native_box, source.text, source.bounding_box
            )
            or _normalize_text(source.text)
            != _normalize_text(translated.translation.source_text)
        ):
            return None
        texts[index] = translated.translation.translation
    return texts


def _shared_font_index(
    fonts: tuple[FontAsset, ...], texts: dict[int, str]
) -> int | None:
    font_coverage = build_font_coverage(fonts, texts)
    if not font_coverage:
        return None
    return min(
        range(len(fonts)),
        key=lambda font_index: sum(
            candidates.index(font_index) for candidates in font_coverage.values()
        ),
    )


def _native_text_geometry(
    page: pymupdf.Page,
    native_lines: list[NativeLine],
    config: Text2PdfConfig,
) -> tuple[float, float, float] | None:
    boxes = [line[1] for line in native_lines]
    sizes = [line[5] for line in native_lines]
    baselines = [line[2] for line in native_lines]
    left_positions = [box.x0 for box in boxes]
    line_pitches = [following - current for current, following in pairwise(baselines)]
    size = median(sizes)
    pitch = median(line_pitches)
    if (
        max(sizes) - min(sizes) > NATIVE_TEXT_SIZE_TOLERANCE
        or max(left_positions) - min(left_positions)
        > NATIVE_TEXT_ALIGNMENT_TOLERANCE
        or pitch < size * NATIVE_TEXT_MINIMUM_LINE_PITCH_RATIO
        or max(line_pitches) - min(line_pitches)
        > max(2.0, pitch * NATIVE_TEXT_LINE_PITCH_TOLERANCE)
    ):
        return None

    left = median(left_positions)
    margin = left - page.rect.x0
    padding = config.box_padding_rem * PDF_POINTS_PER_REM
    if margin < padding or page.rect.width <= 2 * margin:
        return None
    box_x = left - padding
    box_right = page.rect.x1 - margin + padding
    return box_x, box_right, pitch


def _build_native_placements(
    page: pymupdf.Page,
    native_lines: list[NativeLine],
    config: Text2PdfConfig,
    font_index: int,
    geometry: tuple[float, float, float],
) -> list[LayoutPlacement] | None:
    box_x, box_right, pitch = geometry
    padding = config.box_padding_rem * PDF_POINTS_PER_REM
    placements: list[LayoutPlacement] = []
    for index, native_line in enumerate(native_lines):
        _, source_box, _, _, color, source_size = native_line
        top = source_box.y0 - padding
        bottom = source_box.y0 + pitch - padding
        if top < page.rect.y0 or bottom > page.rect.y1:
            return None
        erase_box = (
            source_box
            + (
                -NATIVE_TEXT_ERASURE_PADDING,
                -NATIVE_TEXT_ERASURE_PADDING,
                NATIVE_TEXT_ERASURE_PADDING,
                NATIVE_TEXT_ERASURE_PADDING,
            )
        ) & page.rect
        if erase_box.is_empty:
            return None
        placements.append(
            LayoutPlacement(
                span_ids=(index,),
                bounding_box=BoundingBox(
                    x=box_x,
                    y=top,
                    width=box_right - box_x,
                    height=bottom - top,
                ),
                erase_regions=(
                    BoundingBox(
                        x=erase_box.x0,
                        y=erase_box.y0,
                        width=erase_box.width,
                        height=erase_box.height,
                    ),
                ),
                font_index=font_index,
                font_size=(
                    source_size if config.font_size is None else config.font_size
                ),
                text_color=f"#{color:06x}",
                background_color="#ffffff",
                alignment="left",
                bold=False,
                italic=False,
                rotation=0,
            )
        )
    return placements


def _read_native_lines(
    page: pymupdf.Page,
) -> list[NativeLine] | None:
    raw_layout: object = page.get_text("dict", sort=True)
    if not isinstance(raw_layout, dict):
        return None
    layout = cast(dict[str, object], raw_layout)
    raw_blocks = layout.get("blocks")
    if not isinstance(raw_blocks, list) or not raw_blocks:
        return None

    result: list[NativeLine] = []
    for raw_block in raw_blocks:
        raw_lines = _native_block_lines(raw_block)
        if raw_lines is None:
            return None
        for raw_line in raw_lines:
            native_line = _read_native_line(raw_line)
            if native_line is None:
                return None
            result.append(native_line)
    return result or None


def _native_block_lines(value: object) -> list[object] | None:
    if not isinstance(value, dict):
        return None
    block = cast(dict[str, object], value)
    lines = block.get("lines")
    if block.get("type") != 0 or not isinstance(lines, list):
        return None
    return cast(list[object], lines)


def _read_native_line(value: object) -> NativeLine | None:
    if not isinstance(value, dict):
        return None
    line = cast(dict[str, object], value)
    if line.get("wmode", 0) != 0 or not _is_horizontal(line.get("dir")):
        return None
    spans = line.get("spans")
    if not isinstance(spans, list) or len(spans) != 1:
        return None
    return _read_native_span(spans[0])


def _read_native_span(value: object) -> NativeLine | None:
    if not isinstance(value, dict):
        return None
    span = cast(dict[str, object], value)
    text = span.get("text")
    font = span.get("font")
    size = _read_number(span.get("size"))
    color = span.get("color")
    alpha = span.get("alpha", 255)
    box = _read_rectangle(span.get("bbox"))
    origin = _read_pair(span.get("origin"))
    return _native_span_value(text, font, size, color, alpha, box, origin)


def _native_span_value(
    text: object,
    font: object,
    size: float | None,
    color: object,
    alpha: object,
    box: pymupdf.Rect | None,
    origin: tuple[float, float] | None,
) -> NativeLine | None:
    if size is None or size <= 0:
        return None
    native_text = _native_span_text(text, font, size)
    if native_text is None:
        return None
    if not _is_supported_native_color(color):
        return None
    if alpha != 255 or box is None or origin is None:
        return None
    native_text_value, font_name = native_text
    return native_text_value, box, origin[1], font_name, cast(int, color), size


def _native_span_text(
    text: object, font: object, size: float | None
) -> tuple[str, str] | None:
    if not isinstance(text, str) or not text.strip() or "\n" in text or "\r" in text:
        return None
    if not isinstance(font, str) or not font.strip() or size is None or size <= 0:
        return None
    if any(word in font.casefold() for word in ("bold", "italic", "oblique")):
        return None
    return text, font


def _is_supported_native_color(value: object) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 0 <= value <= 0xFFFFFF
        and value != 0xFFFFFF
    )


def _is_horizontal(value: object) -> bool:
    direction = _read_pair(value)
    return (
        direction is not None
        and abs(direction[0] - 1.0) <= 0.001
        and abs(direction[1]) <= 0.001
    )


def _read_rectangle(value: object) -> pymupdf.Rect | None:
    if not isinstance(value, (tuple, list)) or len(value) != 4:
        return None
    coordinates = tuple(_read_number(item) for item in value)
    if any(item is None for item in coordinates):
        return None
    x0, y0, x1, y1 = cast(tuple[float, float, float, float], coordinates)
    if x1 <= x0 or y1 <= y0:
        return None
    return pymupdf.Rect(x0, y0, x1, y1)


def _read_pair(value: object) -> tuple[float, float] | None:
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        return None
    first, second = (_read_number(item) for item in value)
    if first is None or second is None:
        return None
    return first, second


def _read_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if isfinite(number) else None


def _normalize_text(value: str) -> str:
    return " ".join(normalize("NFKC", value).split())


def _matches_native_line(
    native: str, native_box: pymupdf.Rect, source: str, box: BoundingBox
) -> bool:
    native, source = _normalize_text(native), _normalize_text(source)
    if native == source:
        return True
    if native.replace(" ", "") != source.replace(" ", ""):
        return False
    # OCR sometimes inserts a word boundary. Require the same physical line.
    ocr_box = pymupdf.Rect(box.x, box.y, box.x + box.width, box.y + box.height)
    overlap = (native_box & ocr_box).get_area()
    return overlap >= 0.6 * max(native_box.get_area(), ocr_box.get_area())
