from dataclasses import dataclass

from .font_metrics import FontMetrics
from .pillow_font_metrics import PillowFontMetrics


@dataclass(frozen=True)
class ResolvedFont:
    resource_name: str
    metrics: FontMetrics
    pillow_metrics: PillowFontMetrics | None = None
