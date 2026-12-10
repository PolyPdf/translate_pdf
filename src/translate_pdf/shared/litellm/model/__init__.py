"""Typed model settings shared by OCR, translation, and rendering."""

from .llm_config import LlmConfig, LlmModelId
from .llm_model import LlmModel

__all__ = ["LlmConfig", "LlmModel", "LlmModelId"]
