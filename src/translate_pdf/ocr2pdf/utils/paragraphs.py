"""Join the printed lines of born-digital prose into paragraphs."""

import re
from collections import defaultdict
from itertools import pairwise
from statistics import median
from unicodedata import east_asian_width

from ..model.constant import (
    LINE_SPAN_MAXIMUM_GAP_RATIO,
    PARAGRAPH_CLOSING_MARKS,
    PARAGRAPH_FILL_TOLERANCE_RATIO,
    PARAGRAPH_INDENT_RATIO,
    PARAGRAPH_MAXIMUM_PITCH_RATIO,
    PARAGRAPH_MINIMUM_WRAPPED_WORDS,
    PARAGRAPH_PITCH_TOLERANCE_RATIO,
    PARAGRAPH_SENTENCE_ENDINGS,
    PARAGRAPH_SIZE_TOLERANCE,
)
from ..model.metadata import TextSpan

_LIST_MARKER = re.compile(r"^(?:[•◦▪‣·*–—-]\s|\d{1,3}[.)]\s|[A-Za-z][.)]\s)")


def has_wide_characters(text: str) -> bool:
    """Return whether text contains East Asian full-width characters."""
    return any(east_asian_width(character) in {"W", "F"} for character in text)


def join_paragraphs(blocks: list[list[TextSpan]]) -> list[TextSpan]:
    """Return one span per paragraph from the line spans of each text block.

    Translating line by line splits sentences across requests. Lines of separate
    blocks join only mid-sentence, so one-line items such as dialogue stay apart.
    East Asian pages stay unchanged: they may set one character per line in
    vertical columns.
    """
    spans = [span for block in blocks for span in block]
    if any(has_wide_characters(span["text"]) for span in spans):
        return spans
    block_rows = [
        _join_rows([span for span in block if span["text"].strip()])
        for block in blocks
    ]
    rows = [(index, row) for index, group in enumerate(block_rows) for row in group]
    if not rows:
        return []
    pitches = _typical_pitches([row for _, row in rows])
    paragraphs = [rows[0][1]]
    for (previous_block, previous), (block, row) in pairwise(rows):
        if _follows(previous, row, pitches) and (
            _stops_mid_sentence(previous["text"], row["text"])
            or (block == previous_block and _fills_block(previous, block_rows[block]))
        ):
            paragraphs[-1] = _combine(
                paragraphs[-1], row, _join_text(paragraphs[-1]["text"], row["text"])
            )
        else:
            paragraphs.append(row)
    return paragraphs


def _join_rows(spans: list[TextSpan]) -> list[TextSpan]:
    """Rejoin rows that wide justification gaps split into several lines."""
    rows: list[TextSpan] = []
    for span in spans:
        if rows and _same_row(rows[-1], span):
            text = f"{rows[-1]['text'].rstrip()} {span['text'].lstrip()}"
            rows[-1] = _combine(rows[-1], span, text)
        else:
            rows.append(span)
    return rows


def _same_row(previous: TextSpan, span: TextSpan) -> bool:
    size = previous["size"]
    center_offset = (
        span["bbox"][1] + span["bbox"][3] - previous["bbox"][1] - previous["bbox"][3]
    ) / 2
    gap = span["bbox"][0] - previous["bbox"][2]
    return (
        abs(size - span["size"]) <= PARAGRAPH_SIZE_TOLERANCE
        and abs(center_offset) <= size / 4
        and -size / 2 <= gap <= size * LINE_SPAN_MAXIMUM_GAP_RATIO
    )


def _typical_pitches(rows: list[TextSpan]) -> dict[int, float]:
    """Measure the usual distance between successive rows of each font size."""
    pitches: defaultdict[int, list[float]] = defaultdict(list)
    for previous, row in pairwise(rows):
        pitch = row["bbox"][1] - previous["bbox"][1]
        if 0 < pitch <= previous["size"] * PARAGRAPH_MAXIMUM_PITCH_RATIO:
            pitches[round(previous["size"])].append(pitch)
    return {size: median(values) for size, values in pitches.items()}


def _follows(
    previous: TextSpan, row: TextSpan, pitches: dict[int, float]
) -> bool:
    """Return whether style and position allow a row to continue the previous."""
    size = previous["size"]
    if previous["font"] != row["font"]:
        return False
    if abs(size - row["size"]) > PARAGRAPH_SIZE_TOLERANCE:
        return False
    pitch = row["bbox"][1] - previous["bbox"][1]
    typical = pitches.get(round(size), 0.0)
    if not 0 < pitch <= typical * PARAGRAPH_PITCH_TOLERANCE_RATIO:
        return False
    if row["bbox"][0] > previous["bbox"][0] + size * PARAGRAPH_INDENT_RATIO:
        return False
    return _overlaps_horizontally(previous, row) and not _LIST_MARKER.match(
        row["text"].lstrip()
    )


def _fills_block(previous: TextSpan, block_rows: list[TextSpan]) -> bool:
    # A line that stops well short of its block ends the paragraph.
    right = max(row["bbox"][2] for row in block_rows)
    tolerance = previous["size"] * PARAGRAPH_FILL_TOLERANCE_RATIO
    return previous["bbox"][2] >= right - tolerance


def _stops_mid_sentence(previous: str, row: str) -> bool:
    ending = previous.rstrip().rstrip(PARAGRAPH_CLOSING_MARKS)
    return (
        len(previous.split()) >= PARAGRAPH_MINIMUM_WRAPPED_WORDS
        and not ending.endswith(tuple(PARAGRAPH_SENTENCE_ENDINGS))
        and row.lstrip()[:1].islower()
    )


def _overlaps_horizontally(first: TextSpan, second: TextSpan) -> bool:
    return first["bbox"][0] < second["bbox"][2] and second["bbox"][0] < first["bbox"][2]


def _join_text(paragraph: str, row: str) -> str:
    head, tail = paragraph.rstrip(), row.lstrip()
    if head.endswith("­"):
        return head[:-1] + tail
    # A hyphen between a letter and a lower-case continuation splits one word.
    if head.endswith("-") and head[-2:-1].isalpha() and tail[:1].islower():
        return head[:-1] + tail
    return f"{head} {tail}"


def _combine(first: TextSpan, second: TextSpan, text: str) -> TextSpan:
    return {
        "text": text,
        "font": first["font"],
        "size": first["size"],
        "bbox": (
            min(first["bbox"][0], second["bbox"][0]),
            min(first["bbox"][1], second["bbox"][1]),
            max(first["bbox"][2], second["bbox"][2]),
            max(first["bbox"][3], second["bbox"][3]),
        ),
    }
