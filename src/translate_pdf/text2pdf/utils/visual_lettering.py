import logging
from dataclasses import asdict, replace
from html import escape
from pathlib import Path

import pymupdf
from PIL import ImageFont

from ...ocr2pdf.model.metadata import BoundingBox, PageMetadata
from ...shared.document.model.document_type import DocumentType
from ...shared.litellm.model.llm_config import LlmConfig
from ...translate.model.metadata import TranslatedPageMetadata
from ..model.constant import (
    LAYOUT_COMPACT_MINIMUM_FONT_SIZE,
    LAYOUT_MINIMUM_FONT_SIZE,
    LAYOUT_MINIMUM_TEXT_SCALE,
    PDF_POINTS_PER_REM,
)
from ..model.font_asset import FontAsset
from ..model.layout_placement import LayoutPlacement
from ..model.lettering_fit import LetteringFit
from ..model.lettering_fit_error import LetteringFitError
from ..model.page_layout_response_limit_error import PageLayoutResponseLimitError
from ..model.page_layout_validation_error import PageLayoutValidationError
from ..model.text2pdf_config import Text2PdfConfig
from .background_color import sample_background_color
from .box_font_size import size_visual_placements
from .font_coverage import missing_glyph_codepoints, replace_unsupported_glyphs
from .lettering_fit import lettering_candidates, overlaps_preserved_lettering
from .lettering_style import apply_lettering_emphasis
from .llm_layout import evaluate_page_layout
from .native_label_bounds import align_native_label_erasure
from .native_text_layout import build_native_text_layout
from .ocr_layout_fallback import build_ocr_layout_fallback
from .scanned_rows import measured_scan_layout
from .scanned_text_erasure import align_scanned_text_erasure
from .text_enclosures import enclosed_text_boxes
from .vertical_columns import native_vertical_columns

logger = logging.getLogger(__name__)


def render_visual_page(
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    config: Text2PdfConfig,
    fonts: tuple[FontAsset, ...],
    document_type: DocumentType,
    llm_config: LlmConfig,
    *,
    layout_cache_enabled: bool = True,
) -> dict[str, object]:
    # Image coordinates and placement coordinates must use the same orientation.
    original_rotation = page.rotation
    if original_rotation:
        page.remove_rotation()
    selected_fonts = _available_fonts(fonts, config.font_family)
    render_fonts = _font_fallback_chain(fonts, selected_fonts)
    placements, layout_source, layout_fallback_reason = _select_page_layout(
        page,
        ocr_page,
        translated_page,
        config,
        selected_fonts,
        document_type,
        llm_config,
        original_rotation=original_rotation,
        layout_cache_enabled=layout_cache_enabled,
    )
    if not placements:
        return {"placements": [], "requested_placements": [], "fallbacks": []}

    requested_placements = placements.copy()
    placements, layout_source, enclosures = _refine_page_layout(
        page,
        ocr_page,
        translated_page,
        placements,
        config,
        render_fonts,
        layout_source,
        original_rotation=original_rotation,
    )
    fitted, preserved_placements, fallbacks = _fit_page_placements(
        page,
        ocr_page,
        translated_page,
        placements,
        enclosures,
        config,
        render_fonts,
        layout_source,
        layout_fallback_reason,
        original_rotation=original_rotation,
    )

    fitted, fallbacks = _preserve_overlapping_placements(
        fitted, preserved_placements, fallbacks, ocr_page.page
    )
    fallbacks.extend(
        _font_glyph_fallbacks(
            fitted,
            translated_page,
            render_fonts,
            ocr_page.page,
            layout_source,
        )
    )
    _erase_source_lettering(page, fitted, config)
    _insert_fitted_lettering(
        page, fitted, translated_page, render_fonts, layout_source
    )
    return {
        "placements": [
            {
                **asdict(fit.placement),
                "preferred_font_size": fit.config.font_size or fit.placement.font_size,
                "font_size": fit.actual_font_size,
                "padding_rem": fit.config.box_padding_rem,
                "placement_mode": fit.mode,
            }
            for fit in fitted
        ],
        "requested_placements": [
            asdict(placement) for placement in requested_placements
        ],
        "layout_source": layout_source,
        "fallbacks": fallbacks,
        "fonts": [
            {"family": font.family, "style": font.style, "path": font.path.as_posix()}
            for font in render_fonts
        ],
    }


def _refine_page_layout(
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    placements: list[LayoutPlacement],
    config: Text2PdfConfig,
    fonts: tuple[FontAsset, ...],
    layout_source: str,
    *,
    original_rotation: int,
) -> tuple[list[LayoutPlacement], str, dict[int, list[BoundingBox]]]:
    if layout_source in {"visual", "ocr_boxes"}:
        placements, layout_source = _refine_scan_layout(
            page,
            ocr_page,
            translated_page,
            placements,
            config,
            fonts,
            layout_source,
            original_rotation,
        )
    placements = _align_page_erasure(
        page, placements, ocr_page, layout_source, original_rotation
    )
    enclosures = _page_enclosures(page, placements, layout_source)
    return placements, layout_source, enclosures


def _refine_scan_layout(
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    placements: list[LayoutPlacement],
    config: Text2PdfConfig,
    fonts: tuple[FontAsset, ...],
    layout_source: str,
    original_rotation: int,
) -> tuple[list[LayoutPlacement], str]:
    if original_rotation:
        return placements, layout_source
    measured = measured_scan_layout(page, ocr_page, placements, config)
    if measured is not None and _all_placements_fit(
        page, measured, translated_page, fonts, config
    ):
        return measured, "measured_scan_rows"
    return _apply_vertical_layout(
        page, ocr_page, translated_page, placements, config, fonts, layout_source
    )


def _apply_vertical_layout(
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    placements: list[LayoutPlacement],
    config: Text2PdfConfig,
    fonts: tuple[FontAsset, ...],
    layout_source: str,
) -> tuple[list[LayoutPlacement], str]:
    columns = native_vertical_columns(
        page, placements, ocr_page, translated_page, fonts
    )
    if columns is not None:
        return columns, "native_vertical_columns"
    if config.font_size is None:
        placements = size_visual_placements(page, placements, ocr_page, translated_page)
    return placements, layout_source


def _align_page_erasure(
    page: pymupdf.Page,
    placements: list[LayoutPlacement],
    ocr_page: PageMetadata,
    layout_source: str,
    original_rotation: int,
) -> list[LayoutPlacement]:
    if layout_source not in {"visual", "ocr_boxes"}:
        return placements
    placements = align_native_label_erasure(page, placements, ocr_page)
    if layout_source == "visual" and not original_rotation:
        return align_scanned_text_erasure(page, placements, ocr_page)
    return placements


def _page_enclosures(
    page: pymupdf.Page,
    placements: list[LayoutPlacement],
    layout_source: str,
) -> dict[int, list[BoundingBox]]:
    if layout_source not in {"visual", "ocr_boxes"}:
        return {}
    return enclosed_text_boxes(page, placements)


def _all_placements_fit(
    page: pymupdf.Page,
    placements: list[LayoutPlacement],
    translated_page: TranslatedPageMetadata,
    fonts: tuple[FontAsset, ...],
    config: Text2PdfConfig,
) -> bool:
    # Keep measured rows only if every line fits at the configured size and padding.
    try:
        for placement in placements:
            _insert_lettering(
                page,
                placement,
                _placement_text(placement, translated_page),
                fonts,
                config,
                minimum_scale=1.0,
                fit_only=True,
            )
    except LetteringFitError:
        return False
    return True


def _select_page_layout(
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    config: Text2PdfConfig,
    fonts: tuple[FontAsset, ...],
    document_type: DocumentType,
    llm_config: LlmConfig,
    *,
    original_rotation: int,
    layout_cache_enabled: bool,
) -> tuple[list[LayoutPlacement], str, str | None]:
    native_placements = (
        None
        if original_rotation
        else build_native_text_layout(
            page, ocr_page, translated_page, fonts, config
        )
    )
    if native_placements is not None:
        return native_placements, "native_text", None

    try:
        placements = evaluate_page_layout(
            page,
            ocr_page,
            translated_page,
            fonts,
            config,
            document_type,
            llm_config,
            layout_cache_enabled=layout_cache_enabled,
        )
    except (PageLayoutValidationError, PageLayoutResponseLimitError) as error:
        reason = str(error)
        logger.warning(
            "Page layout fallback page: %s model: %s mode: ocr_boxes reason: %s",
            ocr_page.page,
            llm_config.model,
            reason,
        )
        return (
            build_ocr_layout_fallback(page, ocr_page, translated_page, fonts, config),
            "ocr_boxes",
            reason,
        )
    return placements, "visual", None


def _fit_page_placements(
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    placements: list[LayoutPlacement],
    enclosures: dict[int, list[BoundingBox]],
    config: Text2PdfConfig,
    fonts: tuple[FontAsset, ...],
    layout_source: str,
    layout_fallback_reason: str | None,
    *,
    original_rotation: int,
) -> tuple[list[LetteringFit], list[LayoutPlacement], list[dict[str, object]]]:
    fitted: list[LetteringFit] = []
    preserved: list[LayoutPlacement] = []
    fallbacks: list[dict[str, object]] = []
    if layout_fallback_reason is not None:
        fallbacks.append({"mode": "ocr_boxes", "reason": layout_fallback_reason})

    # OCR may split a printed column mid-sentence. Let its translation wrap to the column.
    separator = " " if layout_source == "native_vertical_columns" else "\n"
    for index, placement in enumerate(placements):
        fit = _fit_page_placement(
            page,
            placement,
            index,
            placements,
            fonts,
            config,
            ocr_page,
            translated_page,
            separator,
            enclosures.get(index),
            use_ocr_bounds=not original_rotation,
        )
        _record_placement_fit(
            fit, placement, ocr_page.page, fitted, preserved, fallbacks
        )
    return fitted, preserved, fallbacks


def _fit_page_placement(
    page: pymupdf.Page,
    placement: LayoutPlacement,
    index: int,
    placements: list[LayoutPlacement],
    fonts: tuple[FontAsset, ...],
    config: Text2PdfConfig,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    separator: str,
    enclosures: list[BoundingBox] | None,
    *,
    use_ocr_bounds: bool,
) -> LetteringFit | None:
    text = _placement_text(placement, translated_page, separator)
    other_boxes = tuple(
        other.bounding_box
        for other_index, other in enumerate(placements)
        if other_index != index
    )
    fit = _fit_lettering(
        page,
        placement,
        text,
        fonts,
        config,
        ocr_page,
        other_boxes,
        use_ocr_bounds=use_ocr_bounds,
    )
    if enclosures is not None:
        fit = _fit_enclosure(page, placement, enclosures, text, fonts, config, fit) or fit
    if fit is not None:
        return fit
    return _fit_compact_lettering(page, placement, text, fonts, config)


def _record_placement_fit(
    fit: LetteringFit | None,
    placement: LayoutPlacement,
    page_number: int,
    fitted: list[LetteringFit],
    preserved: list[LayoutPlacement],
    fallbacks: list[dict[str, object]],
) -> None:
    if fit is None:
        preserved.append(placement)
        fallbacks.append(
            {"span_ids": list(placement.span_ids), "mode": "source_preserved"}
        )
        logger.warning(
            "Lettering fit fallback page: %s span_ids: %s mode: source_preserved; "
            "source lettering kept because the translation did not fit",
            page_number,
            placement.span_ids,
        )
        return
    fitted.append(fit)
    if fit.mode in {"planned", "enclosure"}:
        return
    fallbacks.append(
        {
            "span_ids": list(placement.span_ids),
            "mode": fit.mode,
            "font_size": fit.actual_font_size,
            "padding_rem": fit.config.box_padding_rem,
        }
    )
    log_fit = logger.debug if fit.mode == "compact" else logger.warning
    log_fit(
        "Lettering fit fallback page: %s span_ids: %s mode: %s font_size: %.2f",
        page_number,
        placement.span_ids,
        fit.mode,
        fit.actual_font_size,
    )


def _preserve_overlapping_placements(
    fitted: list[LetteringFit],
    preserved: list[LayoutPlacement],
    fallbacks: list[dict[str, object]],
    page_number: int,
) -> tuple[list[LetteringFit], list[dict[str, object]]]:
    # Repeat because preserving one placement may protect another one too.
    while True:
        conflicts = [
            fit
            for fit in fitted
            if overlaps_preserved_lettering(fit.placement, preserved)
        ]
        if not conflicts:
            return fitted, fallbacks
        for fit in conflicts:
            fitted.remove(fit)
            preserved.append(fit.placement)
            fallbacks.append(
                {
                    "span_ids": list(fit.placement.span_ids),
                    "mode": "source_preserved",
                    "reason": "overlap_with_preserved_lettering",
                }
            )
            logger.warning(
                "Lettering fit fallback page: %s span_ids: %s mode: source_preserved; "
                "neighboring source lettering kept in place",
                page_number,
                fit.placement.span_ids,
            )


def _erase_source_lettering(
    page: pymupdf.Page, fitted: list[LetteringFit], config: Text2PdfConfig
) -> None:
    redactions: list[tuple[pymupdf.Rect, str]] = []
    for fit in fitted:
        for region in fit.placement.erase_regions:
            rect = pymupdf.Rect(
                region.x, region.y, region.x + region.width, region.y + region.height
            )
            background = (
                sample_background_color(page, rect)
                if config.preserve_style
                else config.background_color
            )
            redactions.append((rect, background))
    for rect, background in redactions:
        page.add_redact_annot(rect, fill=_rgb(background), cross_out=False)
    if fitted:
        page.apply_redactions(
            images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
            graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        )


def _insert_fitted_lettering(
    page: pymupdf.Page,
    fitted: list[LetteringFit],
    translated_page: TranslatedPageMetadata,
    fonts: tuple[FontAsset, ...],
    layout_source: str,
) -> None:
    separator = " " if layout_source == "native_vertical_columns" else "\n"
    for fit in fitted:
        _insert_lettering(
            page,
            fit.placement,
            _placement_text(fit.placement, translated_page, separator),
            fonts,
            fit.config,
            minimum_scale=fit.minimum_scale,
            block_anchor=_placement_anchor(fit, layout_source),
            compact=fit.mode == "compact",
        )


def _font_glyph_fallbacks(
    fitted: list[LetteringFit],
    translated_page: TranslatedPageMetadata,
    fonts: tuple[FontAsset, ...],
    page_number: int,
    layout_source: str,
) -> list[dict[str, object]]:
    separator = " " if layout_source == "native_vertical_columns" else "\n"
    fallbacks: list[dict[str, object]] = []
    for fit in fitted:
        text = _placement_text(fit.placement, translated_page, separator)
        missing = missing_glyph_codepoints(fonts, text)
        if not missing:
            continue
        codepoints = [f"U+{codepoint:04X}" for codepoint in missing]
        span_ids = list(fit.placement.span_ids)
        logger.warning(
            "Font glyph fallback page: %s span_ids: %s codepoints: %s replacement: ?",
            page_number,
            ", ".join(str(span_id) for span_id in span_ids),
            ", ".join(codepoints),
        )
        fallbacks.append(
            {
                "mode": "replacement_glyph",
                "span_ids": span_ids,
                "codepoints": codepoints,
                "replacement": "?",
            }
        )
    return fallbacks


def _placement_anchor(
    fit: LetteringFit, layout_source: str
) -> pymupdf.Point | None:
    if fit.mode == "enclosure" or layout_source == "native_vertical_columns":
        box = fit.placement.bounding_box
        return pymupdf.Point(box.x + box.width / 2, box.y + box.height / 2)
    if (
        layout_source not in {"visual", "ocr_boxes"}
        or fit.placement.alignment != "center"
    ):
        return None
    ink = pymupdf.Rect()
    for box in fit.placement.erase_regions:
        ink |= pymupdf.Rect(box.x, box.y, box.x + box.width, box.y + box.height)
    return (ink.tl + ink.br) / 2


def _fit_lettering(
    page: pymupdf.Page,
    placement: LayoutPlacement,
    text: str,
    fonts: tuple[FontAsset, ...],
    config: Text2PdfConfig,
    ocr_page: PageMetadata,
    other_boxes: tuple[BoundingBox, ...],
    *,
    use_ocr_bounds: bool,
) -> LetteringFit | None:
    for candidate in lettering_candidates(
        placement,
        ocr_page,
        page.rect,
        config,
        other_boxes,
        use_ocr_bounds=use_ocr_bounds,
    ):
        try:
            size = _insert_lettering(
                page,
                candidate.placement,
                text,
                fonts,
                candidate.config,
                minimum_scale=candidate.minimum_scale,
                fit_only=True,
            )
        except LetteringFitError:
            continue
        return replace(candidate, actual_font_size=size)
    return None


def _fit_enclosure(
    page: pymupdf.Page,
    placement: LayoutPlacement,
    boxes: list[BoundingBox],
    text: str,
    fonts: tuple[FontAsset, ...],
    config: Text2PdfConfig,
    original: LetteringFit | None,
) -> LetteringFit | None:
    # Keep the already resolved size whenever the complete block fits. Try
    # different width/height combinations inside curved or irregular borders.
    size = (
        (original.actual_font_size if original else None)
        or config.font_size
        or placement.font_size
    )
    minimum_scale = min(1.0, LAYOUT_MINIMUM_FONT_SIZE / size)
    best: LetteringFit | None = None
    best_size = 0.0
    for padding in dict.fromkeys((config.box_padding_rem, 0.0)):
        fitting = replace(config, font_size=size, box_padding_rem=padding)
        best, best_size = _fit_enclosure_padding(
            page,
            placement,
            boxes,
            text,
            fonts,
            fitting,
            minimum_scale,
            size,
            best,
            best_size,
        )
        if best_size >= size:
            return best
    return best


def _fit_enclosure_padding(
    page: pymupdf.Page,
    placement: LayoutPlacement,
    boxes: list[BoundingBox],
    text: str,
    fonts: tuple[FontAsset, ...],
    fitting: Text2PdfConfig,
    minimum_scale: float,
    preferred_size: float,
    best: LetteringFit | None,
    best_size: float,
) -> tuple[LetteringFit | None, float]:
    for box in boxes:
        candidate = replace(placement, bounding_box=box)
        actual = _fit_enclosure_box(
            page, candidate, text, fonts, fitting, minimum_scale
        )
        if actual is None:
            continue
        if actual > best_size:
            best_size = actual
            best = LetteringFit(
                candidate, fitting, minimum_scale, "enclosure", actual
            )
        if actual >= preferred_size:
            return best, best_size
    return best, best_size


def _fit_enclosure_box(
    page: pymupdf.Page,
    candidate: LayoutPlacement,
    text: str,
    fonts: tuple[FontAsset, ...],
    fitting: Text2PdfConfig,
    minimum_scale: float,
) -> float | None:
    try:
        return _insert_lettering(
            page,
            candidate,
            text,
            fonts,
            fitting,
            minimum_scale=minimum_scale,
            fit_only=True,
        )
    except LetteringFitError:
        return None


def _fit_compact_lettering(
    page: pymupdf.Page,
    placement: LayoutPlacement,
    text: str,
    fonts: tuple[FontAsset, ...],
    config: Text2PdfConfig,
) -> LetteringFit | None:
    # Small scans can have rows shorter than a normally spaced 6 pt line.
    # Keep the existing region and try tighter spacing before leaving it untranslated.
    compact_config = replace(config, box_padding_rem=0.0)
    preferred_size = config.font_size or placement.font_size
    minimum_scale = min(1.0, LAYOUT_COMPACT_MINIMUM_FONT_SIZE / preferred_size)
    try:
        actual_size = _insert_lettering(
            page,
            placement,
            text,
            fonts,
            compact_config,
            minimum_scale=minimum_scale,
            fit_only=True,
            compact=True,
        )
    except LetteringFitError:
        return None
    return LetteringFit(placement, compact_config, minimum_scale, "compact", actual_size)


def _available_fonts(
    fonts: tuple[FontAsset, ...], family: str | None
) -> tuple[FontAsset, ...]:
    if family is None:
        return fonts
    path = Path(family)
    if path.is_file():
        resolved_path = path.resolve()
        for font in fonts:
            if font.path.resolve() == resolved_path:
                return (font,)
        metrics = ImageFont.truetype(path.as_posix(), size=1000)
        name, style = metrics.getname()
        return (FontAsset(name or path.stem, style or "Regular", path, metrics),)
    matches = tuple(
        font for font in fonts if font.family.casefold() == family.casefold()
    )
    if not matches:
        raise ValueError("Configured visual-lettering font is unavailable")
    return matches


def _font_fallback_chain(
    fonts: tuple[FontAsset, ...], preferred_fonts: tuple[FontAsset, ...]
) -> tuple[FontAsset, ...]:
    preferred_paths = {font.path.resolve() for font in preferred_fonts}
    fallback_fonts = tuple(
        font for font in fonts if font.path.resolve() not in preferred_paths
    )
    return (*preferred_fonts, *fallback_fonts)


def _placement_text(
    placement: LayoutPlacement,
    translated_page: TranslatedPageMetadata,
    separator: str = "\n",
) -> str:
    # The LLM selects placements only: use the provided translations verbatim.
    return separator.join(
        translated_page.text[index].translation.translation
        for index in placement.span_ids
    )


def _insert_lettering(
    page: pymupdf.Page,
    placement: LayoutPlacement,
    text: str,
    fonts: tuple[FontAsset, ...],
    config: Text2PdfConfig,
    *,
    minimum_scale: float = LAYOUT_MINIMUM_TEXT_SCALE,
    fit_only: bool = False,
    block_anchor: pymupdf.Point | None = None,
    compact: bool = False,
) -> float:
    asset = fonts[placement.font_index]
    font = asset.pdf_font
    text, _ = replace_unsupported_glyphs(fonts, text)
    rect = _lettering_rect(placement, config)
    if rect.is_empty:
        raise LetteringFitError(
            "Page lettering box is smaller than the configured padding"
        )
    size = config.font_size or placement.font_size
    color = placement.text_color if config.preserve_style else config.text_color
    css = _lettering_css(fonts, placement.font_index, placement, size, color, compact)
    html = _lettering_html(text)
    archive = _lettering_archive(fonts)
    if fit_only or block_anchor is not None:
        rect, fitted_size = _fit_lettering_story(
            rect,
            placement,
            html,
            css,
            archive,
            minimum_scale,
            size,
            block_anchor,
        )
        if fit_only:
            return fitted_size
    return _write_lettering_story(
        page,
        placement,
        font,
        rect,
        html,
        css,
        archive,
        minimum_scale,
        size,
        color,
    )


def _lettering_rect(
    placement: LayoutPlacement, config: Text2PdfConfig
) -> pymupdf.Rect:
    box = placement.bounding_box
    padding = config.box_padding_rem * PDF_POINTS_PER_REM
    return pymupdf.Rect(
        box.x + padding,
        box.y + padding,
        box.x + box.width - padding,
        box.y + box.height - padding,
    )


def _lettering_css(
    fonts: tuple[FontAsset, ...],
    preferred_font_index: int,
    placement: LayoutPlacement,
    size: float,
    color: str,
    compact: bool,
) -> str:
    font_faces = ""
    for index, asset in enumerate(fonts):
        filename = asset.path.name.replace("\\", "\\\\").replace("'", "\\'")
        font_faces += "".join(
            f"@font-face {{font-family: Lettering{index}; "
            f"src: url('font-{index}/{filename}'); "
            f"font-weight: {weight}; font-style: {style};}}"
            for weight in ("normal", "bold")
            for style in ("normal", "italic")
        )
    font_order = (
        preferred_font_index,
        *(index for index in range(len(fonts)) if index != preferred_font_index),
    )
    font_stack = ", ".join(f"Lettering{index}" for index in font_order)
    line_height = "line-height: 1;" if compact else ""
    return (
        font_faces
        + f"* {{font-family: {font_stack}; font-size: {size:g}pt; color: {color};"
        f"{line_height}}}"
        f"body {{margin: 0; padding: 0; text-align: {placement.alignment};"
        f"font-weight: {'bold' if placement.bold else 'normal'};"
        f"font-style: {'italic' if placement.italic else 'normal'};}}"
    )


def _lettering_archive(fonts: tuple[FontAsset, ...]) -> pymupdf.Archive:
    archive = pymupdf.Archive()
    for index, asset in enumerate(fonts):
        archive.add(
            asset.path.resolve().as_posix(),
            path=f"font-{index}/{asset.path.name}",
        )
    return archive


def _lettering_html(text: str) -> str:
    return "<div>" + "<br>".join(escape(line) for line in text.splitlines()) + "</div>"


def _write_lettering_story(
    page: pymupdf.Page,
    placement: LayoutPlacement,
    font: pymupdf.Font,
    rect: pymupdf.Rect,
    html: str,
    css: str,
    archive: pymupdf.Archive,
    minimum_scale: float,
    size: float,
    color: str,
) -> float:
    document = page.parent
    if document is None:
        raise ValueError("Cannot insert lettering on an orphan page")
    first_new_xref = document.xref_length()
    spare_height, scale = page.insert_htmlbox(
        rect,
        html,
        css=css,
        archive=archive,
        rotate=placement.rotation,
        scale_low=minimum_scale,
    )
    if spare_height < 0:
        raise LetteringFitError(
            "Translated lettering cannot fit within its planned text region"
        )
    apply_lettering_emphasis(
        document,
        first_new_xref,
        bold=placement.bold and not font.is_bold,
        italic=placement.italic and not font.is_italic,
        font_size=size,
        color=_rgb(color),
    )
    return size * scale


def _fit_lettering_story(
    rect: pymupdf.Rect,
    placement: LayoutPlacement,
    html: str,
    css: str,
    archive: pymupdf.Archive,
    minimum_scale: float,
    size: float,
    block_anchor: pymupdf.Point | None,
) -> tuple[pymupdf.Rect, float]:
    if not 0 <= minimum_scale <= 1:
        raise ValueError("minimum_scale must be in [0, 1]")
    fitting_rect = _story_fitting_rect(rect, placement.rotation)
    story = pymupdf.Story(
        html=html, user_css="body {margin:1px;}" + css, archive=archive
    )
    fit = story.fit_scale(
        fitting_rect,
        scale_min=1,
        scale_max=None if minimum_scale == 0 else 1 / minimum_scale,
        flags=pymupdf.mupdf.FZ_PLACE_STORY_FLAG_NO_OVERFLOW,
    )
    if not fit.big_enough:
        raise LetteringFitError(
            "Translated lettering cannot fit within its planned text region"
        )
    scale = 1 / fit.parameter
    if block_anchor is not None:
        rect = _anchor_lettering_story(
            rect, fitting_rect, fit, scale, placement, block_anchor
        )
    return rect, size * scale


def _story_fitting_rect(
    rect: pymupdf.Rect, rotation: int
) -> pymupdf.Rect:
    if rotation in (90, 270):
        return pymupdf.Rect(0, 0, rect.height, rect.width)
    return pymupdf.Rect(0, 0, rect.width, rect.height)


def _anchor_lettering_story(
    rect: pymupdf.Rect,
    fitting_rect: pymupdf.Rect,
    fit: pymupdf.Story.FitResult,
    scale: float,
    placement: LayoutPlacement,
    block_anchor: pymupdf.Point,
) -> pymupdf.Rect:
    # Story lays out from the top in text coordinates, including when rotated.
    filled_rect = pymupdf.Rect(fit.filled)
    used = filled_rect.y1 * scale
    directions = {0: (0, 1), 90: (1, 0), 180: (0, -1), 270: (-1, 0)}
    starts = {0: rect.y0, 90: rect.x0, 180: -rect.y1, 270: -rect.x1}
    dx, dy = directions[placement.rotation]
    desired = (
        dx * block_anchor.x
        + dy * block_anchor.y
        - starts[placement.rotation]
        - used / 2
    )
    shift = max(0.0, min(desired, fitting_rect.height - used))
    return rect + (dx * shift, dy * shift, dx * shift, dy * shift)


def _rgb(value: str) -> tuple[float, float, float]:
    return (
        int(value[1:3], 16) / 255,
        int(value[3:5], 16) / 255,
        int(value[5:7], 16) / 255,
    )
