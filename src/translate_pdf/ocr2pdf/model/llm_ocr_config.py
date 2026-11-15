from dataclasses import dataclass

from ...shared.litellm.model.llm_config import LlmConfig
from .constant import DEFAULT_LLM_OCR_MODEL


@dataclass(frozen=True)
class LlmOcrConfig(LlmConfig):
    model: str = DEFAULT_LLM_OCR_MODEL
