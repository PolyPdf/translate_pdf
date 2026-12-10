from unicodedata import category

from ..model.font_asset import FontAsset
from ..model.layout_placement import LayoutPlacement


def build_font_coverage(
    fonts: tuple[FontAsset, ...], texts: dict[int, str]
) -> dict[int, tuple[int, ...]]:
    """Order primary font choices while retaining the full fallback chain."""
    if not texts:
        return {}
    if not fonts:
        raise ValueError("Visual page lettering requires available font assets")

    required = {span_id: _required_codepoints(text) for span_id, text in texts.items()}
    codepoints = {
        codepoint for characters in required.values() for codepoint in characters
    }
    supported: list[set[int]] = []
    for asset in fonts:
        font = asset.pdf_font
        supported.append(
            {codepoint for codepoint in codepoints if font.has_glyph(codepoint)}
        )
    # Keep every font eligible as a primary; the lettering story covers gaps.
    coverage: dict[int, tuple[int, ...]] = {}
    for span_id, characters in required.items():
        glyph_counts = [len(characters & glyphs) for glyphs in supported]

        def glyph_count_for_font(
            index: int, glyph_counts: list[int] = glyph_counts
        ) -> int:
            return glyph_counts[index]

        coverage[span_id] = tuple(
            sorted(
                range(len(fonts)),
                key=glyph_count_for_font,
                reverse=True,
            )
        )
    return coverage


def missing_glyph_codepoints(
    fonts: tuple[FontAsset, ...], text: str
) -> tuple[int, ...]:
    """Return required glyphs unsupported by every available font."""
    required = _required_codepoints(text)
    supported = {
        codepoint
        for font in fonts
        for codepoint in required
        if font.pdf_font.has_glyph(codepoint)
    }
    return tuple(sorted(required - supported))


def replace_unsupported_glyphs(
    fonts: tuple[FontAsset, ...], text: str
) -> tuple[str, tuple[int, ...]]:
    """Replace only glyphs absent from the complete fallback chain."""
    missing = set(missing_glyph_codepoints(fonts, text))
    if not missing:
        return text, ()
    return (
        "".join("?" if ord(character) in missing else character for character in text),
        tuple(sorted(missing)),
    )


def _required_codepoints(text: str) -> set[int]:
    return {
        ord(character)
        for character in text
        if not character.isspace() and not _is_nonrendering_control(character)
    }


def _is_nonrendering_control(character: str) -> bool:
    codepoint = ord(character)
    return (
        category(character) == "Cf"
        or codepoint == 0x034F
        or 0xFE00 <= codepoint <= 0xFE0F
        or 0xE0100 <= codepoint <= 0xE01EF
    )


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
