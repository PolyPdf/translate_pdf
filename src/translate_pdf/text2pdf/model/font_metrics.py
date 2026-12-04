from typing import Protocol


class FontMetrics(Protocol):
    def has_glyph(self, codepoint: int) -> bool: ...

    def text_length(self, text: str, *, fontsize: float) -> float: ...
