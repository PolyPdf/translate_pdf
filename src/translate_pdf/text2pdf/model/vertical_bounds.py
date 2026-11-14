from dataclasses import dataclass


@dataclass(frozen=True)
class VerticalBounds:
    top: float
    bottom: float
