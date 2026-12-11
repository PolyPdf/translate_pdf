from collections import Counter
from math import isfinite
from statistics import fmean

from ...ocr2pdf.model.metadata import BoundingBox, PageMetadata
from ...translate.model.metadata import TranslatedPageMetadata
from ..model.constant import DEFAULT_FONT_SIZE
from ..model.line_span import LineSpan
from ..model.text_line import TextLine


def _read_font_size(value: str) -> float:
    normalized = value.strip().casefold()
    if normalized.endswith(("px", "pt")):
        normalized = normalized[:-2].strip()
    try:
        size = float(normalized)
    except ValueError:
        return DEFAULT_FONT_SIZE
    return size if isfinite(size) and size > 0 else DEFAULT_FONT_SIZE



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


