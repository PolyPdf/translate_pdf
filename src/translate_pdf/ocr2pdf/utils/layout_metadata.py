"""Convert Layout's JSON into the existing page result without losing picture text."""

from itertools import groupby
from typing import cast

from ..model.metadata import TextSpan
from ..model.ocr_result import OcrResult
from .line_spans import merge_line_spans
from .metadata import extract_text_metadata
from .paragraphs import join_paragraphs


def object_fields(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise TypeError("Expected a JSON object with string keys")
    return cast(dict[str, object], value)


def object_items(value: object) -> list[dict[str, object]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise TypeError("Expected a JSON array")
    return [object_fields(item) for item in value]


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("Expected a numeric span value")
    return float(value)


def _span(value: dict[str, object]) -> TextSpan:
    text = value.get("text")
    if not isinstance(text, str):
        raise TypeError("Expected span text")
    bbox = value.get("bbox")
    if not isinstance(bbox, list) or len(bbox) != 4:
        raise ValueError("Expected a four-value span bounding box")
    font = value.get("font")
    return {
        "text": text,
        "font": font if isinstance(font, str) else "",
        "size": _number(value.get("size")),
        "bbox": (_number(bbox[0]), _number(bbox[1]), _number(bbox[2]), _number(bbox[3])),
    }


def _span_key(span: TextSpan) -> tuple[str, tuple[float, float, float, float]]:
    return span["text"], span["bbox"]


def _source_blocks(
    fulltext: object,
    boxes: list[dict[str, object]],
) -> list[list[dict[str, object]]]:
    if fulltext is not None:
        return [object_items(block.get("lines")) for block in object_items(fulltext)]
    return [object_items(box.get("textlines")) for box in boxes]


def _source_lines(
    fulltext: object,
    boxes: list[dict[str, object]],
) -> list[dict[str, object]]:
    return [line for block in _source_blocks(fulltext, boxes) for line in block]


def _normalize_lines(source_lines: list[dict[str, object]]) -> list[list[TextSpan]]:
    return [
        [_span(span) for span in object_items(line.get("spans"))]
        for line in source_lines
    ]


def _add_box_textlines_to_order(
    order: dict[int, None],
    box: dict[str, object],
    span_line_indices: dict[tuple[str, tuple[float, float, float, float]], int],
) -> None:
    for line in object_items(box.get("textlines")):
        for value in object_items(line.get("spans")):
            index = span_line_indices.get(_span_key(_span(value)))
            if index is not None:
                order.setdefault(index, None)


def _line_center(spans: list[TextSpan]) -> tuple[float, float]:
    left = min(span["bbox"][0] for span in spans)
    top = min(span["bbox"][1] for span in spans)
    right = max(span["bbox"][2] for span in spans)
    bottom = max(span["bbox"][3] for span in spans)
    return (
        (left + right) / 2,
        (top + bottom) / 2,
    )


def _add_lines_contained_in_box(
    order: dict[int, None],
    box: dict[str, object],
    lines: list[list[TextSpan]],
) -> None:
    x0, y0 = _number(box.get("x0")), _number(box.get("y0"))
    x1, y1 = _number(box.get("x1")), _number(box.get("y1"))
    for index, spans in enumerate(lines):
        if index in order or not spans:
            continue
        center_x, center_y = _line_center(spans)
        if x0 <= center_x <= x1 and y0 <= center_y <= y1:
            order[index] = None


def _ordered_lines(
    boxes: list[dict[str, object]],
    lines: list[list[TextSpan]],
) -> list[list[TextSpan]]:
    # Fulltext is the single source of spans; region copies only determine order.
    # Geometry also assigns picture/table text that has no region textlines.
    span_line_indices = {
        _span_key(span): index for index, line in enumerate(lines) for span in line
    }
    order: dict[int, None] = {}
    for box in boxes:
        _add_box_textlines_to_order(order, box, span_line_indices)
        _add_lines_contained_in_box(order, box, lines)

    for index in range(len(lines)):
        order.setdefault(index, None)
    return [lines[index] for index in order]


def _build_text(lines: list[list[TextSpan]]) -> str:
    return "\n".join(
        "".join(span["text"] for span in line)
        for line in lines
    ) + ("\n" if lines else "")


def _join_block_paragraphs(
    ordered_lines: list[list[TextSpan]],
    blocks: list[list[dict[str, object]]],
) -> list[TextSpan]:
    block_indices = {
        _span_key(span): index
        for index, block in enumerate(blocks)
        for line in _normalize_lines(block)
        for span in line
    }
    return join_paragraphs(
        [
            [span for line in lines for span in merge_line_spans(line)]
            for _, lines in groupby(
                filter(None, ordered_lines),
                key=lambda line: block_indices[_span_key(line[0])],
            )
        ]
    )


def parse_layout_result(
    value: object,
    page_number: int,
    ocr_attempted: bool,
    *,
    paragraphs: bool = False,
) -> OcrResult:
    pages = object_items(object_fields(value).get("pages"))
    if len(pages) != 1 or pages[0].get("page_number") != page_number:
        raise ValueError("Unexpected Layout result page number")

    page = pages[0]
    boxes = object_items(page.get("boxes"))
    fulltext = page.get("fulltext")
    lines = _normalize_lines(_source_lines(fulltext, boxes))
    ordered_lines = _ordered_lines(boxes, lines)
    spans = (
        _join_block_paragraphs(ordered_lines, _source_blocks(fulltext, boxes))
        if paragraphs
        else [span for line in ordered_lines for span in merge_line_spans(line)]
    )
    return OcrResult(
        page_number=page_number,
        text=_build_text(ordered_lines),
        metadata=extract_text_metadata(spans),
        ocr_attempted=ocr_attempted,
    )
