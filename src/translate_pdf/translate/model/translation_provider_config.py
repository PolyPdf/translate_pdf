from dataclasses import dataclass

from ...shared.litellm.model.llm_config import LlmConfig
from .constant import DEFAULT_TRANSLATION_MODEL


@dataclass(frozen=True)
class TranslationProviderConfig(LlmConfig):
    model: str = DEFAULT_TRANSLATION_MODEL
