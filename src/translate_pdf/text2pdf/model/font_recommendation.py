from dataclasses import dataclass


@dataclass(frozen=True)
class FontRecommendation:
    family: str
    font_size_scale: float
