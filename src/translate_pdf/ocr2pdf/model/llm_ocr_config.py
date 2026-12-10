"""Typed settings for vision-model OCR."""

from dataclasses import dataclass

from ...shared.litellm.model.llm_config import LlmConfig, LlmModelId
from .constant import DEFAULT_LLM_OCR_MODEL


@dataclass(frozen=True)
class LlmOcrConfig(LlmConfig):
    """LiteLLM model settings for vision-based OCR."""

    model: LlmModelId = DEFAULT_LLM_OCR_MODEL
