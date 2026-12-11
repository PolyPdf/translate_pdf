from html import escape
from typing import Protocol

import pymupdf

from ..model.font_asset import FontAsset
from ..model.layout_placement import LayoutPlacement
from ..model.lettering_fit_error import LetteringFitError


class LetteringEmphasisWriter(Protocol):
    def __call__(
        self,
        document: pymupdf.Document,
        first_new_xref: int,
        *,
        bold: bool,
        italic: bool,
        font_size: float,
        color: tuple[float, float, float],
    ) -> None: ...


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
    emphasis_writer: LetteringEmphasisWriter,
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
    emphasis_writer(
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


