"""Typed translation settings accepted by the SDK."""

from dataclasses import dataclass

from ...shared.litellm.model.llm_config import LlmConfig, LlmModelId
from .constant import DEFAULT_TRANSLATION_MODEL


@dataclass(frozen=True)
class TranslationProviderConfig(LlmConfig):
    """LiteLLM model settings used to translate extracted text."""

    model: LlmModelId = DEFAULT_TRANSLATION_MODEL
