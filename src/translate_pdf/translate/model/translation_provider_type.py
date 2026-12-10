"""Translation provider choices exposed to SDK consumers."""

from enum import StrEnum


class TranslationProviderType(StrEnum):
    """Supported translation provider backends."""

    LITELLM = "litellm"
