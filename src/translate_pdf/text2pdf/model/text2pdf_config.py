import re
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

from ...shared.litellm.model.llm_config import LlmConfig


@dataclass(frozen=True)
class Text2PdfConfig:
    background_color: str = "#000000"
    background_opacity: float = 0.95
    text_color: str = "#f2f2f2"
    font_family: str | None = None
    font_size: float | None = None
    box_padding_rem: float = 0.3
    font_selection_model: str | None = None
    font_selection_api_base: str | None = None
    fonts_directory: Path = Path("fonts")
    font_selection: LlmConfig | None = None
    layout: LlmConfig | None = None
    preserve_style: bool = True
    llm: LlmConfig | None = None

    def __post_init__(self) -> None:
        if self.llm is not None and not isinstance(self.llm, LlmConfig):
            raise TypeError("llm must be an LlmConfig instance or null")
        if self.layout is not None and not isinstance(self.layout, LlmConfig):
            raise TypeError("layout must be an LlmConfig instance or null")
        if not isinstance(self.preserve_style, bool):
            raise TypeError("preserve_style must be a boolean")
        if self.font_selection is not None and not isinstance(
            self.font_selection, LlmConfig
        ):
            raise TypeError("font_selection must be an LlmConfig instance or null")
        for setting_name, color in (
            ("background_color", self.background_color),
            ("text_color", self.text_color),
        ):
            if (
                not isinstance(color, str)
                or re.fullmatch(r"#[0-9a-fA-F]{6}", color) is None
            ):
                raise ValueError(f"{setting_name} must be a #RRGGBB color")
        if (
            isinstance(self.background_opacity, bool)
            or not isinstance(self.background_opacity, (int, float))
            or not isfinite(self.background_opacity)
            or not 0 <= self.background_opacity <= 1
        ):
            raise ValueError("background_opacity must be between 0 and 1")
        if self.font_family is not None and (
            not isinstance(self.font_family, str) or not self.font_family.strip()
        ):
            raise ValueError("font_family must be a non-empty string or null")
        if self.font_size is not None and (
            isinstance(self.font_size, bool)
            or not isinstance(self.font_size, (int, float))
            or not isfinite(self.font_size)
            or self.font_size <= 0
        ):
            raise ValueError("font_size must be a positive number or null")
        if self.font_selection_model is not None and (
            not isinstance(self.font_selection_model, str)
            or not self.font_selection_model.strip()
        ):
            raise ValueError("font_selection_model must be a non-empty string or null")
        if self.font_selection_api_base is not None and (
            not isinstance(self.font_selection_api_base, str)
            or not self.font_selection_api_base.strip()
        ):
            raise ValueError(
                "font_selection_api_base must be a non-empty string or null"
            )
        if not isinstance(self.fonts_directory, Path):
            raise TypeError("fonts_directory must be a path")
        if (
            isinstance(self.box_padding_rem, bool)
            or not isinstance(self.box_padding_rem, (int, float))
            or not isfinite(self.box_padding_rem)
            or self.box_padding_rem < 0
        ):
            raise ValueError("box_padding_rem must be a non-negative number")
