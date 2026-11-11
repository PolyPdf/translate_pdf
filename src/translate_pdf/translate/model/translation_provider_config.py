from dataclasses import dataclass

from .constant import (
    CONTEXT_SAFETY_TOKENS,
    DEFAULT_CONTEXT_WINDOW_TOKENS,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_TRANSLATION_API_BASE,
    DEFAULT_TRANSLATION_MODEL,
)


@dataclass(frozen=True)
class TranslationProviderConfig:
    model: str = DEFAULT_TRANSLATION_MODEL
    api_base: str | None = None
    context_window_tokens: int = DEFAULT_CONTEXT_WINDOW_TOKENS
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS

    def __post_init__(self) -> None:
        if (
            self.max_output_tokens < 1
            or self.context_window_tokens
            <= self.max_output_tokens + CONTEXT_SAFETY_TOKENS
        ):
            raise ValueError(
                "The context window must leave room for input and output tokens"
            )

    @property
    def resolved_api_base(self) -> str | None:
        if self.api_base is not None:
            return self.api_base
        if self.model.startswith(("ollama/", "ollama_chat/")):
            return DEFAULT_TRANSLATION_API_BASE
        return None
