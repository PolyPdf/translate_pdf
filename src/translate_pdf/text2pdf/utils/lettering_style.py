import re

import pymupdf

from ..model.constant import LETTERING_ITALIC_SHEAR, LETTERING_TEXT_MATRIX_PATTERN


def apply_lettering_emphasis(
    document: pymupdf.Document,
    first_new_xref: int,
    *,
    bold: bool,
    italic: bool,
    font_size: float,
    color: tuple[float, float, float],
) -> None:
    """Synthesize missing emphasis on newly inserted text forms only.

    HTML font-face descriptors do not create bold/italic outlines when only a
    regular font file exists. Keep the selected font, shaping and positions;
    embolden its strokes and shear each text matrix without touching page art.
    """
    if not bold and not italic:
        return
    for xref in range(first_new_xref, document.xref_length()):
        if document.xref_get_key(xref, "Subtype") != ("name", "/Form"):
            continue
        stream = document.xref_stream(xref)
        if not re.search(rb"\bBT\b", stream):
            continue
        if italic:
            stream = re.sub(LETTERING_TEXT_MATRIX_PATTERN, _shear_text_matrix, stream)
        if bold:
            red, green, blue = color
            prefix = f"q {red:g} {green:g} {blue:g} RG {max(0.1, font_size * 0.02):g} w\n".encode(
                "ascii"
            )
            stream = re.sub(rb"\b[0-7]\s+Tr\b", b"2 Tr", stream)
            stream = re.sub(rb"\bBT\b", b"BT 2 Tr", stream)
            stream = prefix + stream + b"\nQ"
        document.update_stream(xref, stream)


def _shear_text_matrix(match: re.Match[bytes]) -> bytes:
    a, b, c, d, x, y = (float(value) for value in match.groups())
    c += a * LETTERING_ITALIC_SHEAR
    d += b * LETTERING_ITALIC_SHEAR
    return f"{a:g} {b:g} {c:g} {d:g} {x:g} {y:g} Tm".encode("ascii")
