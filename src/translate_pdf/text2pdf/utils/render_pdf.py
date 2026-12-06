from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from io import BytesIO
from itertools import pairwise
from math import isfinite
from pathlib import Path
from statistics import fmean

import pymupdf
from PIL import ImageFont

from ...ocr2pdf.model.metadata import (
    BoundingBox,
    Ocr2PdfMetadata,
    PageMetadata,
)
from ...shared.document.model.document_type import DocumentType
from ...shared.litellm.model.llm_config import LlmConfig
from ...translate.model.metadata import (
    TranslatedPageMetadata,
    TranslationMetadata,
)
from ...translate.model.translation_provider_config import TranslationProviderConfig
from ..model.constant import DEFAULT_FONT_FAMILY_FALLBACKS
from ..model.font_asset import FontAsset
from ..model.font_recommendation import FontRecommendation
from ..model.line_span import LineSpan
from ..model.prepared_line import PreparedLine
from ..model.rendered_pdf import RenderedPdf
from ..model.resolved_font import ResolvedFont
from ..model.text2pdf_config import Text2PdfConfig
from ..model.text2pdf_error import Text2PdfError
from ..model.text_line import TextLine
from ..model.vertical_bounds import VerticalBounds
from .error_details import describe_text2pdf_error
from .font_assets import load_font_assets
from .font_evaluator import evaluate_page_fonts, resolve_font_llm_config
from .visual_lettering import render_visual_page

logger = logging.getLogger(__name__)
PDF_POINTS_PER_REM = 12.0
DEFAULT_FONT_SIZE = 11.0


def render_translated_pdf(
    source_pdf: Path,
    output_pdf: Path,
    ocr_metadata: Ocr2PdfMetadata,
    translation_metadata: TranslationMetadata,
    config: Text2PdfConfig,
    translation_config: TranslationProviderConfig | None = None,
    *,
    document_type: DocumentType = DocumentType.MANGA,
    layout_config: LlmConfig | None = None,
    layout_cache_enabled: bool = True,
    on_page_plan: Callable[[int, dict[str, object]], None] | None = None,
) -> RenderedPdf:
    _validate_render_steps(ocr_metadata, translation_metadata)
    if translation_config is None:
        translation_config = TranslationProviderConfig()

    ocr_pages = {page.page: page for page in ocr_metadata.data}
    translated_pages = {page.page: page for page in translation_metadata.data}
    if ocr_pages.keys() != translated_pages.keys():
        raise ValueError("OCR and translation page sets do not match")

    font_assets: tuple[FontAsset, ...] | None = None
    font_assets_by_family: dict[str, FontAsset] = {}
    font_llm_config = resolve_font_llm_config(config, translation_config)
    active_llm = _active_page_llm(
        config, translation_config, layout_config, document_type, font_llm_config
    )

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    current_page: int | None = None
    phase = "open source PDF"
    try:
        with pymupdf.open(source_pdf) as document:
            for page_number, translated_page in translated_pages.items():
                current_page = page_number
                phase = "render page"
                page = _load_render_page(document, page_number)
                ocr_page = ocr_pages[page_number]
                _validate_page_translation(ocr_page, translated_page, page_number)
                plan, unchanged, font_assets = _build_page_plan(
                    document,
                    page,
                    ocr_page,
                    translated_page,
                    config,
                    font_assets,
                    font_assets_by_family,
                    font_llm_config,
                    active_llm,
                    document_type,
                    layout_cache_enabled,
                )
                if on_page_plan is not None:
                    phase = "persist page plan"
                _persist_page_plan(
                    page_number, plan, on_page_plan, unchanged=unchanged
                )
            current_page = None
            phase = "serialize PDF"
            result = RenderedPdf(
                content=document.tobytes(garbage=4, deflate=True),
                page_count=document.page_count,
            )
            phase = "write PDF export"
            output_pdf.write_bytes(result.content)
            return result
    except Exception as error:
        failure = _prepare_render_failure(
            error, phase, current_page, output_pdf, active_llm
        )
        if failure is error:
            raise
        raise failure from error


def _build_page_plan(
    document: pymupdf.Document,
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    config: Text2PdfConfig,
    font_assets: tuple[FontAsset, ...] | None,
    font_assets_by_family: dict[str, FontAsset],
    font_llm_config: LlmConfig,
    active_llm: LlmConfig,
    document_type: DocumentType,
    layout_cache_enabled: bool,
) -> tuple[dict[str, object], bool, tuple[FontAsset, ...] | None]:
    if _can_preserve_page(ocr_page, translated_page, config):
        return _unchanged_page_plan(active_llm, document_type), True, font_assets
    loaded_assets = font_assets
    if loaded_assets is None:
        loaded_assets = _load_render_fonts(config, font_assets_by_family)
    plan = _render_changed_page(
        document,
        page,
        ocr_page,
        translated_page,
        config,
        loaded_assets,
        font_assets_by_family,
        font_llm_config,
        active_llm,
        document_type,
        layout_cache_enabled,
    )
    return plan, False, loaded_assets


def _load_render_fonts(
    config: Text2PdfConfig,
    font_assets_by_family: dict[str, FontAsset],
) -> tuple[FontAsset, ...]:
    font_assets = load_font_assets(config.fonts_directory)
    for asset in font_assets:
        font_assets_by_family.setdefault(asset.family.casefold(), asset)
    return font_assets


def _validate_render_steps(
    ocr_metadata: Ocr2PdfMetadata,
    translation_metadata: TranslationMetadata,
) -> None:
    if not ocr_metadata.success:
        raise ValueError("OCR step did not complete successfully")
    if not translation_metadata.success:
        raise ValueError("Translation step did not complete successfully")


def _active_page_llm(
    config: Text2PdfConfig,
    translation_config: TranslationProviderConfig,
    layout_config: LlmConfig | None,
    document_type: DocumentType,
    font_llm_config: LlmConfig,
) -> LlmConfig:
    if not document_type.uses_visual_layout:
        return font_llm_config
    return config.layout or config.llm or layout_config or translation_config


def _prepare_render_failure(
    error: Exception,
    phase: str,
    page_number: int | None,
    output_pdf: Path,
    active_llm: LlmConfig,
) -> Text2PdfError:
    failure = describe_text2pdf_error(
        error, phase=phase, page=page_number, model=active_llm.model
    )
    try:
        output_pdf.unlink(missing_ok=True)
    except OSError as cleanup_error:
        logger.warning(
            "Could not remove incomplete PDF error_type: %s",
            type(cleanup_error).__name__,
        )
    return failure


def _load_render_page(document: pymupdf.Document, page_number: int) -> pymupdf.Page:
    page_index = page_number - 1
    if not 0 <= page_index < document.page_count:
        raise ValueError(f"Page number is outside the PDF: {page_number}")
    return document[page_index]


def _validate_page_translation(
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    page_number: int,
) -> None:
    if len(ocr_page.text) != len(translated_page.text):
        raise ValueError(f"OCR and translation span counts differ on page {page_number}")
    for span_index, (source, translated) in enumerate(
        zip(ocr_page.text, translated_page.text, strict=True)
    ):
        if source.text != translated.translation.source_text:
            raise ValueError(
                f"OCR and translation source text differs on page "
                f"{page_number}, span {span_index}"
            )


def _can_preserve_page(
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    config: Text2PdfConfig,
) -> bool:
    return (
        config.font_family is None
        and config.font_size is None
        and config.preserve_style
        and all(
            source.text == translated.translation.translation
            for source, translated in zip(
                ocr_page.text, translated_page.text, strict=True
            )
        )
    )


def _unchanged_page_plan(
    llm_config: LlmConfig,
    document_type: DocumentType,
) -> dict[str, object]:
    return {
        "mode": "unchanged",
        "llm": llm_config.public_settings,
        "document_type": document_type.value,
    }


def _persist_page_plan(
    page_number: int,
    plan: dict[str, object],
    on_page_plan: Callable[[int, dict[str, object]], None] | None,
    *,
    unchanged: bool,
) -> None:
    if on_page_plan is not None:
        on_page_plan(page_number, plan)
    if unchanged:
        logger.info(
            "Text-to-PDF page preserved page: %s reason: unchanged translation",
            page_number,
        )


def _render_changed_page(
    document: pymupdf.Document,
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    config: Text2PdfConfig,
    font_assets: tuple[FontAsset, ...],
    font_assets_by_family: dict[str, FontAsset],
    font_llm_config: LlmConfig,
    active_llm: LlmConfig,
    document_type: DocumentType,
    layout_cache_enabled: bool,
) -> dict[str, object]:
    if document_type.uses_visual_layout:
        plan = render_visual_page(
            page,
            ocr_page,
            translated_page,
            config,
            font_assets,
            document_type,
            active_llm,
            layout_cache_enabled=layout_cache_enabled,
        )
    else:
        plan = _render_page(
            document,
            page,
            ocr_page,
            translated_page,
            config,
            font_assets,
            font_assets_by_family,
            font_llm_config,
        )
    plan["llm"] = active_llm.public_settings
    plan["document_type"] = document_type.value
    return plan


def _render_page(
    document: pymupdf.Document,
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    config: Text2PdfConfig,
    font_assets: tuple[FontAsset, ...],
    font_assets_by_family: dict[str, FontAsset],
    font_llm_config: LlmConfig,
) -> dict[str, object]:
    lines = _build_text_lines(ocr_page, translated_page)
    if not lines:
        return {"lines": [], "recommendations": {}}
    padding = config.box_padding_rem * PDF_POINTS_PER_REM
    vertical_bounds = _resolve_vertical_bounds(lines, page.rect, padding)
    recommendations = _recommend_page_fonts(
        ocr_page, lines, config, font_assets, font_llm_config, page.rect
    )
    prepared = _prepare_render_lines(
        document,
        page,
        lines,
        vertical_bounds,
        recommendations,
        config,
        font_assets_by_family,
        padding,
    )
    _draw_prepared_lines(page, prepared, config)
    return _rendered_page_plan(prepared, recommendations)


def _recommend_page_fonts(
    ocr_page: PageMetadata,
    lines: list[TextLine],
    config: Text2PdfConfig,
    font_assets: tuple[FontAsset, ...],
    font_llm_config: LlmConfig,
    page_bounds: pymupdf.Rect,
) -> dict[int, FontRecommendation]:
    if config.font_family is not None or not font_assets:
        return {}
    return evaluate_page_fonts(
        ocr_page.page,
        page_bounds.width,
        page_bounds.height,
        lines,
        font_assets,
        llm_config=font_llm_config,
    )


def _prepare_render_lines(
    document: pymupdf.Document,
    page: pymupdf.Page,
    lines: list[TextLine],
    vertical_bounds: list[VerticalBounds],
    recommendations: dict[int, FontRecommendation],
    config: Text2PdfConfig,
    font_assets_by_family: dict[str, FontAsset],
    padding: float,
) -> list[PreparedLine]:
    font_cache: dict[str, ResolvedFont] = {}
    prepared: list[PreparedLine] = []
    for line_index, (line, vertical) in enumerate(zip(lines, vertical_bounds)):
        prepared_line = _prepare_render_line(
            document,
            page,
            line,
            vertical,
            line_index,
            lines,
            vertical_bounds,
            recommendations.get(line_index),
            config,
            font_assets_by_family,
            font_cache,
            padding,
        )
        if prepared_line is not None:
            prepared.append(prepared_line)
    return prepared


def _prepare_render_line(
    document: pymupdf.Document,
    page: pymupdf.Page,
    line: TextLine,
    vertical: VerticalBounds,
    line_index: int,
    lines: list[TextLine],
    vertical_bounds: list[VerticalBounds],
    recommendation: FontRecommendation | None,
    config: Text2PdfConfig,
    font_assets_by_family: dict[str, FontAsset],
    font_cache: dict[str, ResolvedFont],
    padding: float,
) -> PreparedLine | None:
    family = _line_font_family(line, recommendation, config, font_assets_by_family)
    font = _resolved_line_font(
        document,
        page,
        line,
        family,
        line_index,
        font_assets_by_family,
        font_cache,
    )
    scale = (
        recommendation.font_size_scale
        if recommendation is not None and config.font_size is None
        else 1.0
    )
    return _prepare_line(
        page,
        line,
        vertical,
        lines,
        vertical_bounds,
        font,
        config,
        padding,
        scale,
    )


def _line_font_family(
    line: TextLine,
    recommendation: FontRecommendation | None,
    config: Text2PdfConfig,
    font_assets_by_family: dict[str, FontAsset],
) -> str:
    if config.font_family:
        return config.font_family
    if recommendation is not None:
        return recommendation.family
    return line.font_family or _default_asset_family(font_assets_by_family)


def _resolved_line_font(
    document: pymupdf.Document,
    page: pymupdf.Page,
    line: TextLine,
    family: str,
    line_index: int,
    font_assets_by_family: dict[str, FontAsset],
    font_cache: dict[str, ResolvedFont],
) -> ResolvedFont:
    cache_key = family.casefold()
    font = font_cache.get(cache_key)
    if font is None:
        font = _resolve_font(document, page, family, line_index, font_assets_by_family)
        font_cache[cache_key] = font
    return _ensure_font_coverage(
        page,
        font,
        line.translated_text,
        line_index,
        font_assets_by_family,
        font_cache,
    )


def _draw_prepared_lines(
    page: pymupdf.Page,
    prepared: list[PreparedLine],
    config: Text2PdfConfig,
) -> None:
    # Draw every cover before writing any translation so overlapping source
    # regions cannot paint over text inserted for a preceding line.
    for prepared_line in prepared:
        page.draw_rect(
            prepared_line.box,
            color=None,
            fill=_rgb(config.background_color),
            fill_opacity=config.background_opacity,
            overlay=True,
        )
    for prepared_line in prepared:
        _insert_text(
            page,
            prepared_line.box,
            prepared_line.text,
            prepared_line.font,
            prepared_line.font_size,
            _rgb(config.text_color),
        )


def _rendered_page_plan(
    prepared: list[PreparedLine],
    recommendations: dict[int, FontRecommendation],
) -> dict[str, object]:
    return {
        "recommendations": {
            str(index): asdict(recommendation)
            for index, recommendation in recommendations.items()
        },
        "lines": [
            {
                "box": [line.box.x0, line.box.y0, line.box.x1, line.box.y1],
                "text": line.text,
                "font_resource": line.font.resource_name,
                "font_size": line.font_size,
            }
            for line in prepared
        ],
    }


def _default_asset_family(font_assets_by_family: dict[str, FontAsset]) -> str:
    for family in DEFAULT_FONT_FAMILY_FALLBACKS:
        asset = font_assets_by_family.get(family.casefold())
        if asset is not None:
            return asset.family
    return next(
        (asset.family for asset in font_assets_by_family.values()),
        "",
    )


def _required_codepoints(text: str) -> set[int]:
    return {
        ord(character)
        for line in text.splitlines()
        for character in line.expandtabs(1)
    }


def _supports_text(font: ResolvedFont, text: str) -> bool:
    # Base14 textbox insertion encodes one byte per character even when the
    # font's Unicode metrics report additional glyphs.
    if font.resource_name in pymupdf.Base14_fontdict and any(
        ord(character) > 255 for character in text
    ):
        return False
    return all(
        font.metrics.has_glyph(codepoint) for codepoint in _required_codepoints(text)
    )


def _ensure_font_coverage(
    page: pymupdf.Page,
    font: ResolvedFont,
    text: str,
    line_index: int,
    font_assets_by_family: dict[str, FontAsset],
    font_cache: dict[str, ResolvedFont],
) -> ResolvedFont:
    if _supports_text(font, text):
        return font
    default_family = _default_asset_family(font_assets_by_family)
    assets = sorted(
        font_assets_by_family.values(),
        key=lambda asset: asset.family != default_family,
    )
    codepoints = _required_codepoints(text)
    for asset in assets:
        try:
            if not all(asset.pdf_font.has_glyph(codepoint) for codepoint in codepoints):
                continue
            key = asset.family.casefold()
            replacement = font_cache.get(key)
            if replacement is None or not _supports_text(replacement, text):
                replacement = _insert_font_file(
                    page, asset.path, line_index, asset.metrics, asset.pdf_font
                )
                font_cache[key] = replacement
        except (OSError, RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase) as error:
            logger.warning(
                "Could not load covering font family %s (%s)",
                asset.family,
                type(error).__name__,
            )
            continue
        logger.warning(
            "Font glyph fallback page: %s line: %s font_resource: %s family: %s",
            page.number + 1,
            line_index,
            font.resource_name,
            asset.family,
        )
        return replacement
    replacement = font_cache.get("japan")
    if replacement is None:
        replacement = ResolvedFont("japan", pymupdf.Font(fontname="japan"))
        font_cache["japan"] = replacement
    if _supports_text(replacement, text):
        logger.warning(
            "Font glyph fallback page: %s line: %s font_resource: %s family: japan",
            page.number + 1,
            line_index,
            font.resource_name,
        )
        return replacement
    raise ValueError(
        f"No available font supports translated line {line_index} on page "
        f"{page.number + 1}; add a font covering its characters to text2pdf.fonts_directory"
    )


def _build_text_lines(
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
) -> list[TextLine]:
    spans: list[LineSpan] = []
    for span_index, (source, translated) in enumerate(
        zip(ocr_page.text, translated_page.text, strict=True)
    ):
        if source.text != translated.translation.source_text:
            raise ValueError(
                f"OCR and translation source text differs on page "
                f"{ocr_page.page}, span {span_index}"
            )
        if source.text.strip() and translated.translation.translation.strip():
            spans.append(LineSpan(source, translated))

    spans.sort(
        key=lambda span: (
            span.source.bounding_box.y + span.source.bounding_box.height / 2,
            span.source.bounding_box.x,
        )
    )
    groups: list[list[LineSpan]] = []
    for span in spans:
        if groups and _same_visual_line(groups[-1], span):
            groups[-1].append(span)
        else:
            groups.append([span])
    return [_combine_line(group) for group in groups]


def _same_visual_line(group: list[LineSpan], candidate: LineSpan) -> bool:
    group_box = _union_bounding_boxes([span.source.bounding_box for span in group])
    candidate_box = candidate.source.bounding_box
    group_center_y = group_box.y + group_box.height / 2
    candidate_center_y = candidate_box.y + candidate_box.height / 2
    font_size = fmean(_read_font_size(span.source.font_size) for span in group)
    vertical_tolerance = max(
        2.0,
        min(
            6.0,
            min(group_box.height, candidate_box.height) * 0.25,
            font_size * 0.25,
        ),
    )
    if abs(group_center_y - candidate_center_y) > vertical_tolerance:
        return False
    horizontal_gap = max(0.0, candidate_box.x - (group_box.x + group_box.width))
    return horizontal_gap <= max(18.0, min(font_size * 2, 40.0))


def _combine_line(group: list[LineSpan]) -> TextLine:
    ordered_spans = sorted(group, key=lambda span: span.source.bounding_box.x)
    source_text = _join_line_span_text(ordered_spans, translated=False)
    translated_text = _join_line_span_text(ordered_spans, translated=True)
    bounding_box = _union_bounding_boxes(
        [span.source.bounding_box for span in ordered_spans]
    )
    font_families = Counter(
        span.source.font_family
        for span in ordered_spans
        if span.source.font_family is not None
    )
    font_family = font_families.most_common(1)[0][0] if font_families else None
    return TextLine(
        source_text=source_text,
        translated_text=translated_text,
        bounding_box=bounding_box,
        font_family=font_family,
        font_size=fmean(
            _read_font_size(span.source.font_size) for span in ordered_spans
        ),
        center_x=bounding_box.x + bounding_box.width / 2,
        center_y=bounding_box.y + bounding_box.height / 2,
    )


def _join_line_span_text(group: list[LineSpan], *, translated: bool) -> str:
    chunks: list[str] = []
    previous_span: LineSpan | None = None
    for span in group:
        value = (
            span.translated.translation.translation if translated else span.source.text
        )
        if previous_span is not None and chunks and _needs_span_separator(
            previous_span, span, chunks[-1], value
        ):
            chunks.append(" ")
        chunks.append(value)
        previous_span = span
    return "".join(chunks)


def _needs_span_separator(
    previous_span: LineSpan,
    span: LineSpan,
    previous_value: str,
    value: str,
) -> bool:
    if not previous_value or not value:
        return False
    if previous_value[-1].isspace() or value[0].isspace():
        return False
    previous_text = previous_span.source.text
    current_text = span.source.text
    source_boundary = previous_text[-1].isspace() or current_text[0].isspace()
    if source_boundary:
        return True
    adjacent_single_characters = (
        len(previous_text.strip()) == 1 and len(current_text.strip()) == 1
    )
    if adjacent_single_characters:
        return False
    previous_box = previous_span.source.bounding_box
    current_box = span.source.bounding_box
    gap = current_box.x - (previous_box.x + previous_box.width)
    separation = max(
        1.0,
        min(
            3.0,
            min(
                _read_font_size(previous_span.source.font_size),
                _read_font_size(span.source.font_size),
            )
            * 0.15,
        ),
    )
    return gap > separation


def _union_bounding_boxes(boxes: list[BoundingBox]) -> BoundingBox:
    left = min(box.x for box in boxes)
    top = min(box.y for box in boxes)
    right = max(box.x + box.width for box in boxes)
    bottom = max(box.y + box.height for box in boxes)
    return BoundingBox(left, top, right - left, bottom - top)


def _resolve_vertical_bounds(
    lines: list[TextLine],
    page_bounds: pymupdf.Rect,
    padding: float,
) -> list[VerticalBounds]:
    bounds = [
        VerticalBounds(
            max(page_bounds.y0, line.bounding_box.y - padding),
            min(
                page_bounds.y1,
                line.bounding_box.y + line.bounding_box.height + padding,
            ),
        )
        for line in lines
    ]
    line_order = sorted(range(len(lines)), key=lambda index: lines[index].center_y)
    mutable_bounds = [[item.top, item.bottom] for item in bounds]
    for first_index, second_index in pairwise(line_order):
        first = lines[first_index]
        second = lines[second_index]
        if second.center_y - first.center_y < 1.0:
            continue
        first_box = first.bounding_box
        second_box = second.bounding_box
        if (
            first_box.x + first_box.width <= second_box.x
            or second_box.x + second_box.width <= first_box.x
        ):
            continue
        first_bottom = mutable_bounds[first_index][1]
        second_top = mutable_bounds[second_index][0]
        if first_bottom > second_top:
            boundary = (first.center_y + second.center_y) / 2
            safety_gap = min(padding, max(0.0, second.center_y - first.center_y) / 2)
            mutable_bounds[first_index][1] = min(
                first_bottom, boundary - safety_gap / 2
            )
            mutable_bounds[second_index][0] = max(second_top, boundary + safety_gap / 2)
    return [VerticalBounds(top=top, bottom=bottom) for top, bottom in mutable_bounds]


def _prepare_line(
    page: pymupdf.Page,
    line: TextLine,
    vertical: VerticalBounds,
    lines: list[TextLine],
    vertical_bounds: list[VerticalBounds],
    font: ResolvedFont,
    config: Text2PdfConfig,
    padding: float,
    font_size_scale: float,
) -> PreparedLine | None:
    if vertical.bottom <= vertical.top:
        return None
    left_bound, right_bound = _horizontal_bounds(
        page.rect, line, vertical, lines, vertical_bounds, padding
    )
    available_width = right_bound - left_bound
    if available_width <= 0:
        return None

    font_size = (config.font_size or line.font_size) * font_size_scale
    box_height = vertical.bottom - vertical.top
    if font.pillow_metrics is not None:
        ascent, descent = font.pillow_metrics.getmetrics()
        metric_height = ascent + descent
        if metric_height > 0:
            font_size = min(font_size, box_height * 1000 / metric_height)
    original_width = max(line.bounding_box.width, 0.0)
    target_width = _text_width(font, line.translated_text, font_size)
    source_width = _text_width(font, line.source_text, font_size)
    ratio_width = (
        original_width * target_width / source_width
        if source_width > 0
        else original_width
    )
    required_width = max(original_width, ratio_width, target_width) + 2 * padding
    if required_width > available_width and target_width > 0:
        available_text_width = max(available_width - 2 * padding, 1.0)
        font_size *= min(1.0, available_text_width / target_width)
        target_width = _text_width(font, line.translated_text, font_size)
        source_width = _text_width(font, line.source_text, font_size)
        ratio_width = (
            original_width * target_width / source_width
            if source_width > 0
            else original_width
        )
        required_width = min(
            available_width,
            max(original_width, ratio_width, target_width) + 2 * padding,
        )

    box_width = min(available_width, required_width)
    preferred_left = line.bounding_box.x - padding
    left = min(max(preferred_left, left_bound), right_bound - box_width)
    box = pymupdf.Rect(left, vertical.top, left + box_width, vertical.bottom)
    return PreparedLine(box, line.translated_text, font, font_size)


def _horizontal_bounds(
    page_bounds: pymupdf.Rect,
    line: TextLine,
    vertical: VerticalBounds,
    lines: list[TextLine],
    vertical_bounds: list[VerticalBounds],
    padding: float,
) -> tuple[float, float]:
    left = page_bounds.x0
    right = page_bounds.x1
    line_left = line.bounding_box.x
    line_right = line_left + line.bounding_box.width
    for other, other_vertical in zip(lines, vertical_bounds, strict=True):
        if other is line or min(vertical.bottom, other_vertical.bottom) <= max(
            vertical.top, other_vertical.top
        ):
            continue
        other_left = other.bounding_box.x
        other_right = other_left + other.bounding_box.width
        if other_right <= line_left:
            left = max(left, other_right + padding)
        elif other_left >= line_right:
            right = min(right, other_left - padding)
        elif line.center_x < other.center_x:
            right = min(right, (line_right + other_left) / 2)
        else:
            left = max(left, (other_right + line_left) / 2)
    return left, right


def _insert_text(
    page: pymupdf.Page,
    box: pymupdf.Rect,
    text: str,
    font: ResolvedFont,
    font_size: float,
    color: tuple[float, float, float],
) -> None:
    current_size = max(font_size, 0.1)
    while True:
        remaining_height = page.insert_textbox(
            box,
            text,
            fontname=font.resource_name,
            fontsize=current_size,
            color=color,
            overlay=True,
        )
        if remaining_height >= 0:
            return
        current_size = max(0.1, current_size * 0.9)
        if current_size <= 0.1:
            break
    raise ValueError("Translated text cannot fit inside the page bounds")


def _resolve_font(
    document: pymupdf.Document,
    page: pymupdf.Page,
    family: str,
    span_index: int,
    font_assets_by_family: dict[str, FontAsset],
) -> ResolvedFont:
    configured = _resolve_named_font(
        document, page, family, span_index, font_assets_by_family
    )
    if configured is not None:
        return configured
    return _resolve_default_font(page, family, span_index, font_assets_by_family)


def _resolve_named_font(
    document: pymupdf.Document,
    page: pymupdf.Page,
    family: str,
    span_index: int,
    font_assets_by_family: dict[str, FontAsset],
) -> ResolvedFont | None:
    if not family:
        return None

    font_path = Path(family)
    if font_path.is_file():
        try:
            return _insert_font_file(page, font_path, span_index)
        except (OSError, RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase) as error:
            logger.warning(
                "Could not load configured font file %s (%s); using fallback",
                font_path.name,
                type(error).__name__,
            )

    asset = font_assets_by_family.get(family.casefold())
    if asset is not None:
        try:
            return _insert_font_file(
                page, asset.path, span_index, asset.metrics, asset.pdf_font
            )
        except (OSError, RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase) as error:
            logger.warning(
                "Could not load selected font family %s (%s); using fallback",
                family,
                type(error).__name__,
            )

    embedded = _find_embedded_font(document, page, family)
    if embedded is not None:
        resolved = _resolve_embedded_font(page, embedded, family, span_index)
        if resolved is not None:
            return resolved

    builtin_name = _builtin_font_name(family)
    if builtin_name is not None:
        try:
            return ResolvedFont(builtin_name, pymupdf.Font(fontname=builtin_name))
        except (OSError, RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase):
            logger.warning("Could not load built-in font family: %s", family)
    return None


def _resolve_embedded_font(
    page: pymupdf.Page, font_bytes: bytes, family: str, span_index: int
) -> ResolvedFont | None:
    resource_name = _available_font_resource_name(page, span_index)
    try:
        try:
            pillow_metrics = ImageFont.truetype(BytesIO(font_bytes), size=1000)
        except OSError:
            pillow_metrics = None
        page.insert_font(fontname=resource_name, fontbuffer=font_bytes)
        return ResolvedFont(
            resource_name,
            pymupdf.Font(fontbuffer=font_bytes),
            pillow_metrics,
        )
    except (OSError, RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase):
        logger.warning(
            "Could not reuse embedded PDF font family: %s; using fallback", family
        )
        return None


def _resolve_default_font(
    page: pymupdf.Page,
    family: str,
    span_index: int,
    font_assets_by_family: dict[str, FontAsset],
) -> ResolvedFont:
    fallback_asset = font_assets_by_family.get("noto sans jp")
    if fallback_asset is None:
        fallback_asset = font_assets_by_family.get("noto sans")
    if fallback_asset is not None:
        try:
            return _insert_font_file(
                page,
                fallback_asset.path,
                span_index,
                fallback_asset.metrics,
                fallback_asset.pdf_font,
            )
        except (OSError, RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase) as error:
            logger.warning(
                "Could not load default font asset %s (%s)",
                fallback_asset.path.name,
                type(error).__name__,
            )

    try:
        return ResolvedFont("japan", pymupdf.Font(fontname="japan"))
    except (RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase):
        logger.warning("Could not load a font family or the built-in fallback")
        return ResolvedFont("helv", pymupdf.Font(fontname="helv"))


def _insert_font_file(
    page: pymupdf.Page,
    font_path: Path,
    span_index: int,
    pillow_metrics: ImageFont.FreeTypeFont | None = None,
    pdf_metrics: pymupdf.Font | None = None,
) -> ResolvedFont:
    if pillow_metrics is None:
        pillow_metrics = ImageFont.truetype(font_path.as_posix(), size=1000)
    resource_name = _available_font_resource_name(page, span_index)
    page.insert_font(fontname=resource_name, fontfile=font_path.as_posix())
    return ResolvedFont(
        resource_name,
        (
            pdf_metrics
            if pdf_metrics is not None
            else pymupdf.Font(fontfile=font_path.as_posix())
        ),
        pillow_metrics,
    )


def _find_embedded_font(
    document: pymupdf.Document,
    page: pymupdf.Page,
    family: str,
) -> bytes | None:
    expected = _normalized_font_name(family)
    if not expected:
        return None
    for font_info in page.get_fonts(full=True):
        if len(font_info) < 5:
            continue
        xref, base_name = font_info[0], font_info[3]
        if (
            not isinstance(xref, int)
            or xref <= 0
            or not isinstance(base_name, str)
            or _normalized_font_name(base_name) != expected
        ):
            continue
        extracted = document.extract_font(xref)
        if len(extracted) > 3 and isinstance(extracted[3], bytes) and extracted[3]:
            return extracted[3]
    return None


def _normalized_font_name(value: str) -> str:
    base_name = value.split("+")[-1].casefold()
    for style in ("regular", "bold", "italic", "oblique", "medium", "light"):
        base_name = base_name.replace(style, "")
    return re.sub(r"[^a-z0-9]", "", base_name)


def _available_font_resource_name(page: pymupdf.Page, span_index: int) -> str:
    existing_names = {
        str(font_info[4])
        for font_info in page.get_fonts(full=True)
        if len(font_info) > 4
    }
    resource_name = f"TPDF{span_index}"
    while resource_name in existing_names:
        resource_name += "_"
    return resource_name


def _builtin_font_name(family: str) -> str | None:
    normalized = re.sub(r"[^a-z0-9]", "", family.casefold())
    if "droidsansfallback" in normalized:
        return "japan"
    if normalized in {"helv", "helvetica", "arial", "sansserif"}:
        return "helv"
    if normalized in {"tiro", "times", "timesroman", "timesnewroman", "serif"}:
        return "tiro"
    if normalized in {"cour", "courier", "couriernew", "monospace"}:
        return "cour"
    if normalized in {"symb", "symbol"}:
        return "symb"
    if normalized in {"zadb", "zapfdingbats"}:
        return "zadb"
    return None


def _read_font_size(value: str) -> float:
    normalized = value.strip().casefold()
    if normalized.endswith(("px", "pt")):
        normalized = normalized[:-2].strip()
    try:
        size = float(normalized)
    except ValueError:
        return DEFAULT_FONT_SIZE
    return size if isfinite(size) and size > 0 else DEFAULT_FONT_SIZE


def _text_width(font: ResolvedFont, text: str, font_size: float) -> float:
    lines = text.splitlines() or [text]
    if font.pillow_metrics is not None:
        return max(
            (font.pillow_metrics.getlength(line) * font_size / 1000 for line in lines),
            default=0.0,
        )
    return max(
        (font.metrics.text_length(line, fontsize=font_size) for line in lines),
        default=0.0,
    )


def _rgb(color: str) -> tuple[float, float, float]:
    return (
        int(color[1:3], 16) / 255,
        int(color[3:5], 16) / 255,
        int(color[5:7], 16) / 255,
    )
