"""Typed visual layout and PDF rendering settings."""

import re
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

from ...shared.litellm.model.llm_config import LlmConfig, LlmModelId


@dataclass(frozen=True)
class Text2PdfConfig:
    """Typed visual layout and PDF rendering settings for SDK calls.

    Attributes:
        background_color: Hex color used behind replacement lettering.
        background_opacity: Opacity from zero to one for replacement boxes.
        text_color: Hex color used for replacement lettering.
        font_family: Optional fixed font family.
        font_size: Optional fixed font size in PDF points.
        box_padding_rem: Padding around replacement text boxes.
        font_selection_model: Optional model ID for selecting a font.
        font_selection_api_base: Optional endpoint for the font-selection model.
        fonts_directory: Directory containing fonts available to the host.
        font_selection: Optional typed model settings for font selection.
        layout: Optional model settings for page layout analysis.
        preserve_style: Whether to match the original lettering style.
        llm: Optional model settings for visual lettering decisions.
    """

    background_color: str = "#000000"
    background_opacity: float = 0.95
    text_color: str = "#f2f2f2"
    font_family: str | None = None
    font_size: float | None = None
    box_padding_rem: float = 0.3
    font_selection_model: LlmModelId | None = None
    font_selection_api_base: str | None = None
    fonts_directory: Path = Path("fonts")
    font_selection: LlmConfig | None = None
    layout: LlmConfig | None = None
    preserve_style: bool = True
    llm: LlmConfig | None = None

    def __post_init__(self) -> None:
        """Validate model settings, colors, font sizes, and layout values."""
        _validate_llm_config("llm", self.llm)
        _validate_llm_config("layout", self.layout)
        if not isinstance(self.preserve_style, bool):
            raise TypeError("preserve_style must be a boolean")
        _validate_llm_config("font_selection", self.font_selection)
        for setting_name, color in (
            ("background_color", self.background_color),
            ("text_color", self.text_color),
        ):
            _validate_color(setting_name, color)
        _validate_background_opacity(self.background_opacity)
        _validate_optional_text("font_family", self.font_family)
        _validate_font_size(self.font_size)
        _validate_optional_text("font_selection_model", self.font_selection_model)
        _validate_optional_text("font_selection_api_base", self.font_selection_api_base)
        if not isinstance(self.fonts_directory, Path):
            raise TypeError("fonts_directory must be a path")
        _validate_box_padding(self.box_padding_rem)


def _validate_llm_config(setting_name: str, value: LlmConfig | None) -> None:
    """Require optional model settings to use the typed LLM config class."""
    if value is not None and not isinstance(value, LlmConfig):
        raise TypeError(f"{setting_name} must be an LlmConfig instance or null")


def _validate_color(setting_name: str, value: str) -> None:
    """Require colors to use the six-digit hexadecimal format."""
    if not isinstance(value, str) or re.fullmatch(r"#[0-9a-fA-F]{6}", value) is None:
        raise ValueError(f"{setting_name} must be a #RRGGBB color")


def _validate_background_opacity(value: float) -> None:
    """Require opacity to be a finite value between zero and one."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
        or not 0 <= value <= 1
    ):
        raise ValueError("background_opacity must be between 0 and 1")


def _validate_optional_text(setting_name: str, value: str | None) -> None:
    """Require optional text settings to be non-empty when supplied."""
    if value is not None and (not isinstance(value, str) or not value.strip()):
        raise ValueError(f"{setting_name} must be a non-empty string or null")


def _validate_font_size(value: float | None) -> None:
    """Require an optional font size to be a finite positive number."""
    if value is not None and (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
        or value <= 0
    ):
        raise ValueError("font_size must be a positive number or null")


def _validate_box_padding(value: float) -> None:
    """Require layout padding to be a finite non-negative number."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
        or value < 0
    ):
        raise ValueError("box_padding_rem must be a non-negative number")
