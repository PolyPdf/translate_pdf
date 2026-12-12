"""Common LiteLLM model identifiers for editor completion."""

from enum import StrEnum


class LlmModel(StrEnum):
    """Frequently used model identifiers with IDE autocomplete support.

    These values are convenience suggestions, not a closed registry. Any
    provider-specific LiteLLM model identifier can also be supplied as a
    string.
    """

    OPENAI_GPT_6_LUNA = "openai/gpt-6-luna"
    OPENAI_GPT_4O_MINI = "openai/gpt-4o-mini"
    ANTHROPIC_CLAUDE_SONNET_4_5 = "anthropic/claude-sonnet-4-5"
    OLLAMA_GEMMA3_4B = "ollama_chat/gemma3:4b"
    OLLAMA_GEMMA3_12B = "ollama_chat/gemma3:12b"
    OLLAMA_GEMMA4_12B = "ollama_chat/gemma4:12b"
    OLLAMA_TRANSLATEGEMMA_12B = "ollama_chat/translategemma:12b"
    DEEPSEEK_FLASH = "deepseek/deepseek-flash-latest"
    DEEPSEEK_PRO = "deepseek/deepseek-pro-latest"
