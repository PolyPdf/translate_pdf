"""Build original synthetic inputs; persist bytes before exporting fixtures."""

from collections.abc import Callable

import pymupdf

from ..model.benchmark_case import BenchmarkCase
from .sample_artwork import load_sample_artwork
from .scientific_papers import render_scientific_paper


def build_sample_pdf(case: BenchmarkCase, persist: Callable[[bytes], None]) -> bytes:
    artwork = load_sample_artwork(case.artwork_sha256) if case.artwork_sha256 else None
    with pymupdf.open() as document:
        for reference in case.pages:
            height = 1560.0 if case.style == "manhwa" else 842.0
            if artwork is not None:
                image = pymupdf.Pixmap(artwork)
                height = 595 * image.height / image.width
            page = document.new_page(width=595, height=height)
            if case.style in {"manga", "manhwa"}:
                _comic(
                    page, reference.source.splitlines(), case.style == "manga", artwork
                )
            elif case.style in {"scientific-line", "scientific-bar"}:
                render_scientific_paper(
                    page, reference.source, bars=case.style == "scientific-bar"
                )
            elif case.style == "vertical":
                for index, line in enumerate(reference.source.splitlines()):
                    _vertical(page, line, 470 - index * 100, 90, 22, 26)
            elif case.style == "scientific":
                heading, _, body = reference.source.partition("\n")
                _textbox(page, pymupdf.Rect(48, 50, 547, 100), heading, "tibo", 20)
                page.draw_line((48, 103), (547, 103), color=(0.2, 0.3, 0.4), width=1)
                _textbox(page, pymupdf.Rect(48, 125, 547, 790), body, "tiro", 13)
            else:
                font = "japan" if case.source_language.value == "jpn" else "helv"
                _textbox(
                    page, pymupdf.Rect(48, 72, 547, 760), reference.source, font, 16
                )
        if case.style == "scanned":
            with pymupdf.open() as scanned:
                for page in document:
                    target = scanned.new_page(
                        width=page.rect.width, height=page.rect.height
                    )
                    target.insert_image(target.rect, pixmap=page.get_pixmap(dpi=160))
                content = scanned.tobytes(garbage=4, deflate=True, no_new_id=True)
        else:
            content = document.tobytes(garbage=4, deflate=True, no_new_id=True)
    persist(content)
    return content


def _textbox(
    page: pymupdf.Page, rect: pymupdf.Rect, text: str, font: str, size: float
) -> None:
    if (
        page.insert_textbox(rect, text, fontname=font, fontsize=size, lineheight=1.65)
        < 0
    ):
        raise ValueError("Sample text does not fit on its page")


def _vertical(
    page: pymupdf.Page,
    text: str,
    x: float,
    y: float,
    size: float,
    spacing: float,
    max_rows: int = 12,
) -> None:
    # Upright glyphs, top-to-bottom columns moving right-to-left.
    for index, character in enumerate(text):
        column, row = divmod(index, max_rows)
        offset_x, offset_y = (
            (size * 0.5, -size * 0.45) if character in "。、" else (0, 0)
        )
        page.insert_text(
            (x - column * spacing + offset_x, y + row * spacing + offset_y),
            character,
            fontname="japan",
            fontsize=size,
        )


def _comic(
    page: pymupdf.Page, lines: list[str], manga: bool, artwork: bytes | None
) -> None:
    if len(lines) != 4:
        raise ValueError("Comic fixtures need four speech bubbles")
    if artwork is not None:
        _illustrated_comic(page, lines, manga, artwork)
        return
    for index, line in enumerate(lines):
        if manga:
            x, y, width, height = (
                310 - (index % 2) * 285,
                24 + (index // 2) * 400,
                260,
                380,
            )
            background = (0.94, 0.94, 0.94)
        else:
            x, y, width, height = 28, 24 + index * 385, 539, 345
            background = (0.87, 0.93, 0.98) if index % 2 else (0.98, 0.91, 0.86)
        panel = pymupdf.Rect(x, y, x + width, y + height)
        page.draw_rect(panel, color=(0.1, 0.1, 0.15), fill=background, width=2)
        center = x + width * 0.32
        page.draw_circle(
            (center, y + height - 102), 30, color=(0.1, 0.1, 0.15), fill=(1, 0.95, 0.87)
        )
        page.draw_line(
            (center, y + height - 72),
            (center, y + height - 16),
            color=(0.15, 0.2, 0.3),
            width=16,
        )
        page.draw_circle((center - 10, y + height - 105), 2, fill=(0, 0, 0))
        page.draw_circle((center + 10, y + height - 105), 2, fill=(0, 0, 0))
        bubble = pymupdf.Rect(
            x + 18, y + 15, x + width - 18, y + (245 if manga else 140)
        )
        page.draw_oval(bubble, color=(0.1, 0.1, 0.15), fill=(1, 1, 1), width=1.5)
        if manga:
            _vertical(page, line, bubble.x1 - 65, bubble.y0 + 30, 15, 17)
        else:
            _textbox(
                page,
                pymupdf.Rect(
                    bubble.x0 + 40, bubble.y0 + 30, bubble.x1 - 40, bubble.y1 - 15
                ),
                line,
                "helv",
                15,
            )


def _illustrated_comic(
    page: pymupdf.Page, lines: list[str], manga: bool, artwork: bytes
) -> None:
    page.insert_image(page.rect, stream=artwork)
    width, height = page.rect.width, page.rect.height
    for index, line in enumerate(lines):
        if manga:
            left = (0.505 if index % 2 == 0 else 0.005) * width
            top = (0.005 + (index // 2) * 0.5) * height
            bubble = pymupdf.Rect(
                left + width * 0.33,
                top + height * 0.02,
                left + width * 0.482,
                top + height * 0.19,
            )
        else:
            top = height * index / 4
            bubble = pymupdf.Rect(
                width * 0.32, top + height * 0.008, width * 0.955, top + height * 0.058
            )
        page.draw_oval(bubble, color=(0.08, 0.08, 0.1), fill=(1, 1, 1), width=1.2)
        if manga:
            size, spacing = 14.0, 17.0
            columns = 2 if len(line) > 8 else 1
            rows = (len(line) + columns - 1) // columns
            x = bubble.x0 + bubble.width / 2 - size / 2 + (columns - 1) * spacing / 2
            y = bubble.y0 + (bubble.height - rows * spacing) / 2 + size
            _vertical(page, line, x, y, size, spacing, rows)
        else:
            available = page.insert_textbox(
                pymupdf.Rect(
                    bubble.x0 + 22,
                    bubble.y0 + bubble.height / 2 - 10,
                    bubble.x1 - 22,
                    bubble.y1 - 6,
                ),
                line,
                fontname="helv",
                fontsize=14,
                align=pymupdf.TEXT_ALIGN_CENTER,
            )
            if available < 0:
                raise ValueError("Comic dialogue does not fit its speech bubble")
