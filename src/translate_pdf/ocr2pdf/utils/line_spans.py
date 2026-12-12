"""Join the fragments PyMuPDF reports for one printed line."""

from ..model.constant import LINE_SPAN_MAXIMUM_GAP_RATIO
from ..model.metadata import TextSpan


def merge_line_spans(line: list[TextSpan]) -> list[TextSpan]:
    """Return one span per contiguous run of text in a line.

    Justified text arrives as one span per word and space. Translating those
    separately loses the sentence, and no replacement can fit one word per row.
    Fragments separated by a wide gap, such as table cells, stay apart.
    """
    runs: list[list[TextSpan]] = []
    for span in line:
        if runs and _continues_run(runs[-1][-1], span):
            runs[-1].append(span)
        else:
            runs.append([span])
    return [_merge_run(run) for run in runs]


def _continues_run(previous: TextSpan, span: TextSpan) -> bool:
    gap = span["bbox"][0] - previous["bbox"][2]
    return gap <= previous["size"] * LINE_SPAN_MAXIMUM_GAP_RATIO


def _merge_run(run: list[TextSpan]) -> TextSpan:
    if len(run) == 1:
        return run[0]
    # Spaces must not widen the box or decide the style of the line.
    visible = [span for span in run if span["text"].strip()] or run
    dominant = max(visible, key=lambda span: len(span["text"].strip()))
    return {
        "text": "".join(span["text"] for span in run).strip(),
        "font": dominant["font"],
        "size": dominant["size"],
        "bbox": (
            min(span["bbox"][0] for span in visible),
            min(span["bbox"][1] for span in visible),
            max(span["bbox"][2] for span in visible),
            max(span["bbox"][3] for span in visible),
        ),
    }
