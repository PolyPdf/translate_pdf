import pymupdf

from ..model.font_asset import FontAsset
from ..model.layout_placement import LayoutPlacement


def build_font_coverage(
    fonts: tuple[FontAsset, ...], texts: dict[int, str]
) -> dict[int, tuple[int, ...]]:
    required = {
        span_id: {ord(character) for character in text if not character.isspace()}
        for span_id, text in texts.items()
    }
    codepoints = {
        codepoint for characters in required.values() for codepoint in characters
    }
    supported: list[set[int]] = []
    for asset in fonts:
        font = pymupdf.Font(fontfile=asset.path.as_posix())
        supported.append(
            {codepoint for codepoint in codepoints if font.has_glyph(codepoint)}
        )
    coverage = {
        span_id: tuple(
            index for index, glyphs in enumerate(supported) if characters <= glyphs
        )
        for span_id, characters in required.items()
    }
    missing = [str(span_id) for span_id, indices in coverage.items() if not indices]
    if missing:
        raise ValueError(
            "No available lettering font supports translated span IDs: "
            + ", ".join(missing)
            + ". Add a font with the required glyphs to text2pdf.fonts_directory "
            "or remove a restrictive text2pdf.font_family override."
        )
    return coverage


def validate_layout_font_coverage(
    placements: list[LayoutPlacement], coverage: dict[int, tuple[int, ...]]
) -> None:
    for placement in placements:
        missing = [
            str(span_id)
            for span_id in placement.span_ids
            if placement.font_index not in coverage[span_id]
        ]
        if missing:
            raise ValueError(
                f"Page layout fontIndex {placement.font_index} lacks glyphs for span IDs: "
                + ", ".join(missing)
                + ". Choose a fontIndex shared by every span's fontIndices, "
                "or split the group into separate placements."
            )
