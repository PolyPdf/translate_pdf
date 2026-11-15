from dataclasses import dataclass, field

from .constant import DEFAULT_DEEPSEEK_API_BASE, DEFAULT_OLLAMA_API_BASE


@dataclass(frozen=True)
class LlmConfig:
    model: str
    api_base: str | None = None
    context_window_tokens: int | None = None
    max_output_tokens: int | None = None
    api_key: str | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        for name, value in (("model", self.model), ("api_base", self.api_base)):
            if value is None and name != "model":
                continue
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if self.api_key is not None and (
            not isinstance(self.api_key, str) or not self.api_key.strip()
        ):
            raise ValueError("API_KEY_LLM must be a non-empty string or null")
        for name, token_limit in (
            ("context_window_tokens", self.context_window_tokens),
            ("max_output_tokens", self.max_output_tokens),
        ):
            if token_limit is not None and (
                isinstance(token_limit, bool)
                or not isinstance(token_limit, int)
                or token_limit < 1
            ):
                raise ValueError(f"{name} must be a positive integer or null")
        if (
            self.context_window_tokens is not None
            and self.max_output_tokens is not None
            and self.context_window_tokens <= self.max_output_tokens
        ):
            raise ValueError(
                "context_window_tokens must exceed max_output_tokens to leave "
                "room for the input"
            )

    @property
    def resolved_api_base(self) -> str | None:
        if self.api_base is not None:
            return self.api_base
        if self.model.startswith(("ollama/", "ollama_chat/")):
            return DEFAULT_OLLAMA_API_BASE
        if self.model.startswith("deepseek/"):
            return DEFAULT_DEEPSEEK_API_BASE
        return None

    @property
    def public_settings(self) -> dict[str, object]:
        """Settings safe for cache identities and metadata; credentials are excluded."""
        return {
            "model": self.model,
            "api_base": self.resolved_api_base,
            "context_window_tokens": self.context_window_tokens,
            "max_output_tokens": self.max_output_tokens,
        }
