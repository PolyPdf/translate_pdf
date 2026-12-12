"""Typed model configuration accepted by SDK processing settings."""

import ipaddress
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .constant import DEFAULT_DEEPSEEK_API_BASE, DEFAULT_OLLAMA_API_BASE
from .llm_model import LlmModel

type LlmModelId = LlmModel | str


@dataclass(frozen=True)
class LlmConfig:
    """Typed settings for one LiteLLM provider model.

    Attributes:
        model: A suggested ``LlmModel`` or a custom LiteLLM model ID string.
        api_base: Optional provider-compatible endpoint URL.
        context_window_tokens: Optional model input context limit.
        max_output_tokens: Optional model output limit.
        api_key: Optional provider credential, excluded from repr and metadata.
    """

    model: LlmModelId
    api_base: str | None = None
    context_window_tokens: int | None = None
    max_output_tokens: int | None = None
    api_key: str | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Normalize enum model choices and validate all configured values."""
        if isinstance(self.model, LlmModel):
            object.__setattr__(self, "model", self.model.value)
        _validate_required_text("model", self.model)
        if self.api_base is not None:
            _validate_required_text("api_base", self.api_base)
            _validate_api_base(self.api_base)
        if self.api_key is not None and (
            not isinstance(self.api_key, str) or not self.api_key.strip()
        ):
            raise ValueError("API_KEY_LLM must be a non-empty string or null")
        _validate_token_limit("context_window_tokens", self.context_window_tokens)
        _validate_token_limit("max_output_tokens", self.max_output_tokens)
        _validate_context_window(
            self.context_window_tokens, self.max_output_tokens
        )

    @property
    def resolved_api_base(self) -> str | None:
        """Return the configured endpoint or the built-in provider default."""
        if self.api_base is not None:
            return self.api_base
        if self.model.startswith(("ollama/", "ollama_chat/")):
            return DEFAULT_OLLAMA_API_BASE
        if self.model.startswith("deepseek/"):
            return DEFAULT_DEEPSEEK_API_BASE
        return None

    @property
    def public_settings(self) -> dict[str, object]:
        """Return cache-safe settings without provider credentials."""
        return {
            "model": self.model,
            "api_base": self.resolved_api_base,
            "context_window_tokens": self.context_window_tokens,
            "max_output_tokens": self.max_output_tokens,
        }


def _validate_required_text(setting_name: str, value: str) -> None:
    """Require a non-empty string configuration value."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{setting_name} must be a non-empty string")


def _validate_api_base(value: str) -> None:
    """Require TLS for public endpoints while supporting private LLM servers."""
    try:
        endpoint = urlsplit(value)
        host = endpoint.hostname
        port = endpoint.port
    except ValueError as error:
        raise ValueError("api_base must be a valid provider URL") from error
    try:
        address = ipaddress.ip_address(host) if host is not None else None
    except ValueError:
        address = None
    private_host = (
        address is not None
        and (address.is_private or address.is_loopback or address.is_link_local)
    ) or (
        host is not None
        and address is None
        and (
            "." not in host
            or host.casefold() == "localhost"
            or host.casefold().endswith((".localhost", ".local", ".lan", ".internal"))
        )
    )
    if (
        endpoint.scheme not in {"http", "https"}
        or host is None
        or (port is not None and not 1 <= port <= 65535)
        or endpoint.username is not None
        or endpoint.password is not None
        or (endpoint.scheme == "http" and not private_host)
    ):
        raise ValueError(
            "api_base must use HTTPS for public hosts and cannot contain credentials"
        )


def _validate_token_limit(setting_name: str, value: int | None) -> None:
    """Require an optional token limit to be a positive integer."""
    if value is not None and (
        isinstance(value, bool) or not isinstance(value, int) or value < 1
    ):
        raise ValueError(f"{setting_name} must be a positive integer or null")


def _validate_context_window(
    context_window_tokens: int | None,
    max_output_tokens: int | None,
) -> None:
    """Ensure the output limit leaves room inside the context window."""
    if (
        context_window_tokens is not None
        and max_output_tokens is not None
        and context_window_tokens <= max_output_tokens
    ):
        raise ValueError(
            "context_window_tokens must exceed max_output_tokens to leave "
            "room for the input"
        )
