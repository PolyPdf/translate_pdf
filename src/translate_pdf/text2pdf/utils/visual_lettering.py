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
    LAYOUT_MINIMUM_TEXT_SCALE,
    LAYOUT_NOTE_MARGIN,
    PDF_POINTS_PER_REM,
)
from ..model.font_asset import FontAsset
from ..model.layout_placement import LayoutPlacement
from ..model.lettering_fit import LetteringFit
from ..model.lettering_fit_error import LetteringFitError
from ..model.page_layout_validation_error import PageLayoutValidationError
from ..model.text2pdf_config import Text2PdfConfig
from .lettering_fit import lettering_candidates, overlaps_preserved_lettering
from .lettering_style import apply_lettering_emphasis
from .llm_layout import evaluate_page_layout
from .ocr_layout_fallback import build_ocr_layout_fallback

logger = logging.getLogger(__name__)


def render_visual_page(
    page: pymupdf.Page,
    ocr_page: PageMetadata,
    translated_page: TranslatedPageMetadata,
    config: Text2PdfConfig,
    fonts: tuple[FontAsset, ...],
    document_type: DocumentType,
    llm_config: LlmConfig,
) -> dict[str, object]:
    # Image coordinates and placement coordinates must use the same orientation.
    original_rotation = page.rotation
    if original_rotation:
        page.remove_rotation()
    selected_fonts = _available_fonts(fonts, config.font_family)
    layout_fallback_reason: str | None = None
    try:
        placements = evaluate_page_layout(
            page,
            ocr_page,
            translated_page,
            selected_fonts,
            config,
            document_type,
            llm_config,
        )
    except PageLayoutValidationError as error:
        layout_fallback_reason = str(error)
        placements = build_ocr_layout_fallback(
            page, ocr_page, translated_page, selected_fonts, config
        )
        logger.warning(
            "Page layout fallback page: %s model: %s mode: ocr_boxes reason: %s",
            ocr_page.page,
            llm_config.model,
            layout_fallback_reason,
        )
    if not placements:
        return {"placements": [], "requested_placements": [], "fallbacks": []}

    # Resolve every placement before erasing any source lettering. Failed fits
    # use a note and leave the source region intact.
    fitted: list[LetteringFit] = []
    notes: list[LayoutPlacement] = []
    fallbacks: list[dict[str, object]] = []
    if layout_fallback_reason is not None:
        fallbacks.append({"mode": "ocr_boxes", "reason": layout_fallback_reason})
    for index, placement in enumerate(placements):
        fit = _fit_lettering(
            page,
            placement,
            _placement_text(placement, translated_page),
            selected_fonts,
            config,
            ocr_page,
            tuple(
                other.bounding_box for i, other in enumerate(placements) if i != index
            ),
            # OCR coordinates may use a different orientation on rotated pages.
            use_ocr_bounds=not original_rotation,
        )
        if fit is None:
            notes.append(placement)
            fallbacks.append({"span_ids": list(placement.span_ids), "mode": "pdf_note"})
            logger.warning(
                "Lettering fit fallback page: %s span_ids: %s mode: pdf_note; "
                "source lettering preserved and full translation added as a PDF note",
                ocr_page.page,
                placement.span_ids,
            )
        else:
            fitted.append(fit)
            if fit.mode != "planned":
                fallbacks.append(
                    {
                        "span_ids": list(placement.span_ids),
                        "mode": fit.mode,
                        "font_size": fit.actual_font_size,
                        "padding_rem": fit.config.box_padding_rem,
                    }
                )
                logger.warning(
                    "Lettering fit fallback page: %s span_ids: %s mode: %s font_size: %.2f",
                    ocr_page.page,
                    placement.span_ids,
                    fit.mode,
                    fit.actual_font_size,
                )

    # A neighboring placement must not erase or cover a region kept for a note.
    # Repeat because moving a conflicting placement to notes protects it too.
    while True:
        conflicts = [
            fit for fit in fitted if overlaps_preserved_lettering(fit.placement, notes)
        ]
        if not conflicts:
            break
        for fit in conflicts:
            fitted.remove(fit)
            notes.append(fit.placement)
            fallbacks.append(
                {
                    "span_ids": list(fit.placement.span_ids),
                    "mode": "pdf_note",
                    "reason": "overlap_with_preserved_lettering",
                }
            )
            logger.warning(
                "Lettering fit fallback page: %s span_ids: %s mode: pdf_note; "
                "neighboring source lettering must be preserved",
                ocr_page.page,
                fit.placement.span_ids,
            )

    for fit in fitted:
        placement = fit.placement
        background = (
            placement.background_color
            if config.preserve_style
            else config.background_color
        )
        for region in placement.erase_regions:
            rect = pymupdf.Rect(
                region.x, region.y, region.x + region.width, region.y + region.height
            )
            page.add_redact_annot(rect, fill=_rgb(background), cross_out=False)
    if fitted:
        page.apply_redactions(
            images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
            graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        )

    for fit in fitted:
        _insert_lettering(
            page,
            fit.placement,
            _placement_text(fit.placement, translated_page),
            selected_fonts,
            fit.config,
            minimum_scale=fit.minimum_scale,
        )
    for placement in notes:
        box = placement.bounding_box
        point = pymupdf.Point(
            max(page.rect.x0, min(box.x, page.rect.x1 - LAYOUT_NOTE_MARGIN)),
            max(page.rect.y0, min(box.y, page.rect.y1 - LAYOUT_NOTE_MARGIN)),
        )
        note = page.add_text_annot(point, _placement_text(placement, translated_page))
        note.set_info(title="Translated text", subject="Lettering fit fallback")
        note.update()
    return {
        "placements": [
            {
                **asdict(fit.placement),
                "font_size": fit.actual_font_size,
                "padding_rem": fit.config.box_padding_rem,
            }
            for fit in fitted
        ],
        "requested_placements": [asdict(placement) for placement in placements],
        "fallbacks": fallbacks,
        "fonts": [
            {"family": font.family, "style": font.style, "path": font.path.as_posix()}
            for font in selected_fonts
        ],
    }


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


def _placement_text(
    placement: LayoutPlacement, translated_page: TranslatedPageMetadata
) -> str:
    # The LLM selects placements only: use the provided translations verbatim.
    return "\n".join(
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
) -> float:
    asset = fonts[placement.font_index]
    font = asset.pdf_font
    if any(
        not font.has_glyph(ord(character))
        for character in text
        if not character.isspace()
    ):
        raise ValueError(
            "Selected lettering font does not support all translated characters"
        )
    box = placement.bounding_box
    padding = config.box_padding_rem * PDF_POINTS_PER_REM
    rect = pymupdf.Rect(
        box.x + padding,
        box.y + padding,
        box.x + box.width - padding,
        box.y + box.height - padding,
    )
    if rect.is_empty:
        raise LetteringFitError(
            "Page lettering box is smaller than the configured padding"
        )
    size = config.font_size or placement.font_size
    color = placement.text_color if config.preserve_style else config.text_color
    filename = asset.path.name.replace("\\", "\\\\").replace("'", "\\'")
    font_faces = "".join(
        f"@font-face {{font-family: Lettering; src: url('{filename}');"
        f"font-weight: {weight}; font-style: {style};}}"
        for weight in ("normal", "bold")
        for style in ("normal", "italic")
    )
    css = (
        font_faces
        + f"* {{font-family: Lettering; font-size: {size:g}pt; color: {color};}}"
        f"body {{margin: 0; padding: 0; text-align: {placement.alignment};"
        f"font-weight: {'bold' if placement.bold else 'normal'};"
        f"font-style: {'italic' if placement.italic else 'normal'};}}"
    )
    html = "<div>" + "<br>".join(escape(line) for line in text.splitlines()) + "</div>"
    archive = pymupdf.Archive(asset.path.parent.as_posix())
    if fit_only:
        if not 0 <= minimum_scale <= 1:
            raise ValueError("minimum_scale must be in [0, 1]")
        if placement.rotation in (90, 270):
            fitting_rect = pymupdf.Rect(0, 0, rect.height, rect.width)
        else:
            fitting_rect = pymupdf.Rect(0, 0, rect.width, rect.height)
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
        return size * scale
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


def _rgb(value: str) -> tuple[float, float, float]:
    return (
        int(value[1:3], 16) / 255,
        int(value[3:5], 16) / 255,
        int(value[5:7], 16) / 255,
    )
